"""Invoice line items: server-side amount computation and replacement.

Per line (all integer paise, rounded half up to the paisa):
    subtotal  = unit_price x quantity
    discount  = subtotal x discount_bps / 10000
    tax       = (subtotal - discount) x tax_rate_bps / 10000
    total     = subtotal - discount + tax

Invoice totals are the sums over its lines, so subtotal - discount + tax == total exactly.
Client-supplied totals are never used.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal

from apps.invoices.models import Invoice, InvoiceLineItem
from invoiceflow.utils.fields import paise_to_str

BPS_DENOMINATOR = Decimal(10000)
MAX_LINE_ITEMS = 200
# Same ceiling as AmountField: 13 integer digits of rupees.
MAX_TOTAL_PAISE = 10**15


def _round(value: Decimal) -> int:
    return int(value.quantize(Decimal(1), rounding=ROUND_HALF_UP))


@dataclass(frozen=True)
class LineAmounts:
    subtotal_paise: int
    discount_paise: int
    tax_amount_paise: int
    line_total_paise: int


def compute_line(
    unit_price_paise: int, quantity: Decimal, tax_rate_bps: int, discount_bps: int
) -> LineAmounts:
    subtotal = _round(Decimal(unit_price_paise) * quantity)
    discount = _round(Decimal(subtotal) * discount_bps / BPS_DENOMINATOR)
    after_discount = subtotal - discount
    tax = _round(Decimal(after_discount) * tax_rate_bps / BPS_DENOMINATOR)
    return LineAmounts(subtotal, discount, tax, after_discount + tax)


@dataclass(frozen=True)
class InvoiceAmounts:
    subtotal_paise: int
    discount_paise: int
    tax_amount_paise: int
    total_paise: int


def sum_lines(lines: list[LineAmounts]) -> InvoiceAmounts:
    return InvoiceAmounts(
        subtotal_paise=sum(line.subtotal_paise for line in lines),
        discount_paise=sum(line.discount_paise for line in lines),
        tax_amount_paise=sum(line.tax_amount_paise for line in lines),
        total_paise=sum(line.line_total_paise for line in lines),
    )


def replace_line_items(invoice: Invoice, lines: list[dict]) -> InvoiceAmounts:
    """Replace the invoice's lines with `lines` (validated dicts) and set its totals.

    Each dict: item (Item | None), description, quantity (Decimal), unit_price_paise,
    tax_rate_bps, discount_bps. Saves the invoice's amount fields; caller holds the lock.
    """
    computed = [
        compute_line(
            line["unit_price_paise"], line["quantity"], line["tax_rate_bps"], line["discount_bps"]
        )
        for line in lines
    ]
    InvoiceLineItem.objects.filter(invoice=invoice).delete()
    InvoiceLineItem.objects.bulk_create(
        InvoiceLineItem(
            workspace_id=invoice.workspace_id,
            invoice=invoice,
            item=line["item"],
            position=position,
            description=line["description"],
            quantity=line["quantity"],
            unit_price_paise=line["unit_price_paise"],
            tax_rate_bps=line["tax_rate_bps"],
            discount_bps=line["discount_bps"],
            subtotal_paise=amounts.subtotal_paise,
            discount_paise=amounts.discount_paise,
            tax_amount_paise=amounts.tax_amount_paise,
            line_total_paise=amounts.line_total_paise,
        )
        for position, (line, amounts) in enumerate(zip(lines, computed, strict=True))
    )
    totals = sum_lines(computed)
    invoice.subtotal_paise = totals.subtotal_paise
    invoice.discount_paise = totals.discount_paise
    invoice.tax_amount_paise = totals.tax_amount_paise
    invoice.total_paise = totals.total_paise
    invoice.save(
        update_fields=[
            "subtotal_paise",
            "discount_paise",
            "tax_amount_paise",
            "total_paise",
            "updated_at",
        ]
    )
    return totals


def line_item_payload(line: InvoiceLineItem) -> dict:
    """API shape of a stored line (amounts as decimal strings)."""
    return {
        "id": str(line.id),
        "item_id": str(line.item_id) if line.item_id else None,
        "description": line.description,
        "quantity": str(line.quantity),
        "unit_price": paise_to_str(line.unit_price_paise),
        "tax_rate_bps": line.tax_rate_bps,
        "discount_bps": line.discount_bps,
        "subtotal": paise_to_str(line.subtotal_paise),
        "discount": paise_to_str(line.discount_paise),
        "tax_amount": paise_to_str(line.tax_amount_paise),
        "line_total": paise_to_str(line.line_total_paise),
    }


def line_audit_summary(line: InvoiceLineItem | dict) -> dict:
    """Compact line description for the audit log."""
    if isinstance(line, InvoiceLineItem):
        line = line_item_payload(line)
    return {
        key: line[key]
        for key in (
            "description",
            "quantity",
            "unit_price",
            "tax_rate_bps",
            "discount_bps",
            "line_total",
        )
    }
