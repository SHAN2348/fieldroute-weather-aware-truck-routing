from django.test import SimpleTestCase

from .services.risk import (
    RiskCalculationError,
    calculate_route_risk,
    classify_rain,
    classify_snowfall,
    classify_wind,
)


class WeatherRiskClassificationTests(SimpleTestCase):
    def test_wind_threshold_boundaries(self):
        cases = [
            (0, 'Low'), (24.999, 'Low'), (25, 'Moderate'), (34.999, 'Moderate'),
            (35, 'High'), (44.999, 'High'), (45, 'Severe'), (54.999, 'Severe'),
            (55, 'No Travel'), (80, 'No Travel'), (None, None),
        ]
        for value, expected in cases:
            with self.subTest(value=value):
                self.assertEqual(classify_wind(value), expected)

    def test_rain_threshold_boundaries(self):
        cases = [
            (0, 'Low'), (0.099999, 'Low'), (0.10, 'Moderate'), (0.249999, 'Moderate'),
            (0.25, 'High'), (0.499999, 'High'), (0.50, 'Severe'), (1.00, 'Severe'),
            (1.000001, 'No Travel'), (None, None),
        ]
        for value, expected in cases:
            with self.subTest(value=value):
                self.assertEqual(classify_rain(value), expected)

    def test_snowfall_threshold_boundaries(self):
        cases = [
            (0, 'Low'), (0.499999, 'Low'), (0.5, 'Moderate'), (0.999999, 'Moderate'),
            (1.0, 'High'), (1.999999, 'High'), (2.0, 'Severe'), (3.0, 'Severe'),
            (3.000001, 'No Travel'), (None, None),
        ]
        for value, expected in cases:
            with self.subTest(value=value):
                self.assertEqual(classify_snowfall(value), expected)

    def test_load_specific_wind_rules_and_exact_load_boundaries(self):
        self.assertEqual(self.checkpoint_risk(55, 1)['overall'], 'No Travel')
        self.assertEqual(self.checkpoint_risk(45, 30000)['overall'], 'Severe')
        self.assertEqual(self.checkpoint_risk(45, 30000.01)['overall'], 'No Travel')
        self.assertEqual(self.checkpoint_risk(35, 40000)['overall'], 'High')
        self.assertEqual(self.checkpoint_risk(35, 40000.01)['overall'], 'Severe')

    def test_highest_weather_risk_wins_and_load_risk_is_applied(self):
        result = self.checkpoint_risk(36, 41000, rain=0.6, snow=0.1)

        self.assertEqual(result['individual'], {'wind': 'Severe', 'rain': 'Severe', 'snowfall': 'Low'})
        self.assertEqual(result['overall'], 'Severe')

    def test_highest_weather_hazard_can_raise_overall_above_wind(self):
        result = self.checkpoint_risk(20, 10000, rain=1.01, snow=0)

        self.assertEqual(result['individual']['wind'], 'Low')
        self.assertEqual(result['individual']['rain'], 'No Travel')
        self.assertEqual(result['overall'], 'No Travel')

    def checkpoint_risk(self, wind, load, rain=0.0, snow=0.0, status='available'):
        return calculate_route_risk(
            [{'distance_from_origin_miles': 0, 'status': status, 'weather': {
                'wind_speed_mph': wind, 'rain_in_per_hour': rain, 'snowfall_in_per_hour': snow,
            }}],
            load,
        )['checkpoints'][0]['risk']


class RouteRiskAggregationTests(SimpleTestCase):
    def checkpoint(self, distance, wind=10, rain=0, snow=0, status='available'):
        return {
            'distance_from_origin_miles': distance,
            'status': status,
            'weather': {
                'wind_speed_mph': wind,
                'rain_in_per_hour': rain,
                'snowfall_in_per_hour': snow,
            },
        }

    def test_checkpoint_risk_is_assigned_to_following_segment_only(self):
        result = calculate_route_risk([
            self.checkpoint(0, wind=20),
            self.checkpoint(10, wind=30),
            self.checkpoint(25, wind=50),
            self.checkpoint(30, wind=55),
        ], 10000)
        summary = result['summary']

        self.assertEqual(summary['low_miles'], 10)
        self.assertEqual(summary['moderate_miles'], 15)
        self.assertEqual(summary['severe_miles'], 5)
        self.assertEqual(summary['no_travel_miles'], 0)
        self.assertEqual(summary['total_route_distance_miles'], 30)

    def test_miles_are_not_double_counted_and_endpoint_has_no_outgoing_segment(self):
        result = calculate_route_risk([
            self.checkpoint(0, wind=50), self.checkpoint(10, wind=55), self.checkpoint(20, wind=10),
        ], 10000)['summary']

        categorized = sum(result[key] for key in (
            'low_miles', 'moderate_miles', 'high_miles', 'severe_miles', 'no_travel_miles',
        ))
        self.assertEqual(categorized, 20)
        self.assertEqual(result['severe_miles'], 10)
        self.assertEqual(result['total_route_distance_miles'], 20)

    def test_distance_weighted_average_uses_only_assessed_miles(self):
        result = calculate_route_risk([
            self.checkpoint(0, wind=10),
            self.checkpoint(10, wind=40),
            self.checkpoint(20, wind=55),
        ], 10000)['summary']

        self.assertEqual(result['average_risk_score'], 1.0)
        self.assertEqual(result['assessed_miles'], 20)

    def test_fully_assessed_route_summary(self):
        summary = calculate_route_risk([
            self.checkpoint(0), self.checkpoint(12),
        ], 10000)['summary']

        self.assertEqual(summary['assessment_status'], 'fully_assessed')
        self.assertEqual(summary['assessed_miles'], 12)
        self.assertEqual(summary['unassessed_miles'], 0)

    def test_missing_and_partially_unavailable_weather_remain_unassessed(self):
        result = calculate_route_risk([
            self.checkpoint(0, wind=10),
            self.checkpoint(10, wind=None, status='partial'),
            self.checkpoint(20, wind=10),
        ], 10000)
        summary = result['summary']

        self.assertEqual(result['checkpoints'][1]['risk']['overall'], None)
        self.assertEqual(summary['assessment_status'], 'partially_assessed')
        self.assertEqual(summary['low_miles'], 10)
        self.assertEqual(summary['assessed_miles'], 10)
        self.assertEqual(summary['unassessed_miles'], 10)
        self.assertEqual(summary['total_route_distance_miles'], 20)

    def test_fully_unassessed_route_has_no_average_score(self):
        summary = calculate_route_risk([
            self.checkpoint(0, status='unavailable'), self.checkpoint(5, status='unavailable'),
        ], 10000)['summary']

        self.assertEqual(summary['assessment_status'], 'unassessed')
        self.assertIsNone(summary['average_risk_score'])
        self.assertEqual(summary['unassessed_miles'], 5)

    def test_invalid_checkpoint_and_weather_inputs_are_rejected(self):
        bad_inputs = [
            ([], 10000),
            ([self.checkpoint(-1)], 10000),
            ([self.checkpoint(0), self.checkpoint(0)], 10000),
            ([self.checkpoint(0, wind='windy')], 10000),
            ([self.checkpoint(0, rain=-0.1)], 10000),
            ([self.checkpoint(0)], 0),
        ]
        for checkpoints, load in bad_inputs:
            with self.subTest(checkpoints=checkpoints, load=load), self.assertRaises(RiskCalculationError):
                calculate_route_risk(checkpoints, load)
