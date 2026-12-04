import pytest
from rest_framework.test import APIClient

from apps.parties.models import CustomFieldDefinition


@pytest.fixture
def workspace(user):
    return user.profile.workspace


@pytest.fixture
def defs(workspace) -> dict[str, CustomFieldDefinition]:
    """The three seeded definitions, keyed by label."""
    return {d.label: d for d in CustomFieldDefinition.objects.filter(workspace=workspace)}


@pytest.fixture
def other_user(make_user):
    return make_user(email="bob@example.com", workspace_name="Bob's Workspace")


@pytest.fixture
def other_client(other_user) -> APIClient:
    client = APIClient()
    client.force_login(other_user)
    return client
