from django.urls import path

from .views import TripAnalyzeView

urlpatterns = [
    path('trips/analyze/', TripAnalyzeView.as_view(), name='trip-analyze'),
]
