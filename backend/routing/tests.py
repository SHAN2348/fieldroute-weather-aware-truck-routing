from unittest.mock import patch
from datetime import timedelta, timezone

import requests
from django.test import SimpleTestCase, override_settings
from rest_framework import status
from rest_framework.test import APITestCase

from .services.heigit import (
    DIRECTIONS_URL,
    GEOCODING_URL,
    HeiGITError,
    geocode_location,
    get_hgv_routes,
)
from .services.open_meteo import WeatherServiceError


class TripAnalyzeAPITests(APITestCase):
    url = '/api/trips/analyze/'
    valid_payload = {
        'origin': 'Boston, MA',
        'destination': 'Albany, NY',
        'departure_datetime': '2026-12-16T08:30:00Z',
        'load_weight_lb': '28000',
        'checkpoint_interval_miles': 25,
    }

    @patch('routing.views.get_hgv_routes', return_value=[])
    @patch('routing.views.geocode_location', side_effect=[[-71.0589, 42.3601], [-73.7562, 42.6526]])
    def test_valid_request_returns_analysis_response_shape(self, _geocode, _routes):
        response = self.client.post(self.url, self.valid_payload, format='json')

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data['status'], 'accepted')
        self.assertEqual(response.data['trip']['checkpoint_interval_miles'], 25)
        self.assertEqual(response.data['routes'], [])
        self.assertEqual(response.data['recommendation']['status'], 'no_routes')
        self.assertEqual(response.data['forecast_coverage']['status'], 'not_requested')

    @patch('routing.views.get_hgv_routes', return_value=[])
    @patch('routing.views.geocode_location', side_effect=[[-71.0589, 42.3601], [-73.7562, 42.6526]])
    def test_valid_timezone_aware_datetime_is_accepted(self, _geocode, _routes):
        payload = {**self.valid_payload, 'departure_datetime': '2026-12-16T08:30:00+05:30'}
        response = self.client.post(self.url, payload, format='json')

        self.assertEqual(response.status_code, status.HTTP_200_OK)

    def test_date_only_datetime_is_rejected(self):
        payload = {**self.valid_payload, 'departure_datetime': '2026-12-16'}
        response = self.client.post(self.url, payload, format='json')

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('departure_datetime', response.data)

    def test_malformed_datetime_is_rejected(self):
        payload = {**self.valid_payload, 'departure_datetime': 'not-a-date'}
        response = self.client.post(self.url, payload, format='json')

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('departure_datetime', response.data)

    def test_timezone_naive_datetime_is_rejected(self):
        payload = {**self.valid_payload, 'departure_datetime': '2026-12-16T08:30:00'}
        response = self.client.post(self.url, payload, format='json')

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('departure_datetime', response.data)

    def test_missing_required_field_is_rejected(self):
        payload = {key: value for key, value in self.valid_payload.items() if key != 'origin'}
        response = self.client.post(self.url, payload, format='json')

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('origin', response.data)

    def test_invalid_interval_is_rejected(self):
        payload = {**self.valid_payload, 'checkpoint_interval_miles': 15}
        response = self.client.post(self.url, payload, format='json')

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('checkpoint_interval_miles', response.data)

    def test_non_positive_load_is_rejected(self):
        payload = {**self.valid_payload, 'load_weight_lb': 0}
        response = self.client.post(self.url, payload, format='json')

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('load_weight_lb', response.data)

    def test_negative_load_is_rejected(self):
        payload = {**self.valid_payload, 'load_weight_lb': '-1'}
        response = self.client.post(self.url, payload, format='json')

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('load_weight_lb', response.data)

    def test_nonnumeric_load_is_rejected(self):
        payload = {**self.valid_payload, 'load_weight_lb': 'heavy'}
        response = self.client.post(self.url, payload, format='json')

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('load_weight_lb', response.data)


