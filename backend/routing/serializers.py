from decimal import Decimal
import re

from rest_framework import serializers


class ISO8601AwareDateTimeField(serializers.DateTimeField):
    """Accept ISO 8601 date-times only when they include an explicit offset."""

    iso8601_aware_pattern = re.compile(
        r'^\d{4}-\d{2}-\d{2}[Tt]\d{2}:\d{2}'
        r'(?::\d{2}(?:\.\d+)?)?'
        r'(?:[Zz]|[+-]\d{2}:?\d{2})$'
    )

    def to_internal_value(self, value):
        if not isinstance(value, str) or not self.iso8601_aware_pattern.fullmatch(value):
            raise serializers.ValidationError(
                'Use an ISO 8601 date-time with an explicit timezone or UTC offset.'
            )
        return super().to_internal_value(value)


class TripAnalysisRequestSerializer(serializers.Serializer):
    origin = serializers.CharField(max_length=255, trim_whitespace=True)
    destination = serializers.CharField(max_length=255, trim_whitespace=True)
    departure_datetime = ISO8601AwareDateTimeField()
    load_weight_lb = serializers.DecimalField(max_digits=10, decimal_places=2, min_value=Decimal('0.01'))
    checkpoint_interval_miles = serializers.ChoiceField(choices=(10, 25, 50), default=25)

    def validate_origin(self, value):
        if not value:
            raise serializers.ValidationError('Origin must not be blank.')
        return value

    def validate_destination(self, value):
        if not value:
            raise serializers.ValidationError('Destination must not be blank.')
        return value
