from datetime import datetime, timedelta, timezone

from django.test import SimpleTestCase

from .services.checkpoints import EARTH_RADIUS_MILES, CheckpointGenerationError, generate_route_checkpoints


class RouteCheckpointTests(SimpleTestCase):
    departure = datetime(2026, 12, 16, 8, 0, tzinfo=timezone(timedelta(hours=5, minutes=30)))

    def route(self, **kwargs):
        route = {
            'geometry': {
                'type': 'LineString',
                'coordinates': [[0, 0], [0.5, 0], [1, 0]],
            },
            'duration_seconds': 7200,
            'segments': [],
        }
        route.update(kwargs)
        return route

    def test_all_approved_intervals_are_sampled_by_distance(self):
        for interval in (10, 25, 50):
            with self.subTest(interval=interval):
                checkpoints = generate_route_checkpoints(self.route(), interval, self.departure)
                distances = [item['distance_from_origin_miles'] for item in checkpoints]
                self.assertEqual(distances[0], 0)
                self.assertEqual(distances[-1], round(EARTH_RADIUS_MILES * 3.141592653589793 / 180, 4))
                self.assertTrue(all(b - a <= interval + 1e-3 for a, b in zip(distances, distances[1:])))

    def test_start_and_endpoint_are_included_without_duplicates(self):
        route = self.route(geometry={'type': 'LineString', 'coordinates': [[0, 0], [0.14473, 0]]})
        checkpoints = generate_route_checkpoints(route, 10, self.departure)

        self.assertEqual(checkpoints[0]['longitude'], 0)
        self.assertAlmostEqual(checkpoints[-1]['longitude'], 0.14473, places=6)
        positions = [(item['longitude'], item['latitude']) for item in checkpoints]
        self.assertEqual(len(positions), len(set(positions)))

    def test_coordinate_is_interpolated_at_distance_not_geometry_index(self):
        checkpoints = generate_route_checkpoints(self.route(), 25, self.departure)

        point = checkpoints[1]
        expected_lon = 25 / 69.093
        self.assertAlmostEqual(point['longitude'], expected_lon, delta=0.001)
        self.assertEqual(point['latitude'], 0)

    def test_provider_step_durations_drive_checkpoint_eta(self):
        route = self.route(segments=[{
            'steps': [
                {'way_points': [0, 1], 'duration': 1800},
                {'way_points': [1, 2], 'duration': 5400},
            ],
        }])
        checkpoints = generate_route_checkpoints(route, 25, self.departure)

        expected = self.departure + timedelta(seconds=1800 * (25 / (EARTH_RADIUS_MILES * 3.141592653589793 / 360)))
        self.assertEqual(checkpoints[1]['estimated_arrival_time'], expected.isoformat())

    def test_invalid_step_durations_fall_back_to_proportional_total_duration(self):
        route = self.route(segments=[{'steps': [{'way_points': [0, 1], 'duration': 'bad'}]}])
        checkpoints = generate_route_checkpoints(route, 25, self.departure)

        expected = self.departure + timedelta(seconds=7200 * (25 / (EARTH_RADIUS_MILES * 3.141592653589793 / 180)))
        self.assertEqual(checkpoints[1]['estimated_arrival_time'], expected.isoformat())

    def test_timezone_offset_is_preserved_in_checkpoint_eta(self):
        checkpoint = generate_route_checkpoints(self.route(), 50, self.departure)[1]

        self.assertTrue(checkpoint['estimated_arrival_time'].endswith('+05:30'))

    def test_output_contains_open_meteo_checkpoint_fields(self):
        checkpoint = generate_route_checkpoints(self.route(), 50, self.departure)[0]

        self.assertTrue({'checkpoint_id', 'latitude', 'longitude', 'estimated_arrival_time'} <= checkpoint.keys())
        self.assertEqual(checkpoint['sequence'], 1)

    def test_invalid_geometry_is_rejected(self):
        for geometry in (None, {'type': 'Point', 'coordinates': [0, 0]},
                         {'type': 'LineString', 'coordinates': [[0, 0], ['bad', 1]]}):
            with self.subTest(geometry=geometry), self.assertRaises(CheckpointGenerationError):
                generate_route_checkpoints(self.route(geometry=geometry), 25, self.departure)

    def test_zero_length_route_returns_one_start_checkpoint(self):
        route = self.route(geometry={'type': 'LineString', 'coordinates': [[2, 3], [2, 3]]}, duration_seconds=None)

        checkpoints = generate_route_checkpoints(route, 10, self.departure)

        self.assertEqual(len(checkpoints), 1)
        self.assertEqual(checkpoints[0]['distance_from_origin_miles'], 0)
        self.assertEqual(checkpoints[0]['estimated_arrival_time'], self.departure.isoformat())

    def test_invalid_interval_and_missing_total_duration_are_rejected(self):
        with self.assertRaises(CheckpointGenerationError):
            generate_route_checkpoints(self.route(), 15, self.departure)
        with self.assertRaisesMessage(CheckpointGenerationError, 'total route duration'):
            generate_route_checkpoints(self.route(duration_seconds=None), 25, self.departure)
        with self.assertRaisesMessage(CheckpointGenerationError, 'total route duration'):
            generate_route_checkpoints(self.route(duration_seconds=0), 25, self.departure)

    def test_timezone_naive_departure_is_rejected(self):
        with self.assertRaisesMessage(CheckpointGenerationError, 'include a timezone'):
            generate_route_checkpoints(self.route(), 25, datetime(2026, 12, 16, 8))
