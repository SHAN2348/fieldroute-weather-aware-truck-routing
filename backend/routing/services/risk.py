from decimal import Decimal, InvalidOperation
import math


RISK_LEVELS = ('Low', 'Moderate', 'High', 'Severe', 'No Travel')
RISK_SCORES = {'Low': 0, 'Moderate': 1, 'High': 2, 'Severe': 3, 'No Travel': 4}
RISK_KEYS = {
    'Low': 'low_miles',
    'Moderate': 'moderate_miles',
    'High': 'high_miles',
    'Severe': 'severe_miles',
    'No Travel': 'no_travel_miles',
}


class RiskCalculationError(ValueError):
    """Raised when risk or checkpoint inputs are invalid."""


def _number(value, name):
    if isinstance(value, bool) or value is None:
        raise RiskCalculationError(f'{name} must be a finite number.')
    try:
        result = float(value)
    except (TypeError, ValueError, InvalidOperation) as exc:
        raise RiskCalculationError(f'{name} must be a finite number.') from exc
    if not math.isfinite(result):
        raise RiskCalculationError(f'{name} must be a finite number.')
    return result


def _classify(value, name, thresholds):
    if value is None:
        return None
    amount = _number(value, name)
    if amount < 0:
        raise RiskCalculationError(f'{name} cannot be negative.')
    for upper_bound, level in thresholds:
        if upper_bound is None or amount < upper_bound:
            return level
    raise RiskCalculationError(f'{name} is outside supported thresholds.')


def classify_wind(wind_speed_mph):
    return _classify(wind_speed_mph, 'Wind speed (mph)', (
        (25, 'Low'), (35, 'Moderate'), (45, 'High'), (55, 'Severe'), (None, 'No Travel'),
    ))


def classify_rain(rain_in_per_hour):
    if rain_in_per_hour is None:
        return None
    amount = _number(rain_in_per_hour, 'Rain (in/hr)')
    if amount < 0:
        raise RiskCalculationError('Rain (in/hr) cannot be negative.')
    if amount < 0.10:
        return 'Low'
    if amount < 0.25:
        return 'Moderate'
    if amount < 0.50:
        return 'High'
    if amount <= 1.00:
        return 'Severe'
    return 'No Travel'


def classify_snowfall(snowfall_in_per_hour):
    if snowfall_in_per_hour is None:
        return None
    amount = _number(snowfall_in_per_hour, 'Snowfall (in/hr)')
    if amount < 0:
        raise RiskCalculationError('Snowfall (in/hr) cannot be negative.')
    if amount < 0.5:
        return 'Low'
    if amount < 1.0:
        return 'Moderate'
    if amount < 2.0:
        return 'High'
    if amount <= 3.0:
        return 'Severe'
    return 'No Travel'


def _checkpoint_risk(checkpoint, load_weight_lb):
    weather = checkpoint.get('weather')
    if not isinstance(weather, dict):
        weather = {}
    status = checkpoint.get('status')
    unavailable = status == 'unavailable'
    individual = {
        'wind': None if unavailable else classify_wind(weather.get('wind_speed_mph')),
        'rain': None if unavailable else classify_rain(weather.get('rain_in_per_hour')),
        'snowfall': None if unavailable else classify_snowfall(weather.get('snowfall_in_per_hour')),
    }

    wind = weather.get('wind_speed_mph')
    if not unavailable and wind is not None:
        wind = _number(wind, 'Wind speed (mph)')
        if load_weight_lb > 40_000 and 35 <= wind < 45:
            individual['wind'] = 'Severe'
        if load_weight_lb > 30_000 and 45 <= wind < 55:
            individual['wind'] = 'No Travel'

    if status == 'partial' or any(level is None for level in individual.values()):
        overall = None
        risk_status = 'unavailable'
    else:
        overall = max(individual.values(), key=RISK_LEVELS.index)
        risk_status = 'available'
    return {'individual': individual, 'overall': overall, 'status': risk_status}


def calculate_route_risk(checkpoints, load_weight_lb):
    """Classify checkpoint weather and aggregate distance-weighted route metrics.

    Each checkpoint's overall risk is assigned only to the segment ending at
    the next checkpoint. The final checkpoint has no outgoing segment. Any
    segment whose starting checkpoint lacks complete weather remains unassessed.
    """
    if not isinstance(checkpoints, list) or not checkpoints:
        raise RiskCalculationError('At least one route checkpoint is required.')
    load = _number(load_weight_lb, 'Load weight (lb)')
    if load <= 0:
        raise RiskCalculationError('Load weight (lb) must be greater than zero.')

    distances = []
    for checkpoint in checkpoints:
        if not isinstance(checkpoint, dict):
            raise RiskCalculationError('Each checkpoint must be an object.')
        distance = _number(checkpoint.get('distance_from_origin_miles'), 'Checkpoint distance (miles)')
        if distance < 0 or (distances and distance <= distances[-1]):
            raise RiskCalculationError('Checkpoint distances must be non-negative and strictly increasing.')
        distances.append(distance)

    assessed_by_level = {level: 0.0 for level in RISK_LEVELS}
    assessed_miles = 0.0
    unassessed_miles = 0.0
    annotated = []
    checkpoint_risks = [_checkpoint_risk(checkpoint, load) for checkpoint in checkpoints]
    for index, (checkpoint, checkpoint_risk) in enumerate(zip(checkpoints, checkpoint_risks)):
        item = {**checkpoint, 'risk': checkpoint_risk}
        annotated.append(item)
        if index == len(checkpoints) - 1:
            continue
        segment_miles = distances[index + 1] - distances[index]
        if checkpoint_risk['overall'] is None:
            unassessed_miles += segment_miles
        else:
            assessed_by_level[checkpoint_risk['overall']] += segment_miles
            assessed_miles += segment_miles

    total_distance = distances[-1]
    weighted_score = sum(RISK_SCORES[level] * miles for level, miles in assessed_by_level.items())
    summary = {
        RISK_KEYS[level]: round(miles, 4) for level, miles in assessed_by_level.items()
    }
    summary.update({
        'assessed_miles': round(assessed_miles, 4),
        'unassessed_miles': round(unassessed_miles, 4),
        'total_route_distance_miles': round(total_distance, 4),
        'average_risk_score': round(weighted_score / assessed_miles, 4) if assessed_miles else None,
        'assessment_status': (
            'fully_assessed' if unassessed_miles == 0 else
            ('unassessed' if assessed_miles == 0 else 'partially_assessed')
        ),
    })
    return {'checkpoints': annotated, 'summary': summary}
