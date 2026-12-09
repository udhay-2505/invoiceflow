"""Document number auto-generation (Phase 9 invoices, Phase 10 estimates).

Incoming invoices: workspace.invoice_prefix + next_invoice_number ("INV-0001").
Outgoing bills:    workspace.bill_prefix + next_bill_number      ("BILL-0001").
Estimates:         workspace.est_prefix + next_estimate_number   ("EST-0001").

The workspace row is locked (SELECT ... FOR UPDATE) while the counter is read and advanced,
so concurrent creates never get the same number. Called inside the caller's transaction,
the lock is held until that transaction commits. Numbers already used in the workspace
(e.g. typed by hand) are skipped.
"""

from __future__ import annotations

from django.db import transaction

from apps.invoices.models import Invoice
from apps.workspaces.models import Workspace

MAX_SKIPS = 1000  # give up rather than loop forever on a pathological numbering history


def _fields(direction: str) -> tuple[str, str]:
    """(prefix field, counter field) for a direction."""
    if direction == Invoice.Direction.INCOMING:
        return "invoice_prefix", "next_invoice_number"
    return "bill_prefix", "next_bill_number"


def format_number(prefix: str, number: int) -> str:
    return f"{prefix}{number:04d}"


def _invoice_number_used(workspace: Workspace, number: str) -> bool:
    return Invoice.objects.filter(workspace=workspace, invoice_number=number).exists()


def _first_unused(workspace: Workspace, prefix: str, start: int, used=_invoice_number_used) -> int:
    number = start
    for _ in range(MAX_SKIPS):
        if not used(workspace, format_number(prefix, number)):
            return number
        number += 1
    return number


def _preview(workspace: Workspace, prefix_field: str, counter_field: str, used) -> str:
    ws = Workspace.objects.get(pk=workspace.pk)
    prefix = getattr(ws, prefix_field)
    return format_number(prefix, _first_unused(ws, prefix, getattr(ws, counter_field), used))


def _reserve(workspace: Workspace, prefix_field: str, counter_field: str, used) -> str:
    with transaction.atomic():
        ws = Workspace.objects.select_for_update().get(pk=workspace.pk)
        prefix = getattr(ws, prefix_field)
        number = _first_unused(ws, prefix, getattr(ws, counter_field), used)
        setattr(ws, counter_field, number + 1)
        ws.save(update_fields=[counter_field, "updated_at"])
    return format_number(prefix, number)


def preview_invoice_number(workspace: Workspace, direction: str) -> str:
    """The number the next auto-generated invoice would get (nothing is reserved)."""
    return _preview(workspace, *_fields(direction), _invoice_number_used)


def generate_invoice_number(workspace: Workspace, direction: str) -> str:
    """Reserve and return the next number for this direction."""
    return _reserve(workspace, *_fields(direction), _invoice_number_used)


def _estimate_number_used(workspace: Workspace, number: str) -> bool:
    from apps.estimates.models import Estimate  # estimates depend on invoices, not vice versa

    return Estimate.objects.filter(workspace=workspace, estimate_number=number).exists()


def preview_estimate_number(workspace: Workspace) -> str:
    return _preview(workspace, "est_prefix", "next_estimate_number", _estimate_number_used)


def generate_estimate_number(workspace: Workspace) -> str:
    return _reserve(workspace, "est_prefix", "next_estimate_number", _estimate_number_used)
