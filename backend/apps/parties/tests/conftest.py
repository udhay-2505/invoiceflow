import pytest

from apps.parties.models import CustomFieldDefinition


@pytest.fixture
def workspace(user):
    return user.profile.workspace


@pytest.fixture
def defs(workspace) -> dict[str, CustomFieldDefinition]:
    """The three seeded definitions, keyed by label."""
    return {d.label: d for d in CustomFieldDefinition.objects.filter(workspace=workspace)}
