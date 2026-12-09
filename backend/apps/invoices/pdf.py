"""Invoice PDF (Phase 11): the shared branded layout (services/pdf.py).

"TAX INVOICE" for incoming (receivable) invoices, "BILL" for outgoing (payable) ones.
Invoices created from line items list their lines; uploaded invoices (no lines) show one
summary line for the recorded amounts. Paid and balance come from the status engine.
"""

from __future__ import annotations

from apps.invoices.models import Invoice
from apps.invoices.services import status_for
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

    lines = [
        PdfLine(
            description=line.description,
            quantity=quantity_text(line.quantity),
            unit_price_paise=line.unit_price_paise,
            tax_rate_bps=line.tax_rate_bps,
            discount_bps=line.discount_bps,
            line_total_paise=line.line_total_paise,
        )
        for line in invoice.line_items.all()
    ]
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

    totals = [("Subtotal", invoice.subtotal_paise or 0)]
    if invoice.discount_paise:
        totals.append(("Discount", -invoice.discount_paise))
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
            sections=[("Notes", invoice.description if invoice.line_items.exists() else "")],
        )
    )
