"""Financial goals (Phase 17D; progress from services/goals.py).

GET    /api/goals/        active goals, each with its progress fields
POST   /api/goals/        {goal_type, label, target_value, period, start_date, end_date}
PATCH  /api/goals/{id}/   label and/or target_value only
DELETE /api/goals/{id}/   soft delete (is_active=false)
Reads: any role; writes: owner/admin. Every change is audit-logged.
"""

from rest_framework import mixins, status, viewsets
from rest_framework.request import Request
from rest_framework.response import Response

from apps.goals.serializers import GoalSerializer, GoalUpdateSerializer
from apps.workspaces.audit import diff, log_action
from apps.workspaces.mixins import WorkspaceScopeMixin
from apps.workspaces.models import FinancialGoal
from invoiceflow.utils.views import EnvelopeMixin
from services import goals


def _snapshot(goal: FinancialGoal) -> dict:
    return {
        "goal_type": goal.goal_type,
        "label": goal.label,
        "target_value_paise": goal.target_value_paise,
        "period": goal.period,
        "start_date": goal.start_date.isoformat(),
        "end_date": goal.end_date.isoformat(),
        "is_active": goal.is_active,
    }


class GoalViewSet(
    EnvelopeMixin,
    WorkspaceScopeMixin,
    mixins.ListModelMixin,
    mixins.CreateModelMixin,
    mixins.UpdateModelMixin,
    mixins.DestroyModelMixin,
    viewsets.GenericViewSet,
):
    queryset = FinancialGoal.objects.filter(is_active=True)
    pagination_class = None  # a handful per workspace
    http_method_names = ["get", "post", "patch", "delete", "head", "options"]

    def get_serializer_class(self):
        return GoalUpdateSerializer if self.action == "partial_update" else GoalSerializer

    def get_queryset(self):
        return super().get_queryset().order_by("-created_at", "id")

    def _with_progress(self, goal: FinancialGoal) -> dict:
        return {
            **GoalSerializer(goal).data,
            **goals.compute_goal_progress(self.get_workspace(), goal),
        }

    def list(self, request: Request, *args, **kwargs) -> Response:
        return Response([self._with_progress(g) for g in self.get_queryset()])

    def create(self, request: Request, *args, **kwargs) -> Response:
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        goal = serializer.save(workspace=self.get_workspace())
        log_action(request, goal, "created", _snapshot(goal), entity_type="financial_goal")
        return Response(self._with_progress(goal), status=status.HTTP_201_CREATED)

    def partial_update(self, request: Request, *args, **kwargs) -> Response:
        goal = self.get_object()
        before = _snapshot(goal)
        serializer = self.get_serializer(goal, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        goal = serializer.save()
        changes = diff(before, _snapshot(goal))
        if changes:
            log_action(request, goal, "updated", changes, entity_type="financial_goal")
        return Response(self._with_progress(goal))

    def destroy(self, request: Request, *args, **kwargs) -> Response:
        goal = self.get_object()
        goal.is_active = False
        goal.save(update_fields=["is_active"])
        log_action(
            request,
            goal,
            "deleted",
            {"is_active": {"before": True, "after": False}},
            entity_type="financial_goal",
        )
        return Response(status=status.HTTP_204_NO_CONTENT)
