"""Excel (.xlsx) invoice export, built with openpyxl.

GET /api/invoices/export/?format=xlsx&from=&to=&status=all|paid|unpaid|overdue&party_id=

Amounts are stored as integer paise and written as rupee numbers (paise / 100, two
decimals, Indian-style thousands formatting left to Excel). Dates are real Excel dates.

HSN/SAC lists the invoice's distinct line codes in line order. CGST/SGST/IGST are summed
from the split derived per line (apps/invoices/line_items.py); for an uploaded invoice
(no lines) the split is unknown, so those cells stay empty and Total Tax holds the tax.

Spreadsheet safety: openpyxl stores any string starting with "=" as a formula, so every
user-entered string is forced back to a plain text cell; characters XML can't hold are
dropped instead of failing the whole export.
"""

from __future__ import annotations

import re
from datetime import date
from decimal import Decimal
from io import BytesIO

from django.db.models import QuerySet
from openpyxl import Workbook
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from openpyxl.styles import Font
from openpyxl.utils import get_column_letter
from rest_framework.exceptions import ValidationError

from apps.invoices import line_items as line_math
from apps.invoices import services, shipping
from apps.invoices.filters import parse_date_range, parse_direction, parse_uuid_param
from apps.invoices.models import Invoice
from apps.parties.models import Party
from apps.workspaces.models import Workspace

XLSX_CONTENT_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
FORMATS = ("xlsx", "tally")  # tally: apps/export/tally.py
STATUSES = ("all", "paid", "unpaid", "overdue")

COLUMNS = [
    "Invoice No",
    "Invoice Date",
    "Due Date",
    "Client Name",
    "Client GSTIN",
    "Status",
    "HSN/SAC",
    "Subtotal (₹)",
    "CGST (₹)",
    "SGST (₹)",
    "IGST (₹)",
    "Total Tax (₹)",
    "Total Amount (₹)",
    "Amount Paid (₹)",
    "Balance Due (₹)",
]
DATE_COLUMNS = {1, 2}  # zero-based
MONEY_COLUMNS = {7, 8, 9, 10, 11, 12, 13, 14}
DATE_FORMAT = "DD-MM-YYYY"
MONEY_FORMAT = "#,##0.00"
MIN_WIDTH, MAX_WIDTH = 10, 60

BADGE_LABELS = {
    "paid": "Paid",
    "overdue": "Overdue",
    "partially_paid": "Partially paid",
    "unpaid": "Unpaid",
}


def parse_export_params(params, workspace: Workspace) -> dict:
    """Validate the query string; anything unknown is a 422 with a field message.

    party_id must name a party of `workspace` (archived ones included: they keep
    their invoices); one from another workspace is treated as unknown."""
    fmt = (params.get("format") or "xlsx").strip().lower()
    if fmt not in FORMATS:
        raise ValidationError({"format": ["Must be xlsx or tally."]})
    status = (params.get("status") or "all").strip().lower()
    if status not in STATUSES:
        raise ValidationError({"status": [f"Must be one of {', '.join(STATUSES)}."]})
    date_from, date_to = parse_date_range(params, "from", "to")
    party = None
    party_id = parse_uuid_param(params, "party_id")
    if party_id:
        party = Party.objects.filter(workspace=workspace, pk=party_id).first()
        if party is None:
            raise ValidationError({"party_id": ["Unknown client."]})
    return {
        "format": fmt,
        "party": party,
        "status": status,
        "date_from": date_from,
        "date_to": date_to,
        "direction": parse_direction(params),
    }


