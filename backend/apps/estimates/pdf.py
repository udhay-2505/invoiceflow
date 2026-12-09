"""Estimate PDF: the shared branded layout (services/pdf.py), titled "ESTIMATE"."""

from __future__ import annotations

from apps.estimates.models import Estimate
from services.pdf import PdfDocument, PdfLine, nice_date, quantity_text, render


def render_estimate_pdf(estimate: Estimate) -> bytes:
    meta = [("Estimate #", estimate.estimate_number), ("Date", nice_date(estimate.estimate_date))]
    if estimate.valid_until:
        meta.append(("Valid until", nice_date(estimate.valid_until)))
    totals = [("Subtotal", estimate.subtotal_paise)]
    if estimate.discount_paise:
        totals.append(("Discount", -estimate.discount_paise))
    totals += [("Tax", estimate.tax_amount_paise), ("Total", estimate.total_paise)]
    return render(
        PdfDocument(
            title="ESTIMATE",
            workspace=estimate.workspace,
            currency=estimate.currency,
            meta=meta,
            party_label="Prepared for",
            party_name=estimate.party.display_name if estimate.party else None,
            lines=[
                PdfLine(
                    description=line.description,
                    quantity=quantity_text(line.quantity),
                    unit_price_paise=line.unit_price_paise,
                    tax_rate_bps=line.tax_rate_bps,
                    discount_bps=line.discount_bps,
                    line_total_paise=line.line_total_paise,
                )
                for line in estimate.line_items.all()
            ],
            totals=totals,
            sections=[("Notes", estimate.notes), ("Terms & conditions", estimate.terms)],
        )
    )
