from rest_framework import serializers

from apps.workspaces.models import BusinessAlert


class BusinessAlertSerializer(serializers.ModelSerializer):
    class Meta:
        model = BusinessAlert
        fields = [
            "id",
            "alert_type",
            "severity",
            "title",
            "body",
            "entity_type",
            "entity_id",
            "is_dismissed",
            "created_at",
            "dismissed_at",
            "dismissed_by",
        ]
        read_only_fields = fields


class DismissAllSerializer(serializers.Serializer):
    alert_type = serializers.CharField(required=False, max_length=50)
    severity = serializers.ChoiceField(choices=BusinessAlert.Severity.choices, required=False)

    def validate(self, attrs):
        if bool(attrs.get("alert_type")) == bool(attrs.get("severity")):
            raise serializers.ValidationError("Give either alert_type or severity (one of them).")
        return attrs
