from datetime import datetime, timedelta, timezone
import math

import requests


FORECAST_URL = 'https://api.open-meteo.com/v1/forecast'
REQUEST_TIMEOUT_SECONDS = 15
MAX_LOCATIONS_PER_REQUEST = 50
METERS_PER_MILE = 1609.344
HEATMAP_HOURS = 48


class WeatherServiceError(Exception):
    """Safe error raised for unavailable or invalid provider responses."""


def _parse_datetime(value):
    if isinstance(value, datetime):
        parsed = value
    elif isinstance(value, str):
        try:
            parsed = datetime.fromisoformat(value.replace('Z', '+00:00'))
        except ValueError as exc:
            raise WeatherServiceError('Checkpoint arrival time is invalid.') from exc
    else:
        raise WeatherServiceError('Checkpoint arrival time is invalid.')
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise WeatherServiceError('Checkpoint arrival time must include a timezone.')
    return parsed.astimezone(timezone.utc)


def _convert(value, unit, target):
    if value is None:
        return None
    if not isinstance(value, (int, float)) or not math.isfinite(value):
        return None

    conversions = {
        ('km/h', 'mph'): lambda x: x / 1.609344,
        ('kmh', 'mph'): lambda x: x / 1.609344,
        ('m/s', 'mph'): lambda x: x * 2.2369362921,
        ('kn', 'mph'): lambda x: x * 1.150779448,
        ('mp/h', 'mph'): lambda x: x,
        ('mm', 'inch'): lambda x: x / 25.4,
        ('cm', 'inch'): lambda x: x / 2.54,
        ('in', 'inch'): lambda x: x,
        ('inch', 'inch'): lambda x: x,
        ('mph', 'mph'): lambda x: x,
    }
    try:
        return round(conversions[(unit.strip().lower(), target)](float(value)), 4)
    except (KeyError, AttributeError):
        raise WeatherServiceError(f'Weather provider returned an unsupported unit for {target}.')


def _parse_forecast_times(times):
    parsed = []
    for index, value in enumerate(times):
        try:
            timestamp = datetime.fromisoformat(value.replace('Z', '+00:00'))
            if timestamp.tzinfo is None:
                # Requests specify timezone=GMT, whose ISO timestamps have no suffix.
                timestamp = timestamp.replace(tzinfo=timezone.utc)
            parsed.append((index, timestamp.astimezone(timezone.utc)))
        except (AttributeError, TypeError, ValueError) as exc:
            raise WeatherServiceError('Weather provider returned malformed forecast timestamps.') from exc
    return parsed


def _nearest_parsed_index(parsed, target):
    if not parsed:
        return None
    if target < min(timestamp for _, timestamp in parsed) or target > max(timestamp for _, timestamp in parsed):
        return None
    index, timestamp = min(parsed, key=lambda pair: abs((pair[1] - target).total_seconds()))
    return index, timestamp


def _nearest_index(times, target):
    return _nearest_parsed_index(_parse_forecast_times(times), target)


WEATHER_FIELDS = (
    ('wind_speed_10m', 'wind_speed_mph', 'mph'),
    ('rain', 'rain_in_per_hour', 'inch'),
    ('snowfall', 'snowfall_in_per_hour', 'inch'),
)


def _weather_at_index(hourly, units, index):
    weather = {'wind_speed_mph': None, 'rain_in_per_hour': None, 'snowfall_in_per_hour': None}
    for source, output, target_unit in WEATHER_FIELDS:
        values = hourly.get(source)
        if isinstance(values, list) and index < len(values):
            weather[output] = _convert(values[index], units.get(source), target_unit)
    return weather


def _forecast_status(weather):
    present = sum(value is not None for value in weather.values())
    return 'available' if present == len(WEATHER_FIELDS) else ('partial' if present else 'unavailable')


def unavailable_hourly_forecast(departure_datetime):
    """Build an explicit unavailable series for the bounded 0–48 hour window."""
    start = _parse_datetime(departure_datetime)
    return [_unavailable_sample(hour, start + timedelta(hours=hour))
            for hour in range(HEATMAP_HOURS + 1)]


def _unavailable_sample(hour, requested_time):
    return {
        'hour_offset': hour,
        'requested_time': requested_time.isoformat(),
        'forecast_time': None,
        'weather': {'wind_speed_mph': None, 'rain_in_per_hour': None, 'snowfall_in_per_hour': None},
        'status': 'unavailable',
    }


def _hourly_forecast(hourly, units, parsed_times, departure_datetime):
    start = _parse_datetime(departure_datetime)
    samples = []
    for hour in range(HEATMAP_HOURS + 1):
        target = start + timedelta(hours=hour)
        nearest = _nearest_parsed_index(parsed_times, target)
        if nearest is None:
            samples.append(_unavailable_sample(hour, target))
            continue
        index, forecast_time = nearest
        weather = _weather_at_index(hourly, units, index)
        samples.append({
            'hour_offset': hour,
            'requested_time': target.isoformat(),
            'forecast_time': forecast_time.isoformat(),
            'weather': weather,
            'status': _forecast_status(weather),
        })
    return samples


