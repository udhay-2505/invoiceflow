"""Shipping invoices: an invoice plus a ShippingDetails row (see models.ShippingDetails).

Derived on every save, never taken from the client:
    financial_year   April-March year of the invoice date: 2026-07-24 -> "2026-27",
                     2027-03-31 -> "2026-27", 2027-04-01 -> "2027-28"; "" without a date
    state_code       first two digits of the workspace GSTIN (kept as entered when the
                     workspace has no valid GSTIN); state defaults to that code's name
    consignee_state_code / consignee_state   from the consignee GSTIN when it is valid
    bank_*           copied from the workspace's bank details when a new shipping invoice is
                     created without any (the invoice keeps its own copy after that)
    roundoff_amount  paise that bring the line total to the nearest whole rupee (half up),
                     -49..50; the invoice's total_paise includes it

Amounts are integer paise throughout.
"""

from __future__ import annotations

from datetime import date

from apps.invoices import gst
from apps.invoices.models import Invoice, ShippingDetails

# Every client-editable field (the derived ones above are not in this list).
EDITABLE_FIELDS = (
    "consignee_name",
    "consignee_address",
    "consignee_gstin",
    "consignee_state",
    "consignee_state_code",
    "port",
    "vessel_flight",
    "weight",
    "containers_count",
    "cargo_description",
    "be_number",
    "bl_number",
    "doc_number",
    "transport_from",
    "transport_to",
    "container_numbers",
    "invoice_number_prefix",
    "state",
    "state_code",
    "signatory_name",
    "signatory_designation",
    "jurisdiction",
    "bank_account_name",
    "bank_account_number",
    "bank_account_type",
    "bank_ifsc",
    "bank_address",
)


# Prefilled from the workspace's bank details on a new shipping invoice.
BANK_FIELDS = (
    "bank_account_name",
    "bank_account_number",
    "bank_account_type",
    "bank_ifsc",
    "bank_address",
)


def financial_year(day: date | None) -> str:
    """Indian financial year (April to March) containing `day`, e.g. "2026-27"."""
    if day is None:
        return ""
    start = day.year if day.month >= 4 else day.year - 1
    return f"{start}-{(start + 1) % 100:02d}"


def roundoff_for(total_paise: int) -> int:
    """Paise to add to reach the nearest whole rupee (half up): 60 -> +40, 40 -> -40."""
    remainder = total_paise % 100
    return 100 - remainder if remainder >= 50 else -remainder


def derive(details: ShippingDetails, invoice: Invoice) -> None:
    """Fill the derived fields from the invoice and its workspace (doesn't save)."""
    details.financial_year = financial_year(invoice.invoice_date)
    # A valid GSTIN settles the state (its first two digits); without one, what was typed
    # stays, with the name filled in from a known code.
    ours = gst.gstin_state_code(invoice.workspace.gstin)
    if ours:
        details.state_code, details.state = ours, gst.STATE_NAMES[ours]
    elif details.state_code and not details.state:
        details.state = gst.STATE_NAMES.get(details.state_code, "")
    theirs = gst.gstin_state_code(details.consignee_gstin)
    if theirs:
        details.consignee_state_code, details.consignee_state = theirs, gst.STATE_NAMES[theirs]
    elif details.consignee_state_code and not details.consignee_state:
        details.consignee_state = gst.STATE_NAMES.get(details.consignee_state_code, "")


def lines_total(invoice: Invoice) -> int | None:
    """Sum of the invoice's line totals, or None for an invoice without lines."""
    totals = [line.line_total_paise for line in invoice.line_items.all()]
    return sum(totals) if totals else None


def apply_roundoff(invoice: Invoice, details: ShippingDetails | None) -> None:
    """Set the round-off and the invoice total from the lines (doesn't save the invoice).

    Invoices without lines (uploaded) keep their recorded total and no round-off."""
    base = lines_total(invoice)
    if base is None:
        if details is not None and details.roundoff_amount:
            invoice.total_paise -= details.roundoff_amount
            details.roundoff_amount = 0
        return
    roundoff = roundoff_for(base) if details is not None else 0
    if details is not None:
        details.roundoff_amount = roundoff
    invoice.total_paise = base + roundoff


def save_details(invoice: Invoice, data: dict) -> ShippingDetails:
    """Create or update the invoice's shipping details from validated `data`, re-derive the
    computed fields and the invoice total. Caller holds the invoice row lock."""
    details = ShippingDetails.objects.filter(invoice=invoice).first()
    if details is None:
        details = ShippingDetails(invoice=invoice)
        if not any(field in data for field in BANK_FIELDS):
            for field in BANK_FIELDS:
                setattr(details, field, getattr(invoice.workspace, field))
    for field in EDITABLE_FIELDS:
        if field in data:
            setattr(details, field, data[field])
    derive(details, invoice)
    apply_roundoff(invoice, details)
    details.save()
    invoice.save(update_fields=["total_paise", "updated_at"])
    return details


def remove_details(invoice: Invoice) -> None:
    """Back to a standard invoice: drop the details and the round-off from the total."""
    ShippingDetails.objects.filter(invoice=invoice).delete()
    apply_roundoff(invoice, None)
    invoice.save(update_fields=["total_paise", "updated_at"])


def display_number(invoice: Invoice, details: ShippingDetails | None = None, workspace=None) -> str:
    """The number as printed. For a shipping invoice with a prefix, the prefix takes the place
    of the workspace's numbering prefix: "INV-0045" -> "IMP/26-27/0045", "045" ->
    "IMP/26-27/045"; a number that already starts with it is left alone. Otherwise the plain
    number ("" if none). Pass `workspace` to save a query when it's at hand."""
    number = invoice.invoice_number or ""
    if details is None:
        details = get_details(invoice)
    prefix = details.invoice_number_prefix if details else ""
    if not number or not prefix or number.startswith(prefix):
        return number
    workspace = workspace or invoice.workspace
    auto_prefix = (
        workspace.bill_prefix
        if invoice.direction == Invoice.Direction.OUTGOING
        else workspace.invoice_prefix
    )
    if auto_prefix and number.startswith(auto_prefix) and len(number) > len(auto_prefix):
        number = number[len(auto_prefix) :]
    return f"{prefix}{number}"


def get_details(invoice: Invoice) -> ShippingDetails | None:
    try:
        return invoice.shipping_details
    except ShippingDetails.DoesNotExist:
        return None


def payload(details: ShippingDetails) -> dict:
    from invoiceflow.utils.fields import paise_to_str

    data = {field: getattr(details, field) for field in EDITABLE_FIELDS}
    data["financial_year"] = details.financial_year
    data["roundoff_amount"] = paise_to_str(details.roundoff_amount)
    return data
