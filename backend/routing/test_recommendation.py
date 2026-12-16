from django.test import SimpleTestCase

from .services.recommendation import recommend_route


class RouteRecommendationTests(SimpleTestCase):
    def route(self, route_id, *, severe=0, high=0, average=0, duration=100,
              assessment='fully_assessed', no_travel=0):
        return {
            'id': route_id,
            'duration_seconds': duration,
            'risk_metrics': {
                'severe_miles': severe,
                'high_miles': high,
                'average_risk_score': average,
                'no_travel_miles': no_travel,
                'assessment_status': assessment,
            },
        }

    def test_routes_rank_in_lexicographic_priority_order(self):
        routes = [
            self.route('severe_worst', severe=1, high=0, average=0, duration=1),
            self.route('high_worst', severe=0, high=2, average=0, duration=1),
            self.route('average_worst', severe=0, high=1, average=2, duration=500),
            self.route('time_winner', severe=0, high=1, average=1, duration=100),
            self.route('time_later', severe=0, high=1, average=1, duration=200),
        ]

        result = recommend_route(routes)

        self.assertEqual(result['recommended_route_id'], 'time_winner')
        self.assertEqual(result['ranked_route_ids'], [
            'time_winner', 'time_later', 'average_worst', 'high_worst', 'severe_worst',
        ])

    def test_no_travel_routes_are_excluded_when_safe_route_exists(self):
        result = recommend_route([
            self.route('unsafe', severe=0, no_travel=1),
            self.route('safe', severe=2, high=3, average=4, duration=500),
        ])

        self.assertEqual(result['recommended_route_id'], 'safe')
        self.assertEqual(result['ranked_route_ids'], ['safe'])

    def test_all_routes_with_no_travel_return_no_safe_route(self):
        result = recommend_route([
            self.route('unsafe-a', no_travel=1), self.route('unsafe-b', no_travel=5),
        ])

        self.assertEqual(result['status'], 'no_safe_route')
        self.assertEqual(result['message'], 'No safe route available.')
        self.assertIsNone(result['recommended_route_id'])

    def test_no_fully_assessable_routes_return_unreliable(self):
        result = recommend_route([
            self.route('partial-a', assessment='partially_assessed'),
            self.route('partial-b', assessment='unassessed'),
        ])

        self.assertEqual(result['status'], 'unreliable')
        self.assertIn('reliable recommendation cannot be made', result['message'])

    def test_no_routes_are_reported_without_recommendation(self):
        result = recommend_route([])

        self.assertEqual(result['status'], 'no_routes')
        self.assertIsNone(result['recommended_route_id'])
