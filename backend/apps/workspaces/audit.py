"""Audit logging: who did what to which record, kept forever.

    log_action(request, invoice, "confirmed")
    log_action(request, payment, "payment_updated", changes=diff(before, after))

Guarantees:
- Never raises. An audit failure is logged to the server log and the request carries on.
  The insert runs in its own savepoint, so a failure can't poison an outer transaction.
- `changes` never contains secrets: any key mentioning password, token, session, secret or
  api_key (at any depth) is dropped before saving.
- Values are made JSON-safe (dates, UUIDs, Decimals -> strings).
"""

from __future__ import annotations

import logging
import re
from datetime import date, datetime
from decimal import Decimal
from uuid import UUID

from django.db import transaction

from apps.workspaces.membership import active_workspace
from apps.workspaces.models import AuditLog

logger = logging.getLogger(__name__)

FORBIDDEN_KEY_PARTS = ("password", "token", "session", "secret", "api_key", "apikey")
_CAMEL = re.compile(r"(?<!^)(?=[A-Z])")


def entity_type_of(entity) -> str:
    """Model class name in snake_case: CustomFieldDefinition -> custom_field_definition."""
    return _CAMEL.sub("_", type(entity).__name__).lower()


def _is_forbidden(key) -> bool:
    lowered = str(key).lower()
    return any(part in lowered for part in FORBIDDEN_KEY_PARTS)


def _clean(value):
    """Drop forbidden keys recursively and make values JSON-serialisable."""
    if isinstance(value, dict):
        return {str(k): _clean(v) for k, v in value.items() if not _is_forbidden(k)}
    if isinstance(value, list | tuple):
        return [_clean(v) for v in value]
    if isinstance(value, datetime | date):
        return value.isoformat()
    if isinstance(value, UUID | Decimal):
        return str(value)
    if value is None or isinstance(value, bool | int | float | str):
        return value
    return str(value)


def sanitize_changes(changes: dict | None) -> dict | None:
    return _clean(changes) if changes else None


def diff(before: dict, after: dict) -> dict:
    """Only the fields that changed: {field: {"before": old, "after": new}}."""
    return {
        key: {"before": before.get(key), "after": after.get(key)}
        for key in sorted(set(before) | set(after))
        if before.get(key) != after.get(key)
    }


def log_action(
    request,
    entity,
    action: str,
    changes: dict | None = None,
    *,
    entity_type: str | None = None,
    entity_id=None,
    workspace=None,
) -> AuditLog | None:
    """Record an auditable action. Never raises; returns the entry or None on failure.

    `entity_type` / `entity_id` override what's read from `entity`, e.g. after a delete
    (Django clears a deleted instance's pk). `workspace` is needed for anonymous requests
    (e.g. the public estimate portal), which are logged with no actor.
    """
    try:
        user = getattr(request, "user", None)
        authenticated = bool(user is not None and user.is_authenticated)
        with transaction.atomic():  # savepoint: a failure can't break an outer transaction
            return AuditLog.objects.create(
                workspace=workspace or active_workspace(request) or user.profile.workspace,
                actor=user if authenticated else None,
                entity_type=entity_type or entity_type_of(entity),
                entity_id=entity_id or entity.id,
                action=action,
                changes=sanitize_changes(changes),
            )
    except Exception:  # noqa: BLE001 — audit failure must never break the main request
        logger.exception("Audit log write failed (%s %s)", entity_type or "?", action)
        return None