@override_settings(OPENROUTESERVICE_API_KEY='test-key')
class HeiGITServiceTests(SimpleTestCase):
    def response(self, payload, status_code=200):
        response = requests.Response()
        response.status_code = status_code
        response._content = __import__('json').dumps(payload).encode()
        return response

    def route_feature(self):
        return {
            'type': 'Feature',
            'geometry': {'type': 'LineString', 'coordinates': [[-71.05, 42.36], [-73.75, 42.65]]},
            'properties': {
                'summary': {'distance': 280000, 'duration': 14400},
                'segments': [{'distance': 280000, 'duration': 14400, 'steps': []}],
            },
        }

    @patch('routing.services.heigit.requests.request')
    def test_successful_geocoding_returns_lon_lat(self, request):
        request.return_value = self.response({
            'features': [{'geometry': {'coordinates': [-71.05, 42.36]}}],
        })

        self.assertEqual(geocode_location('Boston, MA'), [-71.05, 42.36])
        self.assertEqual(request.call_args.args[:2], ('GET', GEOCODING_URL))
        self.assertEqual(request.call_args.kwargs['params'], {'text': 'Boston, MA'})

    @patch('routing.services.heigit.requests.request')
    def test_no_geocoding_results_raise_provider_error(self, request):
        request.return_value = self.response({'features': []})

        with self.assertRaisesMessage(HeiGITError, 'No location results'):
            geocode_location('Nowhere')

    @patch('routing.services.heigit.requests.request')
    def test_successful_route_response_preserves_geometry_and_segments(self, request):
        request.return_value = self.response({'features': [self.route_feature()]})

        routes = get_hgv_routes([-71.05, 42.36], [-71.2, 42.4])

        self.assertEqual(len(routes), 1)
        self.assertEqual(routes[0]['geometry']['type'], 'LineString')
        self.assertAlmostEqual(routes[0]['distance_miles'], 173.98, places=2)
        self.assertEqual(routes[0]['duration_seconds'], 14400.0)
        self.assertEqual(len(routes[0]['segments']), 1)
        self.assertIn('alternative_routes', request.call_args.kwargs['json'])

    @patch('routing.services.heigit.requests.request')
    def test_provider_http_error_is_reported_without_response_body(self, request):
        request.return_value = self.response({'error': 'private detail'}, status_code=503)

        with self.assertRaisesMessage(HeiGITError, 'HTTP 503') as raised:
            geocode_location('Boston')
        self.assertNotIn('private detail', str(raised.exception))

    @patch('routing.services.heigit.requests.request', side_effect=requests.Timeout)
    def test_provider_timeout_is_reported(self, _request):
        with self.assertRaisesMessage(HeiGITError, 'timed out'):
            geocode_location('Boston')

    @patch('routing.services.heigit.requests.request')
    def test_missing_or_malformed_route_data_is_rejected(self, request):
        request.return_value = self.response({'features': [self.route_feature() | {'properties': {}}]})

        with self.assertRaisesMessage(HeiGITError, 'malformed route data'):
            get_hgv_routes([-71.05, 42.36], [-73.75, 42.65])

    @patch('routing.services.heigit.requests.request')
    def test_fewer_alternative_routes_are_returned_honestly(self, request):
        request.return_value = self.response({'features': [self.route_feature(), self.route_feature()]})

        routes = get_hgv_routes([-71.05, 42.36], [-73.75, 42.65])

        self.assertEqual(len(routes), 2)
        self.assertEqual([route['id'] for route in routes], ['route-1', 'route-2'])

    @patch('routing.services.heigit.requests.request')
    def test_alternatives_are_not_requested_when_straight_line_exceeds_limit(self, request):
        request.return_value = self.response({'features': [self.route_feature()]})

        get_hgv_routes([-71.05, 42.36], [-73.75, 42.65])

        self.assertNotIn('alternative_routes', request.call_args.kwargs['json'])


