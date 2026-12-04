"""Shared pytest fixtures."""

import pytest
from rest_framework.test import APIClient

from apps.auth_ext.services import register_user

DEFAULT_PASSWORD = "Str0ng-Passw0rd!"


@pytest.fixture(autouse=True)
def _fast_password_hashing(settings):
    # PBKDF2 is deliberately slow; tests don't need that.
    settings.PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]


@pytest.fixture
def api_client() -> APIClient:
    return APIClient()


@pytest.fixture
def make_user(db):
    """Register a user (and their workspace) through the real service."""

    def _make(email: str = "owner@example.com", workspace_name: str = "Acme Traders", **kwargs):
        return register_user(
            name=kwargs.get("name", "Asha Rao"),
            email=email,
            password=kwargs.get("password", DEFAULT_PASSWORD),
            workspace_name=workspace_name,
        )

    return _make


@pytest.fixture
def user(make_user):
    return make_user()


@pytest.fixture
def auth_client(user) -> APIClient:
    client = APIClient()
    client.force_login(user)
    return client
