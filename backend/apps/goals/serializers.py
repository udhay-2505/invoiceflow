from rest_framework import serializers

from apps.workspaces.models import FinancialGoal
from invoiceflow.utils.fields import AmountField, paise_to_str

Goal = FinancialGoal.GoalType
MAX_BASIS_POINTS = 10_000  # 100%


def target_display(goal_type: str, value: int) -> str:
    """The target as entered: rupees, percent or a count, as a decimal string."""
    if goal_type == Goal.NEW_CLIENTS:
        return str(value // 100)
    return paise_to_str(value)


class GoalSerializer(serializers.ModelSerializer):
    """`target_value` is entered as rupees (revenue / overdue goals), a percentage
    (collection_rate, e.g. "95" or "92.5") or a whole number (new_clients); it's stored ×100
    in target_value_paise: paise, basis points or count × 100."""

    target_value = AmountField(
        source="target_value_paise", positive=True, required=True, allow_null=False
    )
    label = serializers.CharField(max_length=255)

    class Meta:
        model = FinancialGoal
        fields = [
            "id",
            "goal_type",
            "label",
            "target_value",
            "target_value_paise",
            "period",
            "start_date",
            "end_date",
            "is_active",
            "created_at",
        ]
        read_only_fields = ["id", "target_value_paise", "is_active", "created_at"]

    def validate_label(self, value: str) -> str:
        value = " ".join(value.split())
        if not value:
            raise serializers.ValidationError("Enter a label.")
        return value

    def to_representation(self, instance):
        data = super().to_representation(instance)
        data["target_value"] = target_display(instance.goal_type, instance.target_value_paise)
        return data

    def validate(self, attrs):
        goal_type = attrs.get("goal_type") or getattr(self.instance, "goal_type", None)
        start = attrs.get("start_date") or getattr(self.instance, "start_date", None)
        end = attrs.get("end_date") or getattr(self.instance, "end_date", None)
        if start and end and end <= start:
            raise serializers.ValidationError({"end_date": ["Must be after the start date."]})
        target = attrs.get("target_value_paise")
        if target is not None:
            if goal_type == Goal.COLLECTION_RATE and target > MAX_BASIS_POINTS:
                raise serializers.ValidationError(
                    {"target_value": ["Enter a percentage up to 100."]}
                )
            if goal_type == Goal.NEW_CLIENTS and target % 100:
                raise serializers.ValidationError(
                    {"target_value": ["Enter a whole number of clients."]}
                )
        return attrs


class GoalUpdateSerializer(GoalSerializer):
    """PATCH: only the label and the target can change once a goal is set."""

    EDITABLE = {"label", "target_value"}

    def to_internal_value(self, data):
        locked = sorted(set(data) - self.EDITABLE) if hasattr(data, "keys") else []
        if locked:
            raise serializers.ValidationError(
                {name: ["Can't be changed once the goal is set."] for name in locked}
            )
        return super().to_internal_value(data)
