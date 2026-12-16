from datetime import datetime, timedelta
import math


EARTH_RADIUS_MILES = 3958.7613
ALLOWED_INTERVALS_MILES = (10, 25, 50)


class CheckpointGenerationError(ValueError):
    """Raised when route geometry or ETA inputs cannot be safely processed."""


def _route_coordinates(route):
    try:
        geometry = route['geometry']
        coordinates = geometry['coordinates']
    except (KeyError, TypeError) as exc:
        raise CheckpointGenerationError('Route GeoJSON geometry is required.') from exc
    if not isinstance(geometry, dict) or geometry.get('type') != 'LineString':
        raise CheckpointGenerationError('Route geometry must be a GeoJSON LineString.')
    if not isinstance(coordinates, list) or not coordinates:
        raise CheckpointGenerationError('Route geometry must contain coordinates.')

    points = []
    for coordinate in coordinates:
        if not isinstance(coordinate, (list, tuple)) or len(coordinate) < 2:
            raise CheckpointGenerationError('Route geometry contains an invalid coordinate.')
        lon, lat = coordinate[:2]
        if (
            not isinstance(lon, (int, float)) or not isinstance(lat, (int, float))
            or not math.isfinite(lon) or not math.isfinite(lat)
            or not -180 <= lon <= 180 or not -90 <= lat <= 90
        ):
            raise CheckpointGenerationError('Route geometry contains an invalid coordinate.')
        points.append((float(lon), float(lat)))
    return points


def _segment_distance_miles(first, second):
    lon1, lat1 = map(math.radians, first)
    lon2, lat2 = map(math.radians, second)
    delta_lat = lat2 - lat1
    delta_lon = lon2 - lon1
    value = math.sin(delta_lat / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin(delta_lon / 2) ** 2
    return 2 * EARTH_RADIUS_MILES * math.asin(min(1.0, math.sqrt(value)))


def _interpolate_geodesic(start, end, fraction):
    if fraction <= 0:
        return start
    if fraction >= 1:
        return end
    lon1, lat1 = map(math.radians, start)
    lon2, lat2 = map(math.radians, end)
    angular_distance = _segment_distance_miles(start, end) / EARTH_RADIUS_MILES
    if angular_distance < 1e-12:
        return start
    sin_distance = math.sin(angular_distance)
    first_weight = math.sin((1 - fraction) * angular_distance) / sin_distance
    second_weight = math.sin(fraction * angular_distance) / sin_distance
    x = first_weight * math.cos(lat1) * math.cos(lon1) + second_weight * math.cos(lat2) * math.cos(lon2)
    y = first_weight * math.cos(lat1) * math.sin(lon1) + second_weight * math.cos(lat2) * math.sin(lon2)
    z = first_weight * math.sin(lat1) + second_weight * math.sin(lat2)
    return math.degrees(math.atan2(y, x)), math.degrees(math.atan2(z, math.sqrt(x * x + y * y)))


def _point_at_distance(points, cumulative, distance):
    if distance <= 0:
        return points[0]
    if distance >= cumulative[-1]:
        return points[-1]
    for index in range(len(points) - 1):
        start_distance, end_distance = cumulative[index], cumulative[index + 1]
        if distance <= end_distance and end_distance > start_distance:
            fraction = (distance - start_distance) / (end_distance - start_distance)
            return _interpolate_geodesic(points[index], points[index + 1], fraction)
    return points[-1]


def _provider_step_durations(route, points, cumulative):
    segments = route.get('segments')
    if not isinstance(segments, list):
        return None
    steps = [step for segment in segments if isinstance(segment, dict)
             for step in (segment.get('steps') or []) if isinstance(step, dict)]
    if not steps:
        return None

    durations = []
    next_start = 0
    for step in steps:
        way_points = step.get('way_points')
        duration = step.get('duration')
        if (
            not isinstance(way_points, (list, tuple)) or len(way_points) != 2
            or not all(isinstance(index, int) for index in way_points)
            or not isinstance(duration, (int, float)) or not math.isfinite(duration) or duration < 0
        ):
            return None
        start, end = way_points
        if start != next_start or end <= start or end >= len(points):
            return None
        distance_start, distance_end = cumulative[start], cumulative[end]
        if distance_end <= distance_start:
            return None
        durations.append((distance_start, distance_end, float(duration)))
        next_start = end
    if next_start != len(points) - 1 or sum(item[2] for item in durations) <= 0:
        return None
    return durations


def _elapsed_seconds(distance, total_distance, step_durations):
    if step_durations:
        elapsed = 0.0
        for start, end, duration in step_durations:
            if distance >= end:
                elapsed += duration
                continue
            if distance > start:
                elapsed += duration * (distance - start) / (end - start)
            return elapsed
        return elapsed
    return None


def generate_route_checkpoints(route, interval_miles, departure_datetime):
    """Sample a GeoJSON route by geodesic distance and estimate checkpoint ETAs.

    Provider step durations are used when they cover the complete route geometry;
    otherwise total route duration is distributed proportionally by route distance.
    Returned records have the coordinate/time fields expected by the weather client.
    """
    if interval_miles not in ALLOWED_INTERVALS_MILES:
        raise CheckpointGenerationError('Checkpoint interval must be 10, 25, or 50 miles.')
    if not isinstance(departure_datetime, datetime) or departure_datetime.tzinfo is None or departure_datetime.utcoffset() is None:
        raise CheckpointGenerationError('Departure datetime must include a timezone.')

    points = _route_coordinates(route)
    cumulative = [0.0]
    for first, second in zip(points, points[1:]):
        cumulative.append(cumulative[-1] + _segment_distance_miles(first, second))
    total_distance = cumulative[-1]
    if not math.isfinite(total_distance):
        raise CheckpointGenerationError('Route geometry has an invalid length.')

    step_durations = _provider_step_durations(route, points, cumulative) if total_distance > 0 else None
    total_duration = route.get('duration_seconds')
    if total_distance > 0 and not step_durations and (
        not isinstance(total_duration, (int, float))
        or not math.isfinite(total_duration)
        or total_duration <= 0
    ):
        raise CheckpointGenerationError('A valid total route duration is required for ETA fallback.')

    distances = [0.0]
    next_distance = float(interval_miles)
    while next_distance < total_distance - 1e-9:
        distances.append(next_distance)
        next_distance += interval_miles
    if total_distance > 1e-9:
        if abs(distances[-1] - total_distance) <= 1e-9:
            distances[-1] = total_distance
        else:
            distances.append(total_distance)

    checkpoints = []
    for sequence, distance in enumerate(distances, start=1):
        if step_durations:
            elapsed = _elapsed_seconds(distance, total_distance, step_durations)
        elif total_distance > 0:
            elapsed = float(total_duration) * distance / total_distance
        else:
            elapsed = 0.0
        longitude, latitude = _point_at_distance(points, cumulative, distance)
        checkpoints.append({
            'checkpoint_id': f'checkpoint-{sequence}',
            'sequence': sequence,
            'latitude': latitude,
            'longitude': longitude,
            'distance_from_origin_miles': round(distance, 4),
            'estimated_arrival_time': (departure_datetime + timedelta(seconds=elapsed)).isoformat(),
        })
    return checkpoints