class TripAnalysisWorkflowTests(APITestCase):
    url = '/api/trips/analyze/'
    payload = {
        'origin': 'Origin',
        'destination': 'Destination',
        'departure_datetime': '2026-12-16T08:30:00Z',
        'load_weight_lb': '28000',
        'checkpoint_interval_miles': 10,
    }

    def route(self, route_id='route-1', far=False):
        end_lon = -70.5 if far else -71.0
        return {
            'id': route_id,
            'geometry': {'type': 'LineString', 'coordinates': [[-71.05, 42.36], [end_lon, 42.36]]},
            'distance_miles': 25 if far else 2.5,
            'duration_seconds': 3600,
            'segments': [],
        }

    def available_weather(self, checkpoints, departure_datetime=None):
        return [{
            'checkpoint_id': checkpoint['checkpoint_id'],
            'requested_time': checkpoint['estimated_arrival_time'],
            'forecast_time': checkpoint['estimated_arrival_time'],
            'weather': {'wind_speed_mph': 10, 'rain_in_per_hour': 0, 'snowfall_in_per_hour': 0},
            'status': 'available',
            'hourly_forecast': [{
                'hour_offset': hour,
                'requested_time': (departure_datetime.astimezone(timezone.utc) + timedelta(hours=hour)).isoformat(),
                'forecast_time': (departure_datetime.astimezone(timezone.utc) + timedelta(hours=hour)).isoformat(),
                'weather': {'wind_speed_mph': 10, 'rain_in_per_hour': 0, 'snowfall_in_per_hour': 0},
                'status': 'available',
            } for hour in range(49)],
        } for checkpoint in checkpoints]

    @patch('routing.views.get_weather_for_checkpoints')
    @patch('routing.views.get_hgv_routes')
    @patch('routing.views.geocode_location', side_effect=[[-71.05, 42.36], [-71.0, 42.36]])
    def test_successful_mocked_workflow_returns_complete_response(self, _geocode, get_routes, get_weather):
        get_routes.return_value = [self.route()]
        get_weather.side_effect = self.available_weather

        response = self.client.post(self.url, self.payload, format='json')

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data['forecast_coverage']['status'], 'available')
        self.assertEqual(len(response.data['routes']), 1)
        route = response.data['routes'][0]
        self.assertEqual(route['geometry']['type'], 'LineString')
        self.assertIn('distance_miles', route)
        self.assertIn('duration_seconds', route)
        self.assertGreaterEqual(len(route['checkpoints']), 2)
        self.assertIn('risk_metrics', route)
        self.assertIn('weather', route['checkpoints'][0])
        self.assertEqual(len(route['checkpoints'][0]['hourly_forecast']), 49)
        self.assertEqual(route['checkpoints'][0]['hourly_forecast'][48]['hour_offset'], 48)
        self.assertEqual(route['checkpoints'][0]['weather'], {
            'wind_speed_mph': 10, 'rain_in_per_hour': 0, 'snowfall_in_per_hour': 0,
        })
        self.assertEqual(route['checkpoints'][0]['risk']['overall'], 'Low')
        self.assertEqual(response.data['recommendation']['status'], 'recommended')
        self.assertEqual(response.data['recommendation']['recommended_route_id'], 'route-1')

    @patch('routing.views.get_weather_for_checkpoints')
    @patch('routing.views.get_hgv_routes')
    @patch('routing.views.geocode_location', side_effect=[[-71.05, 42.36], [-70.5, 42.36]])
    def test_partial_weather_coverage_marks_segments_unassessed(self, _geocode, get_routes, get_weather):
        get_routes.return_value = [self.route(far=True)]

        def partial_weather(checkpoints, departure_datetime=None):
            results = self.available_weather(checkpoints, departure_datetime)
            results[1]['weather']['wind_speed_mph'] = None
            results[1]['status'] = 'partial'
            return results

        get_weather.side_effect = partial_weather
        response = self.client.post(self.url, self.payload, format='json')

        summary = response.data['routes'][0]['risk_metrics']
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data['forecast_coverage']['status'], 'partial')
        self.assertGreater(summary['unassessed_miles'], 0)
        self.assertEqual(summary['assessment_status'], 'partially_assessed')
        self.assertEqual(response.data['recommendation']['status'], 'unreliable')

    @patch('routing.views.geocode_location', side_effect=HeiGITError('No location results.'))
    def test_geocoding_failure_returns_sanitized_gateway_error(self, _geocode):
        response = self.client.post(self.url, self.payload, format='json')

        self.assertEqual(response.status_code, status.HTTP_502_BAD_GATEWAY)
        self.assertEqual(response.data['status'], 'error')
        self.assertIn('No location results', response.data['message'])

    @patch('routing.views.get_hgv_routes', side_effect=HeiGITError('The routing provider timed out.'))
    @patch('routing.views.geocode_location', side_effect=[[-71.05, 42.36], [-71.0, 42.36]])
    def test_routing_failure_returns_sanitized_gateway_error(self, _geocode, _routes):
        response = self.client.post(self.url, self.payload, format='json')

        self.assertEqual(response.status_code, status.HTTP_502_BAD_GATEWAY)
        self.assertEqual(response.data['status'], 'error')
        self.assertIn('timed out', response.data['message'])

    @patch('routing.views.get_weather_for_checkpoints', side_effect=WeatherServiceError('Weather provider returned HTTP 503.'))
    @patch('routing.views.get_hgv_routes')
    @patch('routing.views.geocode_location', side_effect=[[-71.05, 42.36], [-71.0, 42.36]])
    def test_weather_provider_failure_returns_routes_as_unavailable(self, _geocode, get_routes, _weather):
        get_routes.return_value = [self.route()]

        response = self.client.post(self.url, self.payload, format='json')

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data['forecast_coverage']['status'], 'unavailable')
        self.assertTrue(response.data['forecast_coverage']['provider_error'])
        self.assertEqual(response.data['routes'][0]['risk_metrics']['assessment_status'], 'unassessed')
        self.assertEqual(response.data['recommendation']['status'], 'unreliable')
        forecast = response.data['routes'][0]['checkpoints'][0]['hourly_forecast']
        self.assertEqual(len(forecast), 49)
        self.assertTrue(all(sample['status'] == 'unavailable' for sample in forecast))

    @patch('routing.views.geocode_location')
    def test_invalid_request_does_not_call_providers(self, geocode):
        payload = {**self.payload, 'checkpoint_interval_miles': 15}
        response = self.client.post(self.url, payload, format='json')

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        geocode.assert_not_called()

    @patch('routing.views.get_hgv_routes')
    @patch('routing.views.geocode_location', side_effect=[[-71.05, 42.36], [-71.0, 42.36]])
    def test_route_count_is_returned_honestly(self, _geocode, get_routes):
        get_routes.return_value = [self.route('route-1'), self.route('route-2')]

        response = self.client.post(self.url, self.payload, format='json')

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(len(response.data['routes']), 2)
        self.assertIn('2 HGV route option(s)', response.data['message'])
