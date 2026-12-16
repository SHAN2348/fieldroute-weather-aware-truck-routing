import math


class RecommendationError(ValueError):
    """Raised when route summaries cannot be safely compared."""


def recommend_route(routes):
    """Rank fully assessed, safe routes with the approved lexicographic order."""
    if not isinstance(routes, list):
        raise RecommendationError('Routes must be provided as a list.')
    if not routes:
        return {
            'status': 'no_routes',
            'message': 'No route options are available to assess.',
            'recommended_route_id': None,
            'ranked_route_ids': [],
        }

    unsafe = []
    eligible = []
    for route in routes:
        if not isinstance(route, dict) or not route.get('id'):
            raise RecommendationError('Each route must have an identifier.')
        summary = route.get('risk_metrics')
        if not isinstance(summary, dict):
            raise RecommendationError('Each route must have risk metrics.')
        try:
            no_travel_miles = float(summary['no_travel_miles'])
        except (KeyError, TypeError, ValueError) as exc:
            raise RecommendationError('No Travel miles must be available and non-negative.') from exc
        if not math.isfinite(no_travel_miles) or no_travel_miles < 0:
            raise RecommendationError('No Travel miles must be available and non-negative.')
        if no_travel_miles > 0:
            unsafe.append(route)
            continue
        if summary.get('assessment_status') != 'fully_assessed':
            continue

        try:
            key = (
                float(summary['severe_miles']),
                float(summary['high_miles']),
                float(summary['average_risk_score']),
                float(route['duration_seconds']),
            )
        except (KeyError, TypeError, ValueError) as exc:
            raise RecommendationError('A fully assessed route is missing ranking metrics.') from exc
        if not all(math.isfinite(value) and value >= 0 for value in key):
            raise RecommendationError('Route ranking metrics must be finite and non-negative.')
        eligible.append((key, route['id']))

    if len(unsafe) == len(routes):
        return {
            'status': 'no_safe_route',
            'message': 'No safe route available.',
            'recommended_route_id': None,
            'ranked_route_ids': [],
        }

    if not eligible:
        return {
            'status': 'unreliable',
            'message': 'A reliable recommendation cannot be made because no route is fully assessable.',
            'recommended_route_id': None,
            'ranked_route_ids': [],
        }

    eligible.sort(key=lambda item: item[0])
    route_ids = [route_id for _, route_id in eligible]
    return {
        'status': 'recommended',
        'message': 'Recommended the safest fully assessed route using the assessment priorities.',
        'recommended_route_id': route_ids[0],
        'ranked_route_ids': route_ids,
    }
