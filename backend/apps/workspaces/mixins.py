"""Workspace scoping for DRF views.

Every view that reads or writes workspace-owned data MUST inherit WorkspaceScopeMixin
(placed before the DRF generic class), so no queryset ever escapes the caller's workspace:

    class PartyViewSet(WorkspaceScopeMixin, viewsets.ModelViewSet):
        queryset = Party.objects.all()
"""

from apps.workspaces.models import Workspace
from invoiceflow.utils.exceptions import WorkspaceScopeError


class WorkspaceScopeMixin:
    def get_workspace(self) -> Workspace:
        profile = getattr(self.request.user, "profile", None)
        if profile is None:
            raise WorkspaceScopeError()
        return profile.workspace

    def get_queryset(self):
        return super().get_queryset().filter(workspace=self.get_workspace())

    def perform_create(self, serializer):
        serializer.save(workspace=self.get_workspace())
