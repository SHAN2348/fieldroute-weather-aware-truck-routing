import math

import requests
from django.conf import settings


GEOCODING_URL = 'https://api.heigit.org/pelias/v1/search'
DIRECTIONS_URL = 'https://api.heigit.org/openrouteservice/v2/directions/driving-hgv/geojson'
MILES_PER_METER = 1 / 1609.344
ALTERNATIVE_LIMIT_METERS = 100_000
REQUEST_TIMEOUT_SECONDS = 12


class HeiGITError(Exception):
    """A safe, user-presentable error from the HeiGIT services."""


def _api_key():
    key = getattr(settings, 'OPENROUTESERVICE_API_KEY', '')
    if not key:
        raise HeiGITError('Routing service is not configured.')
    return key


def _request_json(method, url, **kwargs):
    try:
        response = requests.request(method, url, timeout=REQUEST_TIMEOUT_SECONDS, **kwargs)
    except requests.Timeout as exc:
        raise HeiGITError('The routing provider timed out. Please try again.') from exc
    except requests.RequestException as exc:
        raise HeiGITError('The routing provider could not be reached.') from exc

    if not response.ok:
        raise HeiGITError(f'The routing provider returned HTTP {response.status_code}.')
    try:
        return response.json()
    except (ValueError, requests.exceptions.JSONDecodeError) as exc:
        raise HeiGITError('The routing provider returned an invalid response.') from exc


def geocode_location(text):
    """Resolve a place string to [longitude, latitude] using HeiGIT Pelias."""
    query = text.strip() if isinstance(text, str) else ''
    if not query:
        raise HeiGITError('Enter a valid origin and destination.')

    data = _request_json(
        'GET',
        GEOCODING_URL,
        params={'text': query},
        headers={'Authorization': _api_key()},
    )
    features = data.get('features') if isinstance(data, dict) else None
    if not isinstance(features, list) or not features:
        raise HeiGITError(f'No location results were found for "{query}".')

    coordinates = (features[0].get('geometry') or {}).get('coordinates')
    if (
        not isinstance(coordinates, list)
        or len(coordinates) < 2
        or not all(isinstance(value, (int, float)) for value in coordinates[:2])
    ):
        raise HeiGITError('The geocoding provider returned invalid coordinates.')
    return [float(coordinates[0]), float(coordinates[1])]


def _distance_between(first, second):
    lon1, lat1 = map(math.radians, first)
    lon2, lat2 = map(math.radians, second)
    delta_lon = lon2 - lon1
    delta_lat = lat2 - lat1
    haversine = math.sin(delta_lat / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin(delta_lon / 2) ** 2
    return 2 * 6_371_000 * math.asin(math.sqrt(haversine))


def _normalize_feature(feature, index):
    properties = feature.get('properties') if isinstance(feature, dict) else None
    geometry = feature.get('geometry') if isinstance(feature, dict) else None
    summary = (properties or {}).get('summary')
    distance = summary.get('distance') if isinstance(summary, dict) else None
    duration = summary.get('duration') if isinstance(summary, dict) else None
    if (
        not isinstance(geometry, dict)
        or geometry.get('type') != 'LineString'
        or not isinstance(geometry.get('coordinates'), list)
        or len(geometry['coordinates']) < 2
        or not isinstance(distance, (int, float))
        or not isinstance(duration, (int, float))
        or distance <= 0
        or duration <= 0
    ):
        raise HeiGITError('The routing provider returned malformed route data.')

    segments = properties.get('segments', [])
    if not isinstance(segments, list):
        raise HeiGITError('The routing provider returned malformed segment data.')
    return {
        'id': f'route-{index + 1}',
        'geometry': geometry,
        'distance_miles': round(distance * MILES_PER_METER, 2),
        'duration_seconds': float(duration),
        'segments': segments,
    }


def get_hgv_routes(origin, destination):
    """Fetch available HGV route alternatives; returned count may be below three."""
    if (
        not isinstance(origin, list) or len(origin) < 2
        or not isinstance(destination, list) or len(destination) < 2
    ):
        raise HeiGITError('Valid origin and destination coordinates are required.')

    coordinates = [origin[:2], destination[:2]]
    request_body = {'coordinates': coordinates}
    use_alternatives = _distance_between(coordinates[0], coordinates[1]) <= ALTERNATIVE_LIMIT_METERS
    if use_alternatives:
        request_body['alternative_routes'] = {'target_count': 3}

    headers = {'Authorization': _api_key(), 'Content-Type': 'application/json'}
    try:
        data = _request_json('POST', DIRECTIONS_URL, json=request_body, headers=headers)
    except HeiGITError as exc:
        if not use_alternatives or 'HTTP 400' not in str(exc):
            raise
        # The provider can reject alternatives based on routed distance even
        # when the straight-line pre-check is below 100 km. Retry a single route.
        request_body.pop('alternative_routes', None)
        data = _request_json('POST', DIRECTIONS_URL, json=request_body, headers=headers)
    features = data.get('features') if isinstance(data, dict) else None

    if not isinstance(features, list) or not features:
        raise HeiGITError('The routing provider returned no routes.')

    routes = []
    for index, feature in enumerate(features[:3]):
        routes.append(_normalize_feature(feature, index))
    return routes
