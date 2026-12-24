"""Invoice PDF (Phase 11): the shared branded layout (services/pdf.py).

"TAX INVOICE" for incoming (receivable) invoices, "BILL" for outgoing (payable) ones.
Invoices created from line items list their lines; uploaded invoices (no lines) show one
summary line for the recorded amounts. Paid and balance come from the status engine.

Invoices with lines use the GST layout: HSN/SAC and CGST/SGST/IGST columns (each only when
some line needs it) and CGST, SGST and IGST totals before the grand total. The split is
derived from each line's stored tax (apps/invoices/line_items.py), never stored.
"""

from __future__ import annotations

from apps.invoices import line_items as line_math
from apps.invoices import shipping
from apps.invoices.models import Invoice
from apps.invoices.services import status_for
from apps.invoices.shipping_pdf import render_shipping_pdf
from services.pdf import PdfDocument, PdfLine, nice_date, quantity_text, render


def render_invoice_pdf(invoice: Invoice) -> bytes:
    workspace = invoice.workspace
    incoming = invoice.direction == Invoice.Direction.INCOMING
    meta = [
        ("Invoice #" if incoming else "Bill #", invoice.invoice_number or "-"),
        ("Date", nice_date(invoice.invoice_date)),
    ]
    if invoice.due_date:
        meta.append(("Due date", nice_date(invoice.due_date)))

    stored = list(invoice.line_items.all())
    lines = []
    for line in stored:
        split = line_math.line_split(line)
        lines.append(
            PdfLine(
                description=line.description,
                quantity=quantity_text(line.quantity),
                unit_price_paise=line.unit_price_paise,
                tax_rate_bps=line.tax_rate_bps,
                discount_bps=line.discount_bps,
                line_total_paise=line.line_total_paise,
                hsn_sac_code=line.hsn_sac_code,
                tax_type=line.tax_type,
                cgst_rate=line_math.rate_text(split.cgst_rate),
                sgst_rate=line_math.rate_text(split.sgst_rate),
                igst_rate=line_math.rate_text(split.igst_rate),
                cgst_paise=split.cgst_paise,
                sgst_paise=split.sgst_paise,
                igst_paise=split.igst_paise,
            )
        )
    if not lines:  # uploaded invoice: the recorded amounts only
        lines = [
            PdfLine(
                description=invoice.description or "As per the attached document",
                quantity="1",
                unit_price_paise=invoice.subtotal_paise or invoice.total_paise or 0,
                tax_rate_bps=0,
                discount_bps=0,
                line_total_paise=invoice.subtotal_paise or invoice.total_paise or 0,
            )
        ]

    # Shipping invoices have their own layout (apps/invoices/shipping_pdf.py).
    details = shipping.get_details(invoice)
    if details is not None:
        return render_shipping_pdf(invoice, details, lines)

    totals = [("Subtotal", invoice.subtotal_paise or 0)]
    if invoice.discount_paise:
        totals.append(("Discount", -invoice.discount_paise))
    if stored:
        gst = line_math.invoice_gst_totals(stored)
        if gst.uses_cgst_sgst:
            totals += [("CGST", gst.cgst_paise), ("SGST", gst.sgst_paise)]
        if gst.uses_igst:
            totals.append(("IGST", gst.igst_paise))
        totals.append(("Grand total", invoice.total_paise or 0))
    else:
        totals += [("Tax", invoice.tax_amount_paise or 0), ("Total", invoice.total_paise or 0)]
    after = []
    status = status_for(invoice, workspace)
    if status is not None and status.amount_paid_paise:
        after = [("Paid", status.amount_paid_paise), ("Balance due", status.outstanding_paise)]

    return render(
        PdfDocument(
            title="TAX INVOICE" if incoming else "BILL",
            workspace=workspace,
            currency=invoice.currency,
            meta=meta,
            party_label="Bill to" if incoming else "Supplier",
            party_name=invoice.party.display_name if invoice.party else None,
            lines=lines,
            totals=totals,
            after_totals=after,
            sections=[("Notes", invoice.description if stored else "")],
            gst_split=bool(stored),
        )
    )
