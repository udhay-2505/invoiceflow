"""Excel import of invoices: template, preview, confirm.

One row per line item; rows sharing an Invoice No are one invoice (its header columns
- dates, party, direction, status, amount paid - may be filled on its first row only, but
must not disagree between rows). Preview and confirm both take the uploaded file; confirm
parses and validates it again and applies the user's choices for duplicates:

    new        no confirmed invoice has this number          -> created
    duplicate  one does (same direction; for bills, also the
               same supplier, since supplier numbers repeat) -> skipped, or updated if chosen
    error      a row of the invoice is invalid               -> never imported

Update replaces the invoice's line items and its dates and party. Payments are never
deleted: Amount Paid (or Status) can only add the difference to what's already recorded.

Status is not stored: Amount Paid is recorded as a payment ("Paid" with no amount means paid
in full) and the status is derived from the payments, as everywhere else.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal, InvalidOperation

from django.db import transaction
from rest_framework import serializers

from apps.invoices import line_items as line_math
from apps.invoices import services
from apps.invoices import shipping as shipping_service
from apps.invoices.models import GstTaxType, Invoice, ShippingDetails
from apps.invoices.serializers import LineItemInputSerializer
from apps.parties.models import Party
from apps.payments import services as payment_service
from apps.payments.models import Payment
from apps.workspaces.audit import diff, log_action
from apps.workspaces.models import Workspace
from invoiceflow.utils.fields import AmountField, paise_to_str
from utils.dates import today_in_tz
from utils.status import derive_status
from utils.xlsx_import import Column, Row, build_template, parse_date, read_rows

COLUMNS = [
    Column("invoice_number", "Invoice No*", ("invoice number", "invoice no.", "invoice #",
           "bill no", "number"), required=True, text=True, width=14,
           note="Required. Rows with the same number are lines of one invoice."),
    Column("invoice_date", "Invoice Date* (DD-MM-YYYY)", ("date",), required=True, text=True,
           width=16, note="Required. DD-MM-YYYY (or YYYY-MM-DD)."),
    Column("due_date", "Due Date (DD-MM-YYYY)", text=True, width=16,
           note="Optional. Not before the invoice date."),
    Column("party_name", "Party Name*", ("party", "client", "client name", "customer",
           "supplier"), required=True, width=26,
           note="Required. Must match a party in InvoiceBook exactly (case doesn't matter)."),
    Column("direction", "Direction", choices=("incoming", "outgoing"), width=12,
           note="incoming (you're owed: sales) or outgoing (you owe: bills). Blank: incoming."),
    Column("description", "Line Item Description*", ("description", "item", "line item"),
           required=True, width=32, note="Required."),
    Column("hsn_sac", "HSN/SAC", ("hsn", "sac", "hsn sac code"), text=True, width=11,
           note="Optional. Letters and digits."),
    Column("quantity", "Qty*", ("quantity",), required=True, width=8,
           note="Required. More than 0; up to 3 decimals."),
    Column("unit_price", "Unit Price (₹)*", ("rate", "price", "unit price"), required=True,
           width=15, note="Required. In rupees, e.g. 1250.50."),
    Column("tax_percent", "Tax %", ("gst %", "gst rate", "tax rate", "gst"), width=8,
           note="Optional. e.g. 18. Blank: no tax."),
    Column("tax_type", "Tax Type (IGST/CGST+SGST)", ("tax type",), choices=("IGST", "CGST+SGST"),
           width=16, note="Optional. Blank: worked out from your and the party's GSTINs."),
    Column("status", "Status (paid/unpaid/partial)", ("status", "payment status"),
           choices=("paid", "unpaid", "partial"), width=14,
           note="Optional. paid with no Amount Paid means paid in full."),
    Column("amount_paid", "Amount Paid (₹)", ("amount paid", "paid", "amount received"),
           width=15, note="Optional. In rupees; recorded as a payment on the invoice date."),
]  # fmt: skip

SAMPLE = {
    "invoice_number": "INV-0001",
    "invoice_date": "24-07-2026",
    "due_date": "23-08-2026",
    "party_name": "Sharma Textiles Pvt Ltd",
    "direction": "incoming",
    "description": "Consulting services - July",
    "hsn_sac": "998311",
    "quantity": 1,
    "unit_price": 25000,
    "tax_percent": 18,
    "tax_type": "IGST",
    "status": "partial",
    "amount_paid": 10000,
}

INSTRUCTIONS = [
    "One row per line item, starting at row 2. Replace the sample row with your own data.",
    "Rows with the same Invoice No make one invoice with several lines; the invoice's dates, "
    "party, direction, status and amount paid can be given on its first row only.",
    "The party must already exist in InvoiceBook (import parties first if needed).",
    "Invoice numbers already in InvoiceBook are shown as duplicates: you choose to skip or "
    "update each one (its line items are replaced) before anything is imported.",
    "Columns marked * are required. At most 1000 rows per file.",
]

HEADER_KEYS = ("invoice_date", "due_date", "party_name", "direction", "status", "amount_paid")
LABELS = {
    "invoice_number": "Invoice No",
    "invoice_date": "Invoice Date",
    "due_date": "Due Date",
    "party_name": "Party Name",
    "direction": "Direction",
    "status": "Status",
    "amount_paid": "Amount Paid",
}
DIRECTIONS = {
    "incoming": Invoice.Direction.INCOMING,
    "receivable": Invoice.Direction.INCOMING,
    "sale": Invoice.Direction.INCOMING,
    "sales": Invoice.Direction.INCOMING,
    "outgoing": Invoice.Direction.OUTGOING,
    "payable": Invoice.Direction.OUTGOING,
    "bill": Invoice.Direction.OUTGOING,
    "purchase": Invoice.Direction.OUTGOING,
}
TAX_TYPES = {
    "igst": GstTaxType.IGST,
    "cgst+sgst": GstTaxType.CGST_SGST,
    "cgst + sgst": GstTaxType.CGST_SGST,
    "cgst/sgst": GstTaxType.CGST_SGST,
    "cgst_sgst": GstTaxType.CGST_SGST,
    "cgst sgst": GstTaxType.CGST_SGST,
}
STATUSES = {"paid": "paid", "unpaid": "unpaid", "partial": "partial", "partially paid": "partial"}
LINE_FIELDS = {  # serializer field -> template column
    "description": "description",
    "quantity": "quantity",
    "unit_price": "unit_price",
    "tax_rate_bps": "tax_percent",
    "hsn_sac_code": "hsn_sac",
    "tax_type": "tax_type",
    "non_field_errors": "description",
}


def template() -> bytes:
    return build_template(COLUMNS, SAMPLE, "Invoices", INSTRUCTIONS)


def _money(text: str) -> str:
    for token in ("₹", "Rs.", "Rs", "INR"):
        text = text.replace(token, "")
    return text.replace(" ", "")


def parse_paise(text: str) -> int:
    try:
        paise = AmountField().to_internal_value(_money(text))
    except serializers.ValidationError as exc:
        raise ValueError(str(exc.detail[0])) from exc
    if paise is None or paise < 0:
        raise ValueError("Enter an amount of 0 or more, e.g. 1250.50.")
    return paise


def parse_tax_bps(text: str) -> int:
    try:
        percent = Decimal(text.replace("%", "").strip())
    except InvalidOperation as exc:
        raise ValueError("Enter a percentage, e.g. 18.") from exc
    bps = percent * 100
    if bps != bps.to_integral_value():
        raise ValueError("Use at most 2 decimals, e.g. 2.5.")
    if not 0 <= bps <= 10000:
        raise ValueError("Enter a rate between 0 and 100.")
    return int(bps)


@dataclass
class Problem:
    row: int
    column: str
    message: str


@dataclass
class LineResult:
    row: int
    values: dict
    line: dict | None = None  # validated, ready for replace_line_items
    line_total_paise: int | None = None


@dataclass
class InvoiceGroup:
    key: str
    number: str
    rows: list[int] = field(default_factory=list)
    header: dict = field(default_factory=dict)  # cleaned header values
    lines: list[LineResult] = field(default_factory=list)
    problems: list[Problem] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    party: Party | None = None
    total_paise: int | None = None
    paid_paise: int | None = None  # payments to have in total; None: leave as they are
    match: Invoice | None = None
    match_paid_paise: int = 0
    update_blocked: str | None = None  # why "update" isn't possible for this duplicate

    @property
    def status(self) -> str:
        if self.problems:
            return "error"
        return "duplicate" if self.match is not None else "new"

    def problem(self, row: int, column: str, message: str) -> None:
        self.problems.append(Problem(row, column, message))


def _group(rows: list[Row]) -> list[InvoiceGroup]:
    groups: dict[str, InvoiceGroup] = {}
    for row in rows:
        number = " ".join(row.get("invoice_number").split())
        key = number or f"(row {row.number})"
        group = groups.setdefault(key, InvoiceGroup(key=key, number=number))
        group.rows.append(row.number)
        if not number:
            group.problem(row.number, "invoice_number", "Enter the invoice number.")
        # Header columns: the first non-blank value counts; a different one later is an error.
        for name in HEADER_KEYS:
            value = row.values.get(name, "")
            if value == "":
                continue
            text = value if isinstance(value, date) else " ".join(str(value).split())
            if name not in group.header:
                group.header[name] = (text, row.number)
            elif _norm(group.header[name][0]) != _norm(text):
                first, first_row = group.header[name]
                group.problem(
                    row.number,
                    name,
                    f"{LABELS[name]} differs from row {first_row} ({_show(first)}).",
                )
        group.lines.append(LineResult(row=row.number, values=row.values))
    return list(groups.values())


def _norm(value) -> str:
    return value.isoformat() if isinstance(value, date) else str(value).casefold()


def _show(value) -> str:
    return value.strftime("%d-%m-%Y") if isinstance(value, date) else str(value)


def _header(group: InvoiceGroup, name: str):
    return group.header.get(name, ("", group.rows[0]))


def _check_header(group: InvoiceGroup, parties: dict[str, list[Party]]) -> None:
    value, row = _header(group, "invoice_date")
    if value == "":
        group.problem(row, "invoice_date", "Enter the invoice date.")
    else:
        try:
            group.header["invoice_date"] = (parse_date(value), row)
        except ValueError as exc:
            group.problem(row, "invoice_date", str(exc))

    value, row = _header(group, "due_date")
    if value != "":
        try:
            due = parse_date(value)
            group.header["due_date"] = (due, row)
            invoice_date = group.header["invoice_date"][0]
            if isinstance(invoice_date, date) and due < invoice_date:
                group.problem(row, "due_date", "Due date can't be before the invoice date.")
        except ValueError as exc:
            group.problem(row, "due_date", str(exc))

    value, row = _header(group, "direction")
    direction = DIRECTIONS.get(str(value).casefold() or "incoming")
    if direction is None:
        group.problem(row, "direction", "Use incoming or outgoing.")
    group.header["direction"] = (direction or Invoice.Direction.INCOMING, row)

    value, row = _header(group, "party_name")
    if value == "":
        group.problem(row, "party_name", "Enter the party's name.")
        return
    matches = parties.get(str(value).casefold(), [])
    active = [p for p in matches if not p.is_archived]
    if len(active) == 1:
        group.party = active[0]
    elif len(active) > 1:
        group.problem(row, "party_name", f"{len(active)} parties are called {value!r}.")
    elif matches:
        group.problem(row, "party_name", f"{value!r} is archived: restore it first.")
    else:
        group.problem(
            row, "party_name", f"No party called {value!r}. Add it first (or import parties)."
        )


def _check_lines(group: InvoiceGroup, workspace: Workspace) -> None:
    computed = []
    for result in group.lines:
        values = {k: (v if isinstance(v, str) else str(v)) for k, v in result.values.items()}
        data = {
            "description": " ".join(values.get("description", "").split()),
            "quantity": values.get("quantity", "").replace(",", ""),
            "unit_price": _money(values.get("unit_price", "")),
            "hsn_sac_code": values.get("hsn_sac", ""),
        }
        local: dict[str, str] = {}
        if not data["quantity"]:
            local["quantity"] = "Enter the quantity."
        if not data["unit_price"]:
            local["unit_price"] = "Enter the unit price."
        if values.get("tax_percent"):
            try:
                data["tax_rate_bps"] = parse_tax_bps(values["tax_percent"])
            except ValueError as exc:
                local["tax_percent"] = str(exc)
        else:
            data["tax_rate_bps"] = 0
        if values.get("tax_type"):
            tax_type = TAX_TYPES.get(values["tax_type"].casefold())
            if tax_type is None:
                local["tax_type"] = "Use IGST or CGST+SGST."
            else:
                data["tax_type"] = tax_type
        serializer = LineItemInputSerializer(data=data, context={"workspace": workspace})
        if not serializer.is_valid():
            for name, messages in serializer.errors.items():
                column = LINE_FIELDS.get(name, "description")
                message = " ".join(str(m) for m in messages)
                if column == "quantity" and "greater than" in message:
                    message = "Qty must be more than 0."
                local.setdefault(column, message)
        for column, message in local.items():
            group.problem(result.row, column, message)
        if local:
            continue
        result.line = serializer.validated_data
        amounts = line_math.compute_line(
            result.line["unit_price_paise"],
            result.line["quantity"],
            result.line["tax_rate_bps"],
            result.line["discount_bps"],
        )
        result.line_total_paise = amounts.line_total_paise
        computed.append(amounts)
    if len(computed) == len(group.lines):
        group.total_paise = line_math.sum_lines(computed).total_paise
        if group.total_paise <= 0:
            group.problem(group.rows[0], "unit_price", "The invoice total must be more than 0.")


def _expected_total(group: InvoiceGroup) -> int | None:
    """The total the invoice will have: a shipping invoice being updated is rounded."""
    if group.total_paise is None:
        return None
    if group.match is not None and _has_shipping(group.match):
        return group.total_paise + shipping_service.roundoff_for(group.total_paise)
    return group.total_paise


def _has_shipping(invoice: Invoice) -> bool:
    try:
        return invoice.shipping_details is not None
    except ShippingDetails.DoesNotExist:
        return False


def _check_payment(group: InvoiceGroup) -> None:
    total = _expected_total(group)
    status_text, status_row = _header(group, "status")
    amount_text, amount_row = _header(group, "amount_paid")
    status = STATUSES.get(str(status_text).casefold()) if status_text != "" else None
    if status_text != "" and status is None:
        group.problem(status_row, "status", "Use paid, unpaid or partial.")
        return
    amount = None
    if amount_text != "":
        try:
            amount = parse_paise(str(amount_text))
        except ValueError as exc:
            group.problem(amount_row, "amount_paid", str(exc))
            return
    if total is None:
        return  # lines have errors; nothing to compare with
    if amount is not None and amount > total:
        group.problem(
            amount_row, "amount_paid", f"More than the invoice total ({paise_to_str(total)})."
        )
        return
    if amount is None:
        if status == "paid":
            amount = total
        elif status == "partial":
            group.problem(
                status_row, "amount_paid", "Enter the Amount Paid for a partially paid invoice."
            )
            return
        elif status == "unpaid":
            amount = 0
    elif status == "paid" and amount != total:
        group.problem(
            status_row, "status", f"Paid, but Amount Paid isn't the total ({paise_to_str(total)})."
        )
        return
    elif status == "unpaid" and amount != 0:
        group.problem(status_row, "status", "Unpaid, but an Amount Paid is given.")
        return
    elif status == "partial" and not 0 < amount < total:
        group.problem(status_row, "status", "Partial needs an Amount Paid between 0 and the total.")
        return
    group.paid_paise = amount  # None: no status or amount given


def _find_matches(workspace: Workspace, groups: list[InvoiceGroup]) -> None:
    numbers = {g.number for g in groups if g.number}
    existing = (
        Invoice.objects.filter(
            workspace=workspace,
            review_status=Invoice.ReviewStatus.CONFIRMED,
            invoice_number__in=numbers,
        )
        .select_related("shipping_details")
        .order_by("created_at")
    )
    by_key: dict[tuple, list[Invoice]] = {}
    for invoice in existing:
        by_key.setdefault((invoice.invoice_number, invoice.direction), []).append(invoice)
    paid = {}
    if existing:
        for invoice_id, amount in Payment.objects.filter(invoice__in=list(existing)).values_list(
            "invoice_id", "amount_paise"
        ):
            paid[invoice_id] = paid.get(invoice_id, 0) + amount

    for group in groups:
        if not group.number:
            continue
        direction = group.header["direction"][0]
        candidates = by_key.get((group.number, direction), [])
        if direction == Invoice.Direction.OUTGOING:  # supplier numbers repeat across suppliers
            candidates = [c for c in candidates if group.party and c.party_id == group.party.id]
        if len(candidates) > 1:
            group.problem(
                group.rows[0],
                "invoice_number",
                f"{len(candidates)} invoices already have this number; resolve that in the app.",
            )
            continue
        if not candidates:
            continue
        group.match = candidates[0]
        group.match_paid_paise = paid.get(group.match.id, 0)


def _check_update(group: InvoiceGroup) -> None:
    match = group.match
    if match is None or group.problems:
        return
    total = _expected_total(group)
    if match.is_archived:
        group.update_blocked = "The existing invoice is archived."
    elif total is not None and group.match_paid_paise > total:
        group.update_blocked = (
            f"{paise_to_str(group.match_paid_paise)} is already paid on it, more than the new "
            f"total ({paise_to_str(total)})."
        )
    elif group.paid_paise is not None and group.paid_paise < group.match_paid_paise:
        group.update_blocked = (
            f"{paise_to_str(group.match_paid_paise)} is already paid on it; the import can't "
            "remove payments."
        )


def analyse(workspace: Workspace, upload) -> tuple[list[InvoiceGroup], list[int]]:
    rows, sample_rows = read_rows(upload, COLUMNS, SAMPLE)
    groups = _group(rows)
    parties: dict[str, list[Party]] = {}
    for party in Party.objects.filter(workspace=workspace):
        parties.setdefault(" ".join(party.display_name.split()).casefold(), []).append(party)
    for group in groups:
        _check_header(group, parties)
        _check_lines(group, workspace)
    _find_matches(workspace, groups)
    for group in groups:
        _check_payment(group)
        _check_update(group)
    return groups, sample_rows


def _line_payload(result: LineResult) -> dict:
    values = result.values
    line = result.line or {}
    return {
        "row": result.row,
        "description": line.get("description") or values.get("description", ""),
        "hsn_sac": line.get("hsn_sac_code", values.get("hsn_sac", "")),
        "quantity": str(line["quantity"]) if line else str(values.get("quantity", "")),
        "unit_price": paise_to_str(line["unit_price_paise"])
        if line
        else str(values.get("unit_price", "")),
        "tax_percent": str(Decimal(line["tax_rate_bps"]) / 100).rstrip("0").rstrip(".")
        if line
        else str(values.get("tax_percent", "")),
        "tax_type": line.get("tax_type") or ("" if line else str(values.get("tax_type", ""))),
        "line_total": paise_to_str(result.line_total_paise),
    }


def preview_payload(workspace: Workspace, groups: list[InvoiceGroup], sample_rows) -> dict:
    today = today_in_tz(workspace.timezone)
    invoices = []
    for group in groups:
        header = {k: v[0] for k, v in group.header.items()}
        total = _expected_total(group)
        paid = group.paid_paise if group.paid_paise is not None else group.match_paid_paise
        payment_status = None
        if total and not group.problems:
            due = header.get("due_date") or None
            payment_status = derive_status(
                total,
                max(paid, group.match_paid_paise),
                due if isinstance(due, date) else None,
                today,
                workspace.reminder_window_days,
            ).payment_status
        entry = {
            "key": group.key,
            "invoice_number": group.number,
            "status": group.status,
            "rows": group.rows,
            "party": {"id": str(group.party.id), "name": group.party.display_name}
            if group.party
            else None,
            "party_name": str(header.get("party_name", "")),
            "invoice_date": _iso(header.get("invoice_date")),
            "due_date": _iso(header.get("due_date")),
            "direction": header.get("direction"),
            "lines": [_line_payload(line) for line in group.lines],
            "total": paise_to_str(total),
            "amount_paid": paise_to_str(group.paid_paise),
            "payment_status": payment_status,
            "errors": [
                {"row": p.row, "column": p.column, "message": p.message} for p in group.problems
            ],
            "warnings": group.warnings,
            "match": None,
        }
        if group.match is not None:
            entry["match"] = {
                "id": str(group.match.id),
                "invoice_number": group.match.invoice_number,
                "total": paise_to_str(group.match.total_paise),
                "amount_paid": paise_to_str(group.match_paid_paise),
                "can_update": group.update_blocked is None,
                "reason": group.update_blocked,
            }
        invoices.append(entry)
    counts = {s: sum(g.status == s for g in groups) for s in ("new", "duplicate", "error")}
    return {
        "invoices": invoices,
        "counts": counts,
        "row_count": sum(len(g.rows) for g in groups),
        "sample_rows": sample_rows,
    }


def _iso(value) -> str | None:
    return value.isoformat() if isinstance(value, date) else None


def _record_payment(request, workspace, invoice: Invoice, amount: int) -> None:
    if amount <= 0:
        return
    today = today_in_tz(workspace.timezone)
    payment_date = min(invoice.invoice_date, today) if invoice.invoice_date else today
    result = payment_service.create_payment(
        invoice_id=invoice.id,
        workspace=workspace,
        user=request.user,
        data={
            "amount": amount,
            "payment_date": payment_date,
            "method": Payment.Method.OTHER,
            "notes": "Recorded by Excel import.",
        },
    )
    payment = result.payment
    log_action(
        request,
        payment,
        "payment_added",
        {
            "invoice_id": invoice.id,
            "amount": paise_to_str(payment.amount_paise),
            "payment_date": payment.payment_date,
            "method": payment.method,
            "source": "excel_import",
        },
    )


def _lines(group: InvoiceGroup) -> list[dict]:
    return [result.line for result in group.lines]


def _create(request, workspace: Workspace, group: InvoiceGroup) -> Invoice:
    header = {k: v[0] for k, v in group.header.items()}
    lines = _lines(group)
    totals = line_math.sum_lines(
        [
            line_math.compute_line(
                line["unit_price_paise"],
                line["quantity"],
                line["tax_rate_bps"],
                line["discount_bps"],
            )
            for line in lines
        ]
    )
    invoice = Invoice.objects.create(
        workspace=workspace,
        party=group.party,
        direction=header["direction"],
        invoice_number=group.number,
        invoice_date=header["invoice_date"],
        due_date=header.get("due_date") or None,
        currency=workspace.default_currency,
        subtotal_paise=totals.subtotal_paise,
        discount_paise=totals.discount_paise,
        tax_amount_paise=totals.tax_amount_paise,
        total_paise=totals.total_paise,
        review_status=Invoice.ReviewStatus.CONFIRMED,
        created_by=request.user,
    )
    line_math.replace_line_items(invoice, lines)
    services.refresh_duplicate_flag(invoice)
    log_action(
        request,
        invoice,
        "created",
        {
            "source": "excel_import",
            "invoice_number": invoice.invoice_number,
            "direction": invoice.direction,
            "total": paise_to_str(invoice.total_paise),
            "line_count": len(group.lines),
        },
    )
    _record_payment(request, workspace, invoice, group.paid_paise or 0)
    return invoice


UPDATE_AUDIT = ("invoice_date", "due_date", "party_id", "total_paise", "tax_amount_paise")


def _update(request, workspace: Workspace, group: InvoiceGroup) -> Invoice:
    header = {k: v[0] for k, v in group.header.items()}
    invoice = Invoice.objects.select_for_update().get(pk=group.match.pk, workspace=workspace)
    before = {f: getattr(invoice, f) for f in UPDATE_AUDIT}
    before_lines = invoice.line_items.count()
    invoice.invoice_date = header["invoice_date"]
    invoice.due_date = header.get("due_date") or None
    invoice.party = group.party
    invoice.save(update_fields=["invoice_date", "due_date", "party", "updated_at"])
    line_math.replace_line_items(invoice, _lines(group))
    details = shipping_service.get_details(invoice)
    if details is not None:  # re-derive the financial year and round-off
        shipping_service.save_details(invoice, {})
    services.refresh_duplicate_flag(invoice)
    invoice.refresh_from_db()
    changes = diff(
        {k: paise_to_str(v) if k.endswith("_paise") else v for k, v in before.items()},
        {
            f: paise_to_str(getattr(invoice, f)) if f.endswith("_paise") else getattr(invoice, f)
            for f in UPDATE_AUDIT
        },
    )
    changes["line_items"] = {"before": before_lines, "after": len(group.lines)}
    log_action(request, invoice, "updated", {**changes, "source": "excel_import"})
    if group.paid_paise is not None:
        already = payment_service.paid_total(invoice.id)
        _record_payment(request, workspace, invoice, group.paid_paise - already)
    return invoice


@transaction.atomic
def confirm(request, workspace: Workspace, upload, decisions: dict[str, str]) -> dict:
    """Import the file. `decisions` maps a duplicate invoice's number to "update" (else skip)."""
    groups, _ = analyse(workspace, upload)
    created = updated = skipped = failed = 0
    outcomes = []
    for group in groups:
        outcome = "skipped"
        if group.status == "error":
            failed += 1
            outcome = "error"
        elif group.status == "new":
            _create(request, workspace, group)
            created += 1
            outcome = "created"
        elif decisions.get(group.key) == "update" and group.update_blocked is None:
            _update(request, workspace, group)
            updated += 1
            outcome = "updated"
        else:
            skipped += 1
        outcomes.append({"key": group.key, "outcome": outcome})
    return {
        "created": created,
        "updated": updated,
        "skipped": skipped,
        "errors": failed,
        "invoices": outcomes,
    }
