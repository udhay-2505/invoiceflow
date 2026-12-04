"""Workspace business logic."""

from django.db import transaction

from apps.parties.services import seed_default_custom_fields
from apps.workspaces.models import Workspace


@transaction.atomic
def create_workspace(name: str, **fields) -> Workspace:
    """Create a workspace and seed its default custom field definitions."""
    workspace = Workspace.objects.create(name=name, **fields)
    seed_default_custom_fields(workspace)
    return workspace