def export_queryset(
    workspace: Workspace, *, status: str, date_from, date_to, direction=None, party=None
) -> QuerySet[Invoice]:
    """Confirmed, non-archived invoices of `workspace` (same set as the invoice list)."""
    qs = Invoice.objects.filter(
        workspace=workspace,
        review_status=Invoice.ReviewStatus.CONFIRMED,
        is_archived=False,
    )
    qs = services.annotate_status(qs, workspace)
    if direction:
        qs = qs.filter(direction=direction)
    if party is not None:
        qs = qs.filter(party=party)
    # "unpaid" means not fully paid (partially paid included); overdue is a subset of it.
    if status == "paid":
        qs = qs.filter(payment_status="paid")
    elif status == "unpaid":
        qs = qs.exclude(payment_status="paid")
    elif status == "overdue":
        qs = qs.filter(timing_status="overdue")
    # Invoices without a date never match a range.
    if date_from:
        qs = qs.filter(invoice_date__gte=date_from)
    if date_to:
        qs = qs.filter(invoice_date__lte=date_to)
    return (
        qs.select_related("party", "shipping_details", "workspace")
        .prefetch_related("line_items")
        .order_by("invoice_date", "invoice_number", "created_at")
    )


def export_filename(today: date, party: Party | None = None) -> str:
    """invoices_YYYYMMDD.xlsx, or invoices_ClientName_YYYYMMDD.xlsx for one client.
    The name is reduced to ASCII letters, digits, dots and hyphens (spaces -> "_")."""
    stamp = f"{today:%Y%m%d}"
    if party is None:
        return f"invoices_{stamp}.xlsx"
    name = re.sub(r"[^A-Za-z0-9.-]+", "_", party.display_name).strip("._-")[:60] or "client"
    return f"invoices_{name}_{stamp}.xlsx"


def rupees(paise: int | None) -> Decimal | None:
    return None if paise is None else (Decimal(paise) / 100).quantize(Decimal("0.01"))


def clean_text(value) -> str:
    return ILLEGAL_CHARACTERS_RE.sub("", "" if value is None else str(value))


def invoice_row(inv: Invoice) -> list:
    party = inv.party
    lines = list(inv.line_items.all())  # prefetched
    codes = list(dict.fromkeys(line.hsn_sac_code for line in lines if line.hsn_sac_code))
    gst = line_math.invoice_gst_totals(lines) if lines else None
    return [
        clean_text(shipping.display_number(inv)),  # with the shipping prefix, as printed
        inv.invoice_date,
        inv.due_date,
        clean_text(party.display_name if party else ""),
        clean_text(party.gstin if party else ""),
        BADGE_LABELS.get(inv.display_badge, inv.display_badge or ""),
        clean_text(", ".join(codes)),
        rupees(inv.subtotal_paise),
        rupees(gst.cgst_paise) if gst else None,
        rupees(gst.sgst_paise) if gst else None,
        rupees(gst.igst_paise) if gst else None,
        rupees(inv.tax_amount_paise),
        rupees(inv.total_paise),
        rupees(inv.amount_paid_paise),
        rupees(inv.outstanding_paise),
    ]


def display_width(value) -> int:
    if value is None:
        return 0
    if isinstance(value, date):
        return len(DATE_FORMAT)
    if isinstance(value, Decimal):
        return len(f"{value:,.2f}")
    return max((len(line) for line in str(value).splitlines()), default=0)


def build_workbook(qs: QuerySet[Invoice]) -> tuple[bytes, int]:
    """The .xlsx bytes and the number of invoice rows written."""
    wb = Workbook()
    ws = wb.active
    ws.title = "Invoices"
    ws.append(COLUMNS)
    for cell in ws[1]:
        cell.font = Font(bold=True)
    ws.freeze_panes = "A2"

    widths = [len(header) for header in COLUMNS]
    count = 0
    for inv in qs.iterator(chunk_size=500):
        row = invoice_row(inv)
        ws.append(row)
        count += 1
        for index, cell in enumerate(ws[ws.max_row]):
            if index in DATE_COLUMNS:
                cell.number_format = DATE_FORMAT
            elif index in MONEY_COLUMNS:
                cell.number_format = MONEY_FORMAT
            elif cell.data_type == "f":
                # User text such as "=HYPERLINK(...)" stays text, never a formula.
                cell.data_type = "s"
            widths[index] = max(widths[index], display_width(row[index]))

    for index, width in enumerate(widths, start=1):
        ws.column_dimensions[get_column_letter(index)].width = min(
            MAX_WIDTH, max(MIN_WIDTH, width + 2)
        )

    buffer = BytesIO()
    wb.save(buffer)
    return buffer.getvalue(), count
