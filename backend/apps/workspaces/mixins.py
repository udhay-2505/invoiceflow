"""Workspace scoping for DRF views.

Every view that reads or writes workspace-owned data MUST inherit WorkspaceScopeMixin
(placed before the DRF generic class), so no queryset ever escapes the caller's workspace:

    class PartyViewSet(WorkspaceScopeMixin, viewsets.ModelViewSet):
        queryset = Party.objects.all()

A record in another workspace answers exactly like one that doesn't exist (404), so ids
from other workspaces can't be probed (security audit #9).
"""

from apps.workspaces.membership import active_workspace
from apps.workspaces.models import Workspace
from invoiceflow.utils.exceptions import WorkspaceScopeError


class WorkspaceScopeMixin:
    def get_workspace(self) -> Workspace:
        """The caller's ACTIVE workspace (session; see apps.workspaces.membership), always
        one they are currently a member of."""
        workspace = active_workspace(self.request)
        if workspace is None:
            raise WorkspaceScopeError()
        return workspace

    def get_queryset(self):
        return super().get_queryset().filter(workspace=self.get_workspace())

    def perform_create(self, serializer):
        serializer.save(workspace=self.get_workspace())


class WorkspaceContextMixin:
    """Puts the caller's workspace into serializer context as `workspace`.

    Use together with WorkspaceScopeMixin (which provides get_workspace)."""

    def get_serializer_context(self):
        return {**super().get_serializer_context(), "workspace": self.get_workspace()}


def get_in_workspace_or_403(queryset, pk, workspace: Workspace):
    """Fetch `pk` from `queryset` within the caller's workspace, else the model's
    DoesNotExist (404), whether or not it exists in another workspace. (The name is kept
    for its callers; it used to answer 403 for another workspace's record.)"""
    obj = queryset.filter(pk=pk, workspace=workspace).first()
    if obj is not None:
        return obj
    raise queryset.model.DoesNotExist()
