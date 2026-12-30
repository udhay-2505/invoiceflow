"""WorkspaceScopeMixin: user A can never see or write user B's workspace data."""

import pytest
from rest_framework import generics, serializers
from rest_framework.test import APIRequestFactory, force_authenticate

from apps.auth_ext.models import User
from apps.parties.models import CustomFieldDefinition
from apps.workspaces.mixins import WorkspaceScopeMixin

pytestmark = pytest.mark.django_db


class _DefinitionSerializer(serializers.ModelSerializer):
    class Meta:
        model = CustomFieldDefinition
        fields = ["id", "label", "field_type"]


class _ListCreateView(WorkspaceScopeMixin, generics.ListCreateAPIView):
    queryset = CustomFieldDefinition.objects.all()
    serializer_class = _DefinitionSerializer


class _DetailView(WorkspaceScopeMixin, generics.RetrieveAPIView):
    queryset = CustomFieldDefinition.objects.all()
    serializer_class = _DefinitionSerializer


factory = APIRequestFactory()


def _call(view, user, method="get", data=None, **kwargs):
    request = getattr(factory, method)("/", data, format="json")
    force_authenticate(request, user=user)
    return view.as_view()(request, **kwargs)


@pytest.fixture
def user_a(make_user):
    return make_user(email="a@example.com", workspace_name="Workspace A")


@pytest.fixture
def user_b(make_user):
    return make_user(email="b@example.com", workspace_name="Workspace B")


def test_list_only_returns_own_workspace_rows(user_a, user_b):
    CustomFieldDefinition.objects.create(
        workspace=user_b.profile.workspace, label="B secret", field_type="text"
    )
    response = _call(_ListCreateView, user_a)
    assert response.status_code == 200
    labels = [row["label"] for row in response.data]
    assert labels == ["PAN Number", "Credit Limit", "Payment Terms"]
    assert "B secret" not in labels

    ids = {row["id"] for row in response.data}
    own = CustomFieldDefinition.objects.filter(workspace=user_a.profile.workspace)
    assert ids == {str(pk) for pk in own.values_list("id", flat=True)}


def test_cannot_retrieve_other_workspace_row_by_id(user_a, user_b):
    b_row = CustomFieldDefinition.objects.filter(workspace=user_b.profile.workspace).first()
    response = _call(_DetailView, user_a, pk=b_row.pk)
    assert response.status_code == 404  # exists, but in another workspace: same as missing

    own = _call(_DetailView, user_b, pk=b_row.pk)
    assert own.status_code == 200


def test_create_is_stamped_with_callers_workspace(user_a, user_b):
    response = _call(
        _ListCreateView, user_a, method="post", data={"label": "Region", "field_type": "text"}
    )
    assert response.status_code == 201
    created = CustomFieldDefinition.objects.get(pk=response.data["id"])
    assert created.workspace == user_a.profile.workspace
    assert not CustomFieldDefinition.objects.filter(
        workspace=user_b.profile.workspace, label="Region"
    ).exists()


def test_user_without_workspace_is_forbidden(db):
    orphan = User.objects.create_user(email="orphan@example.com", password="x", name="Orphan")
    response = _call(_ListCreateView, orphan)
    assert response.status_code == 403


def test_me_endpoint_returns_only_own_workspace(api_client, user_a, user_b):
    api_client.force_login(user_a)
    body = api_client.get("/api/auth/me/").json()["data"]
    assert body["workspace"]["id"] == str(user_a.profile.workspace.id)
    assert body["workspace"]["name"] == "Workspace A"


def test_me_update_only_touches_own_workspace(api_client, user_a, user_b):
    api_client.force_login(user_a)
    api_client.put("/api/auth/me/", {"reminder_window_days": 30}, format="json")
    user_b.profile.workspace.refresh_from_db()
    assert user_b.profile.workspace.reminder_window_days == 7
