from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import APIView

from .serializers import TripAnalysisRequestSerializer
from .services.checkpoints import CheckpointGenerationError, generate_route_checkpoints
from .services.heigit import HeiGITError, geocode_location, get_hgv_routes
from .services.open_meteo import (
    WeatherServiceError,
    get_weather_for_checkpoints,
    unavailable_hourly_forecast,
)
from .services.recommendation import recommend_route
from .services.risk import calculate_route_risk


class TripAnalyzeView(APIView):
    authentication_classes = []
    permission_classes = []

    def post(self, request):
        serializer = TripAnalysisRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        trip = serializer.validated_data
        try:
            origin_coordinates = geocode_location(trip['origin'])
            destination_coordinates = geocode_location(trip['destination'])
            routes = get_hgv_routes(origin_coordinates, destination_coordinates)
        except HeiGITError as exc:
            return Response(
                {'status': 'error', 'message': str(exc), 'trip': None, 'routes': [],
                 'recommendation': None,
                 'forecast_coverage': {'status': 'not_requested', 'unavailable_checkpoints': []}},
                status=status.HTTP_502_BAD_GATEWAY,
            )

        route_checkpoints = []
        checkpoint_requests = []
        for route in routes:
            route_id = route['id']
            try:
                checkpoints = generate_route_checkpoints(
                    route,
                    trip['checkpoint_interval_miles'],
                    trip['departure_datetime'],
                )
            except CheckpointGenerationError:
                return Response(
                    {'status': 'error', 'message': 'The routing provider returned unusable route geometry or timing.',
                     'trip': None, 'routes': [], 'recommendation': None,
                     'forecast_coverage': {'status': 'not_requested', 'unavailable_checkpoints': 0}},
                    status=status.HTTP_502_BAD_GATEWAY,
                )
            for checkpoint in checkpoints:
                checkpoint['checkpoint_id'] = f"{route_id}-{checkpoint['checkpoint_id']}"
                checkpoint_requests.append(checkpoint)
            route_checkpoints.append((route, checkpoints))

        weather_by_id = {}
        weather_error = None
        if checkpoint_requests:
            try:
                weather_results = get_weather_for_checkpoints(
                    checkpoint_requests,
                    departure_datetime=trip['departure_datetime'],
                )
                weather_by_id = {item['checkpoint_id']: item for item in weather_results}
            except WeatherServiceError as exc:
                import logging

                logging.getLogger(__name__).exception(
                    "Weather provider failed: %s",
                    exc,
                )
                weather_error = True

        analyzed_routes = []
        coverage_counts = {'available': 0, 'partial': 0, 'unavailable': 0}
        for route, checkpoints in route_checkpoints:
            enriched = []
            for checkpoint in checkpoints:
                weather = weather_by_id.get(checkpoint['checkpoint_id'])
                if weather is None:
                    weather = {
                        'checkpoint_id': checkpoint['checkpoint_id'],
                        'requested_time': checkpoint['estimated_arrival_time'],
                        'forecast_time': None,
                        'weather': {
                            'wind_speed_mph': None,
                            'rain_in_per_hour': None,
                            'snowfall_in_per_hour': None,
                        },
                        'status': 'unavailable',
                        'hourly_forecast': unavailable_hourly_forecast(trip['departure_datetime']),
                    }
                coverage_counts[weather['status'] if weather['status'] in coverage_counts else 'unavailable'] += 1
                enriched.append({**checkpoint, 'weather': weather['weather'],
                                 'status': weather['status'],
                                 'forecast_time': weather['forecast_time'],
                                 'weather_status': weather['status'],
                                 'hourly_forecast': weather.get(
                                     'hourly_forecast',
                                     unavailable_hourly_forecast(trip['departure_datetime']),
                                 )})

            risk_result = calculate_route_risk(enriched, trip['load_weight_lb'])
            analyzed_routes.append({
                'id': route['id'],
                'geometry': route['geometry'],
                'distance_miles': route['distance_miles'],
                'duration_seconds': route['duration_seconds'],
                'segments': route['segments'],
                'checkpoints': risk_result['checkpoints'],
                'risk_metrics': risk_result['summary'],
            })

        recommendation = recommend_route(analyzed_routes)
        total_weather_points = sum(coverage_counts.values())
        if not total_weather_points:
            coverage_status = 'not_requested'
        elif coverage_counts['available'] == total_weather_points:
            coverage_status = 'available'
        elif coverage_counts['available'] or coverage_counts['partial']:
            coverage_status = 'partial'
        else:
            coverage_status = 'unavailable'
        if not routes:
            analysis_message = 'No HGV routes were returned.'
        elif weather_error:
            analysis_message = f'{len(routes)} HGV route option(s) returned; weather provider data is unavailable.'
        elif coverage_status != 'available':
            analysis_message = f'{len(routes)} HGV route option(s) returned with {coverage_status} weather coverage.'
        else:
            analysis_message = f'{len(routes)} HGV route option(s) returned; weather and risk analysis completed.'
        return Response(
            {
                'status': 'accepted',
                'message': analysis_message,
                'trip': {
                    'origin': trip['origin'],
                    'destination': trip['destination'],
                    'departure_datetime': trip['departure_datetime'].isoformat(),
                    'load_weight_lb': str(trip['load_weight_lb']),
                    'checkpoint_interval_miles': trip['checkpoint_interval_miles'],
                },
                'routes': analyzed_routes,
                'recommendation': recommendation,
                'forecast_coverage': {
                    'status': coverage_status,
                    'available_checkpoints': coverage_counts['available'],
                    'partial_checkpoints': coverage_counts['partial'],
                    'unavailable_checkpoints': coverage_counts['unavailable'],
                    'provider_error': weather_error,
                },
            },
            status=status.HTTP_200_OK,
        )
