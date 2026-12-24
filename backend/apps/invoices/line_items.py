"""Invoice line items: server-side amount computation and replacement.

Per line (all integer paise, rounded half up to the paisa):
    subtotal  = unit_price x quantity
    discount  = subtotal x discount_bps / 10000
    tax       = (subtotal - discount) x tax_rate_bps / 10000
    total     = subtotal - discount + tax

Invoice totals are the sums over its lines, so subtotal - discount + tax == total exactly.
Client-supplied totals are never used.

GST split (derived on every read, never stored). tax_rate_bps is the total GST rate:
    igst       IGST = tax                       (CGST = SGST = 0)
    cgst_sgst  CGST = tax / 2 rounded half up, SGST = tax - CGST   (IGST = 0)
so CGST + SGST + IGST == the line's tax exactly; an odd paisa goes to CGST.
Rates: igst -> IGST at the full rate; cgst_sgst -> CGST and SGST at half the rate each.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal

from apps.invoices.models import GstTaxType, Invoice, InvoiceLineItem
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


@dataclass(frozen=True)
class GstSplit:
    """A line's (or a sum of lines') tax by levy. Rates are percentages (Decimal)."""

    cgst_paise: int = 0
    sgst_paise: int = 0
    igst_paise: int = 0
    cgst_rate: Decimal = Decimal(0)
    sgst_rate: Decimal = Decimal(0)
    igst_rate: Decimal = Decimal(0)


def split_tax(tax_paise: int, tax_rate_bps: int, tax_type: str) -> GstSplit:
    rate = Decimal(tax_rate_bps) / 100  # bps -> percent
    if tax_type == GstTaxType.CGST_SGST:
        cgst = _round(Decimal(tax_paise) / 2)
        return GstSplit(
            cgst_paise=cgst,
            sgst_paise=tax_paise - cgst,
            cgst_rate=rate / 2,
            sgst_rate=rate / 2,
        )
    return GstSplit(igst_paise=tax_paise, igst_rate=rate)


def line_split(line) -> GstSplit:
    """Split of a stored line (InvoiceLineItem) from its stored tax amount."""
    return split_tax(line.tax_amount_paise, line.tax_rate_bps, line.tax_type)


@dataclass(frozen=True)
class GstTotals:
    cgst_paise: int
    sgst_paise: int
    igst_paise: int
    uses_cgst_sgst: bool  # some line is intra-state
    uses_igst: bool  # some line is inter-state


def gst_totals(lines: list[tuple[GstSplit, str]]) -> GstTotals:
    """Sum of (split, tax_type) pairs."""
    return GstTotals(
        cgst_paise=sum(split.cgst_paise for split, _ in lines),
        sgst_paise=sum(split.sgst_paise for split, _ in lines),
        igst_paise=sum(split.igst_paise for split, _ in lines),
        uses_cgst_sgst=any(t == GstTaxType.CGST_SGST for _, t in lines),
        uses_igst=any(t == GstTaxType.IGST for _, t in lines),
    )


def invoice_gst_totals(lines) -> GstTotals:
    """GST totals of stored invoice lines."""
    return gst_totals([(line_split(line), line.tax_type) for line in lines])


def rate_text(rate: Decimal) -> str:
    """Decimal("9") -> "9", Decimal("2.50") -> "2.5", Decimal("0.125") -> "0.125"."""
    text = f"{rate:f}"
    return text.rstrip("0").rstrip(".") if "." in text else text


def gst_payload(split: GstSplit) -> dict:
    return {
        "cgst_rate": rate_text(split.cgst_rate),
        "sgst_rate": rate_text(split.sgst_rate),
        "igst_rate": rate_text(split.igst_rate),
        "cgst_amount": paise_to_str(split.cgst_paise),
        "sgst_amount": paise_to_str(split.sgst_paise),
        "igst_amount": paise_to_str(split.igst_paise),
    }


def gst_totals_payload(totals: GstTotals) -> dict:
    return {
        "cgst": paise_to_str(totals.cgst_paise),
        "sgst": paise_to_str(totals.sgst_paise),
        "igst": paise_to_str(totals.igst_paise),
    }


def replace_line_items(invoice: Invoice, lines: list[dict]) -> InvoiceAmounts:
    """Replace the invoice's lines with `lines` (validated dicts) and set its totals.

    Each dict: item (Item | None), description, quantity (Decimal), unit_price_paise,
    tax_rate_bps, discount_bps, and optionally hsn_sac_code and tax_type. A missing tax_type
    is taken from the GSTINs (apps/invoices/gst.py). Saves the invoice's amount fields;
    caller holds the lock.
    """
    from apps.invoices.gst import suggested_tax_type

    default_type = suggested_tax_type(invoice.workspace, invoice.party)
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
            hsn_sac_code=line.get("hsn_sac_code", ""),
            tax_type=line.get("tax_type") or default_type,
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
    # Shipping invoices round the total to the nearest rupee (apps/invoices/shipping.py).
    from apps.invoices.models import ShippingDetails
    from apps.invoices.shipping import roundoff_for

    details = ShippingDetails.objects.filter(invoice=invoice).first()
    if details is not None:
        details.roundoff_amount = roundoff_for(totals.total_paise)
        details.save(update_fields=["roundoff_amount", "updated_at"])
        invoice.total_paise += details.roundoff_amount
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


def line_item_payload(line) -> dict:
    """API shape of a stored line (amounts as decimal strings). Estimate lines share this
    shape; only invoice lines carry HSN/SAC and the GST split."""
    payload = {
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
    if isinstance(line, InvoiceLineItem):
        payload |= {
            "hsn_sac_code": line.hsn_sac_code,
            "tax_type": line.tax_type,
            **gst_payload(line_split(line)),
        }
    return payload


def line_audit_summary(line: InvoiceLineItem | dict) -> dict:
    """Compact line description for the audit log."""
    if isinstance(line, InvoiceLineItem):
        line = line_item_payload(line)
    return {
        key: line.get(key)
        for key in (
            "description",
            "quantity",
            "unit_price",
            "tax_rate_bps",
            "discount_bps",
            "hsn_sac_code",
            "tax_type",
            "line_total",
        )
    }
