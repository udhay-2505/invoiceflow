"""Workspace scoping for DRF views.

Every view that reads or writes workspace-owned data MUST inherit WorkspaceScopeMixin
(placed before the DRF generic class), so no queryset ever escapes the caller's workspace:

    class PartyViewSet(WorkspaceScopeMixin, viewsets.ModelViewSet):
        queryset = Party.objects.all()
"""

from django.core.exceptions import ValidationError as DjangoValidationError
from django.http import Http404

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

    def get_object(self):
        """Scoped detail lookup (generic views): a record that exists in another workspace
        is 403; one that doesn't exist at all (or a malformed id) is 404."""
        try:
            return super().get_object()
        except Http404:
            pk = self.kwargs.get(self.lookup_url_kwarg or self.lookup_field)
            model = self.get_queryset().model
            try:
                elsewhere = model.objects.filter(pk=pk).exists()
            except (ValueError, DjangoValidationError):  # not a valid id
                elsewhere = False
            if elsewhere:
                raise WorkspaceScopeError() from None
            raise

    def perform_create(self, serializer):
        serializer.save(workspace=self.get_workspace())


class WorkspaceContextMixin:
    """Puts the caller's workspace into serializer context as `workspace`.

    Use together with WorkspaceScopeMixin (which provides get_workspace)."""

    def get_serializer_context(self):
        return {**super().get_serializer_context(), "workspace": self.get_workspace()}


def get_in_workspace_or_403(queryset, pk, workspace: Workspace):
    """Fetch `pk` from `queryset` within the caller's workspace.

    Raises WorkspaceScopeError (403) when the object exists in another workspace, and the
    model's DoesNotExist (404) when it doesn't exist at all. For endpoints whose spec asks
    for 403 on a workspace mismatch rather than 404.
    """
    obj = queryset.filter(pk=pk, workspace=workspace).first()
    if obj is not None:
        return obj
    if queryset.model.objects.filter(pk=pk).exists():
        raise WorkspaceScopeError()
    raise queryset.model.DoesNotExist()