def _normalize_location(payload, checkpoint, departure_datetime=None):
    if not isinstance(payload, dict) or not isinstance(payload.get('hourly'), dict):
        raise WeatherServiceError('Weather provider returned malformed hourly data.')
    hourly = payload['hourly']
    units = payload.get('hourly_units')
    times = hourly.get('time')
    if not isinstance(units, dict) or not isinstance(times, list):
        raise WeatherServiceError('Weather provider response is missing hourly times or units.')

    target = _parse_datetime(checkpoint.get('estimated_arrival_time'))
    parsed_times = _parse_forecast_times(times)
    nearest = _nearest_parsed_index(parsed_times, target)
    base = {
        'checkpoint_id': checkpoint.get('checkpoint_id'),
        'requested_time': target.isoformat(),
        'forecast_time': None,
        'weather': {'wind_speed_mph': None, 'rain_in_per_hour': None, 'snowfall_in_per_hour': None},
        'status': 'unavailable',
    }
    if nearest is None:
        if departure_datetime is not None:
            base['hourly_forecast'] = _hourly_forecast(hourly, units, parsed_times, departure_datetime)
        return base

    index, forecast_time = nearest
    base['forecast_time'] = forecast_time.isoformat()
    base['weather'] = _weather_at_index(hourly, units, index)
    base['status'] = _forecast_status(base['weather'])
    if departure_datetime is not None:
        base['hourly_forecast'] = _hourly_forecast(hourly, units, parsed_times, departure_datetime)
    return base


def _validate_checkpoint(checkpoint):
    if not isinstance(checkpoint, dict):
        raise WeatherServiceError('Each checkpoint must be an object.')
    try:
        latitude = float(checkpoint['latitude'])
        longitude = float(checkpoint['longitude'])
    except (KeyError, TypeError, ValueError) as exc:
        raise WeatherServiceError('Checkpoint coordinates are invalid.') from exc
    if not math.isfinite(latitude) or not math.isfinite(longitude) or not -90 <= latitude <= 90 or not -180 <= longitude <= 180:
        raise WeatherServiceError('Checkpoint coordinates are invalid.')
    _parse_datetime(checkpoint.get('estimated_arrival_time'))
    return latitude, longitude


def _request_locations(checkpoints):
    latitudes, longitudes = [], []
    for checkpoint in checkpoints:
        latitude, longitude = _validate_checkpoint(checkpoint)
        latitudes.append(str(latitude))
        longitudes.append(str(longitude))
    params = {
        'latitude': ','.join(latitudes),
        'longitude': ','.join(longitudes),
        'hourly': 'wind_speed_10m,rain,snowfall',
        'wind_speed_unit': 'mph',
        'precipitation_unit': 'inch',
        'timezone': 'GMT',
        'forecast_days': 7,
    }
    try:
        response = requests.get(FORECAST_URL, params=params, timeout=REQUEST_TIMEOUT_SECONDS)
    except requests.Timeout as exc:
        raise WeatherServiceError('Weather provider timed out. Please try again.') from exc
    except requests.RequestException as exc:
        raise WeatherServiceError('Weather provider could not be reached.') from exc
    if not response.ok:
        retry_after = response.headers.get('Retry-After', 'not provided')

        try:
            error_data = response.json()
            provider_reason = (
                error_data.get('reason', 'not provided')
                if isinstance(error_data, dict)
                else 'not provided'
            )
        except ValueError:
            provider_reason = 'not provided'

        raise WeatherServiceError(
            f'Weather provider returned HTTP {response.status_code}; '
            f'Retry-After: {retry_after}; '
            f'Reason: {provider_reason}'
        )
    try:
        data = response.json()
    except ValueError as exc:
        raise WeatherServiceError('Weather provider returned invalid JSON.') from exc

    if isinstance(data, dict) and data.get('error'):
        raise WeatherServiceError('Weather provider rejected the forecast request.')
    payloads = data if isinstance(data, list) else [data]
    if len(payloads) != len(checkpoints):
        raise WeatherServiceError('Weather provider returned an unexpected number of locations.')
    return payloads


def get_weather_for_checkpoints(checkpoints, departure_datetime=None):
    """Fetch hourly forecasts in multi-location batches and select nearest hours.

    Each checkpoint must provide checkpoint_id, latitude, longitude, and a
    timezone-aware estimated_arrival_time. Missing forecast fields remain None.
    """
    if not isinstance(checkpoints, list):
        raise WeatherServiceError('Checkpoints must be provided as a list.')
    if not checkpoints:
        return []

    if departure_datetime is not None:
        departure_datetime = _parse_datetime(departure_datetime)

    results = []
    for start in range(0, len(checkpoints), MAX_LOCATIONS_PER_REQUEST):
        batch = checkpoints[start:start + MAX_LOCATIONS_PER_REQUEST]
        payloads = _request_locations(batch)
        results.extend(_normalize_location(payload, checkpoint, departure_datetime)
                       for payload, checkpoint in zip(payloads, batch))
    return results
