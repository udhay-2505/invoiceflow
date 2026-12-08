"""Invoice list filtering, shared by GET /api/invoices/ and the CSV export.

Everything runs in the database. Payment/timing status filters use the annotations from
utils/status.py (via services.annotate_status); no status logic lives here.

Query params (all optional, combined with AND; confirmed invoices only):
    archived        'true' -> archived only; default -> non-archived only
    search          contains (case-insensitive) in invoice_number, description or party name
    party_id        exact party
    direction       incoming | outgoing
    payment_status  unpaid | partially_paid | paid
    timing_status   overdue | due_soon | not_due | no_due_date
    date_from/to    invoice_date range, inclusive (YYYY-MM-DD)
    sort            invoice_date | due_date | total_paise | invoice_number |
                    party__display_name, '-' prefix for descending (default -invoice_date)
"""

from __future__ import annotations

import re
from datetime import date
from uuid import UUID

from django.db.models import F, Q, QuerySet
from rest_framework.exceptions import ValidationError

from apps.invoices import services
from apps.invoices.models import Invoice
from apps.workspaces.models import Workspace

# ?sort= values -> model field ("total" kept as an alias of total_paise).
SORT_FIELDS = {
    "invoice_date": "invoice_date",
    "due_date": "due_date",
    "total_paise": "total_paise",
    "total": "total_paise",
    "invoice_number": "invoice_number",
    "party__display_name": "party__display_name",
}
DEFAULT_SORT = "-invoice_date"
PAYMENT_STATUSES = ("unpaid", "partially_paid", "paid")
TIMING_STATUSES = ("overdue", "due_soon", "not_due", "no_due_date")
TRUE_VALUES = {"true", "1"}
BOOL_VALUES = TRUE_VALUES | {"false", "0"}
ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def parse_date_param(params, name: str) -> date | None:
    """Strict YYYY-MM-DD query param; missing/blank -> None, anything else -> 422."""
    value = params.get(name, "").strip()
    if not value:
        return None
    if ISO_DATE_RE.match(value):
        try:
            return date.fromisoformat(value)
        except ValueError:
            pass
    raise ValidationError({name: ["Use a valid date in YYYY-MM-DD format."]})


def parse_date_range(params, field_from="date_from", field_to="date_to"):
    date_from = parse_date_param(params, field_from)
    date_to = parse_date_param(params, field_to)
    if date_from and date_to and date_from > date_to:
        raise ValidationError({field_to: [f"Must be on or after {field_from}."]})
    return date_from, date_to


def parse_uuid_param(params, name: str) -> UUID | None:
    value = params.get(name, "").strip()
    if not value:
        return None
    try:
        return UUID(value)
    except ValueError as exc:
        raise ValidationError({name: ["Must be a valid id."]}) from exc


def parse_direction(params) -> str | None:
    direction = params.get("direction", "").strip()
    if direction and direction not in Invoice.Direction.values:
        raise ValidationError({"direction": ["Must be incoming or outgoing."]})
    return direction or None


def filter_invoices(qs: QuerySet[Invoice], params, workspace: Workspace) -> QuerySet[Invoice]:
    """Apply the list filters and sort to `qs` (already scoped to `workspace`).

    Returns a queryset annotated with status fields (amount_paid_paise, payment_status,
    timing_status, display_badge, outstanding_paise, overpaid_paise).
    """
    archived = params.get("archived", "false").lower()
    if archived not in BOOL_VALUES:
        raise ValidationError({"archived": ["Must be true or false."]})
    # Pending-review invoices never appear; archived ones only when asked for.
    qs = qs.filter(
        workspace=workspace,
        review_status=Invoice.ReviewStatus.CONFIRMED,
        is_archived=archived in TRUE_VALUES,
    )
    qs = services.annotate_status(qs, workspace)

    direction = parse_direction(params)
    if direction:
        qs = qs.filter(direction=direction)

    party_id = parse_uuid_param(params, "party_id")
    if party_id:
        qs = qs.filter(party_id=party_id)

    payment_status = params.get("payment_status", "").strip()
    if payment_status:
        if payment_status not in PAYMENT_STATUSES:
            raise ValidationError(
                {"payment_status": [f"Must be one of {', '.join(PAYMENT_STATUSES)}."]}
            )
        qs = qs.filter(payment_status=payment_status)

    timing_status = params.get("timing_status", "").strip()
    if timing_status:
        if timing_status not in TIMING_STATUSES:
            raise ValidationError(
                {"timing_status": [f"Must be one of {', '.join(TIMING_STATUSES)}."]}
            )
        qs = qs.filter(timing_status=timing_status)

    # invoice_date range, inclusive. Invoices without a date never match a range.
    date_from, date_to = parse_date_range(params)
    if date_from:
        qs = qs.filter(invoice_date__gte=date_from)
    if date_to:
        qs = qs.filter(invoice_date__lte=date_to)

    search = params.get("search", "").strip()
    if search:
        qs = qs.filter(
            Q(invoice_number__icontains=search)
            | Q(description__icontains=search)
            | Q(party__display_name__icontains=search)
        )

    sort = params.get("sort", "").strip() or DEFAULT_SORT
    field = SORT_FIELDS.get(sort.removeprefix("-"))
    if field is None:
        raise ValidationError({"sort": [f"Must be one of {', '.join(SORT_FIELDS)}."]})
    order = (
        F(field).desc(nulls_last=True) if sort.startswith("-") else F(field).asc(nulls_last=True)
    )
    return qs.order_by(order, "-created_at", "id")
