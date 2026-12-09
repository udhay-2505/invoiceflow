"""Workspace creation and its database constraints."""

import pytest
from django.db import IntegrityError

from apps.parties.models import CustomFieldDefinition
from apps.parties.services import DEFAULT_CUSTOM_FIELDS
from apps.workspaces.models import Workspace
from apps.workspaces.services import create_workspace

pytestmark = pytest.mark.django_db


def test_create_workspace_seeds_three_default_custom_fields():
    workspace = create_workspace(name="Acme")
    defs = list(workspace.custom_field_definitions.all())
    assert len(defs) == len(DEFAULT_CUSTOM_FIELDS) == 3
    assert [d.label for d in defs] == ["PAN Number", "Credit Limit", "Payment Terms"]
    assert [d.sort_order for d in defs] == [0, 1, 2]
    assert all(not d.is_required for d in defs)


def test_workspace_defaults():
    workspace = create_workspace(name="Acme")
    assert workspace.timezone == "Asia/Kolkata"
    assert workspace.reminder_window_days == 7
    assert workspace.default_currency == "INR"


def test_reminder_window_must_be_positive():
    with pytest.raises(IntegrityError):
        Workspace.objects.create(name="Bad", reminder_window_days=0)


def test_field_type_check_constraint():
    workspace = create_workspace(name="Acme")
    with pytest.raises(IntegrityError):
        CustomFieldDefinition.objects.create(workspace=workspace, label="Bad", field_type="boolean")
