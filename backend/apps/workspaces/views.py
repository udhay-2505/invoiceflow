"""GET /api/audit-log/ — read-only, workspace-scoped audit trail.

Latest 50 entries, newest first. Filters: ?entity_type=&entity_id=&action=
There is deliberately no create/update/delete endpoint.
"""

from uuid import UUID

from rest_framework.exceptions import ValidationError
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.workspaces.mixins import WorkspaceScopeMixin
from apps.workspaces.models import AuditLog
from invoiceflow.utils.views import EnvelopeMixin

AUDIT_LOG_LIMIT = 50


class AuditLogView(EnvelopeMixin, WorkspaceScopeMixin, APIView):
    def get(self, request: Request) -> Response:
        params = request.query_params
        qs = AuditLog.objects.filter(workspace=self.get_workspace()).select_related("actor")
        entity_type = params.get("entity_type", "").strip()
        if entity_type:
            qs = qs.filter(entity_type=entity_type)
        entity_id = params.get("entity_id", "").strip()
        if entity_id:
            try:
                qs = qs.filter(entity_id=UUID(entity_id))
            except ValueError as exc:
                raise ValidationError({"entity_id": ["Must be a valid id."]}) from exc
        action = params.get("action", "").strip()
        if action:
            if len(action) > 50:
                raise ValidationError({"action": ["Unknown action."]})
            qs = qs.filter(action=action)
        entries = qs.order_by("-created_at", "-id")[:AUDIT_LOG_LIMIT]
        return Response(
            [
                {
                    "id": str(entry.id),
                    "entity_type": entry.entity_type,
                    "entity_id": str(entry.entity_id),
                    "action": entry.action,
                    "actor_name": entry.actor.name if entry.actor else "System",
                    "changes": entry.changes,
                    "created_at": entry.created_at.isoformat(),
                }
                for entry in entries
            ]
        )
