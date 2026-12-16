import json
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

import requests
from django.test import SimpleTestCase

from .services.open_meteo import FORECAST_URL, WeatherServiceError, get_weather_for_checkpoints


class OpenMeteoWeatherTests(SimpleTestCase):
    checkpoints = [
        {
            'checkpoint_id': 'cp-1',
            'latitude': 42.36,
            'longitude': -71.06,
            'estimated_arrival_time': '2026-12-16T09:20:00-05:00',
        },
    ]

    def payload(self, *, times=None, wind=None, rain=None, snow=None, units=None):
        return {
            'hourly_units': units or {
                'time': 'iso8601',
                'wind_speed_10m': 'km/h',
                'rain': 'mm',
                'snowfall': 'cm',
            },
            'hourly': {
                'time': times or ['2026-12-16T14:00', '2026-12-16T15:00'],
                'wind_speed_10m': wind if wind is not None else [16.09344, 32.18688],
                'rain': rain if rain is not None else [2.54, 5.08],
                'snowfall': snow if snow is not None else [2.54, 5.08],
            },
        }

    def ok_response(self, data):
        response = requests.Response()
        response.status_code = 200
        response._content = json.dumps(data).encode()
        return response

    @patch('routing.services.open_meteo.requests.get')
    def test_successful_batched_retrieval_and_nearest_timestamp(self, get):
        # Local arrival 09:20 at UTC-05 is 14:20 UTC; 14:00 is the nearer hour.
        get.return_value = self.ok_response([self.payload()])
        result = get_weather_for_checkpoints(self.checkpoints)

        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]['checkpoint_id'], 'cp-1')
        self.assertEqual(result[0]['forecast_time'], '2026-12-16T14:00:00+00:00')
        self.assertEqual(result[0]['weather'], {
            'wind_speed_mph': 10.0,
            'rain_in_per_hour': 0.1,
            'snowfall_in_per_hour': 1.0,
        })
        self.assertEqual(result[0]['status'], 'available')
        self.assertEqual(get.call_args.args[0], FORECAST_URL)
        self.assertEqual(get.call_args.kwargs['params']['wind_speed_unit'], 'mph')
        self.assertEqual(get.call_args.kwargs['params']['precipitation_unit'], 'inch')

    @patch('routing.services.open_meteo.requests.get')
    def test_values_already_in_requested_units_are_not_converted_again(self, get):
        units = {'time': 'iso8601', 'wind_speed_10m': 'mph', 'rain': 'inch', 'snowfall': 'inch'}
        get.return_value = self.ok_response([self.payload(wind=[20, 30], rain=[0.2, 0.3], snow=[0.5, 0.7], units=units)])

        result = get_weather_for_checkpoints(self.checkpoints)[0]

        self.assertEqual(result['weather']['wind_speed_mph'], 20.0)
        self.assertEqual(result['weather']['rain_in_per_hour'], 0.2)
        self.assertEqual(result['weather']['snowfall_in_per_hour'], 0.5)

    @patch('routing.services.open_meteo.requests.get')
    def test_mp_per_hour_wind_unit_is_accepted_without_conversion(self, get):
        units = {'time': 'iso8601', 'wind_speed_10m': 'mp/h', 'rain': 'inch', 'snowfall': 'inch'}
        get.return_value = self.ok_response([
            self.payload(wind=[23.7, 30.0], rain=[0.2, 0.3], snow=[0.5, 0.7], units=units)
        ])

        result = get_weather_for_checkpoints(self.checkpoints)[0]

        self.assertEqual(result['weather']['wind_speed_mph'], 23.7)
        self.assertEqual(result['status'], 'available')

    @patch('routing.services.open_meteo.requests.get')
    def test_bounded_hourly_forecast_has_49_converted_samples_and_actual_timestamps(self, get):
        departure = '2026-12-16T18:50:00+05:30'  # 13:20 UTC
        first_forecast = datetime(2026, 12, 16, 13, tzinfo=timezone.utc)
        times = [(first_forecast + timedelta(hours=hour)).strftime('%Y-%m-%dT%H:%M')
                 for hour in range(50)]
        units = {'time': 'iso8601', 'wind_speed_10m': 'mp/h', 'rain': 'mm', 'snowfall': 'cm'}
        payload = self.payload(
            times=times,
            wind=[23.7] * len(times),
            rain=[2.54] * len(times),
            snow=[2.54] * len(times),
            units=units,
        )
        get.return_value = self.ok_response([payload])

        result = get_weather_for_checkpoints(self.checkpoints, departure_datetime=departure)[0]
        series = result['hourly_forecast']

        self.assertEqual(len(series), 49)
        self.assertEqual([sample['hour_offset'] for sample in series], list(range(49)))
        self.assertEqual(series[0]['requested_time'], '2026-12-16T13:20:00+00:00')
        self.assertEqual(series[0]['forecast_time'], '2026-12-16T13:00:00+00:00')
        self.assertEqual(series[1]['forecast_time'], '2026-12-16T14:00:00+00:00')
        self.assertEqual(series[48]['forecast_time'], '2026-12-18T13:00:00+00:00')
        self.assertEqual(series[0]['weather'], {
            'wind_speed_mph': 23.7,
            'rain_in_per_hour': 0.1,
            'snowfall_in_per_hour': 1.0,
        })
        self.assertEqual(series[0]['status'], 'available')
        self.assertEqual(get.call_count, 1)
        # Arrival-time selection remains the same existing nearest-hour result.
        self.assertEqual(result['forecast_time'], '2026-12-16T14:00:00+00:00')
        self.assertEqual(result['weather'], {
            'wind_speed_mph': 23.7,
            'rain_in_per_hour': 0.1,
            'snowfall_in_per_hour': 1.0,
        })

    @patch('routing.services.open_meteo.requests.get')
    def test_hourly_forecast_marks_missing_fields_and_out_of_coverage_unavailable(self, get):
        payload = self.payload(
            times=['2026-12-16T13:00', '2026-12-16T14:00'],
            wind=[10, 20], rain=[None, 2.54], snow=[1, 2],
        )
        payload['hourly'].pop('snowfall')
        get.return_value = self.ok_response([payload])

        result = get_weather_for_checkpoints(
            self.checkpoints,
            departure_datetime='2026-12-16T13:20:00Z',
        )[0]
        series = result['hourly_forecast']

        self.assertEqual(series[0]['status'], 'partial')
        self.assertIsNone(series[0]['weather']['rain_in_per_hour'])
        self.assertIsNone(series[0]['weather']['snowfall_in_per_hour'])
        self.assertEqual(series[2]['status'], 'unavailable')
        self.assertIsNone(series[2]['forecast_time'])
        self.assertTrue(all(value is None for value in series[2]['weather'].values()))
        self.assertEqual(series[48]['status'], 'unavailable')

    @patch('routing.services.open_meteo.requests.get')
    def test_multiple_coordinates_are_sent_in_a_single_batch(self, get):
        second = {**self.checkpoints[0], 'checkpoint_id': 'cp-2', 'latitude': 42.4, 'longitude': -71.1}
        get.return_value = self.ok_response([self.payload(), self.payload()])

        result = get_weather_for_checkpoints([self.checkpoints[0], second])

        self.assertEqual([item['checkpoint_id'] for item in result], ['cp-1', 'cp-2'])
        self.assertEqual(get.call_count, 1)
        self.assertEqual(get.call_args.kwargs['params']['latitude'], '42.36,42.4')

    @patch('routing.services.open_meteo.requests.get')
    def test_missing_hourly_values_are_unavailable_not_low(self, get):
        payload = self.payload()
        payload['hourly']['rain'] = [None, None]
        payload['hourly']['snowfall'] = [None, None]
        get.return_value = self.ok_response([payload])

        result = get_weather_for_checkpoints(self.checkpoints)[0]

        self.assertEqual(result['status'], 'partial')
        self.assertIsNone(result['weather']['rain_in_per_hour'])
        self.assertIsNone(result['weather']['snowfall_in_per_hour'])

    @patch('routing.services.open_meteo.requests.get')
    def test_time_outside_forecast_coverage_is_unavailable(self, get):
        checkpoint = {**self.checkpoints[0], 'estimated_arrival_time': '2026-12-20T12:00:00Z'}
        get.return_value = self.ok_response([self.payload()])

        result = get_weather_for_checkpoints([checkpoint])[0]

        self.assertEqual(result['status'], 'unavailable')
        self.assertIsNone(result['forecast_time'])
        self.assertTrue(all(value is None for value in result['weather'].values()))

    @patch('routing.services.open_meteo.requests.get')
    def test_malformed_response_is_rejected(self, get):
        get.return_value = self.ok_response({'hourly': 'invalid'})

        with self.assertRaisesMessage(WeatherServiceError, 'malformed hourly data'):
            get_weather_for_checkpoints(self.checkpoints)

    @patch('routing.services.open_meteo.requests.get')
    def test_missing_hourly_structure_is_rejected(self, get):
        get.return_value = self.ok_response([{'hourly': 'invalid'}])

        with self.assertRaisesMessage(WeatherServiceError, 'malformed hourly data'):
            get_weather_for_checkpoints(self.checkpoints)

    @patch('routing.services.open_meteo.requests.get')
    def test_http_error_is_sanitized(self, get):
        response = requests.Response()
        response.status_code = 503
        response._content = b'{"secret":"must not be included"}'
        get.return_value = response

        with self.assertRaisesMessage(WeatherServiceError, 'HTTP 503') as raised:
            get_weather_for_checkpoints(self.checkpoints)
        self.assertNotIn('must not be included', str(raised.exception))

    @patch('routing.services.open_meteo.requests.get', side_effect=requests.Timeout)
    def test_timeout_is_handled_safely(self, _get):
        with self.assertRaisesMessage(WeatherServiceError, 'timed out'):
            get_weather_for_checkpoints(self.checkpoints)
