"""Estimate PDF (ReportLab). Branded "ESTIMATE" with the workspace's name and address.

Helvetica has no rupee glyph, so amounts print as "INR 1,23,456.00".
"""

from __future__ import annotations

import io
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.enums import TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from apps.estimates.models import Estimate
from apps.invoices.line_items import line_item_payload
from utils.money import format_inr


def money(paise: int, currency: str) -> str:
    if currency == "INR":
        return format_inr(paise).replace("₹", "INR ")
    whole, frac = divmod(abs(paise), 100)
    return f"{'-' if paise < 0 else ''}{currency} {whole:,}.{frac:02d}"


def _percent(bps: int) -> str:
    text = f"{bps / 100:.2f}".rstrip("0").rstrip(".")
    return f"{text}%"


def _p(text: str, style) -> Paragraph:
    return Paragraph(escape(text).replace("\n", "<br/>"), style)


def render_estimate_pdf(estimate: Estimate) -> bytes:
    ws = estimate.workspace
    styles = getSampleStyleSheet()
    body = styles["BodyText"]
    small = ParagraphStyle("small", parent=body, fontSize=8.5, leading=11, textColor=colors.grey)
    right = ParagraphStyle("right", parent=body, alignment=TA_RIGHT)
    title = ParagraphStyle("title", parent=styles["Title"], alignment=TA_RIGHT, fontSize=22)
    cur = estimate.currency

    buffer = io.BytesIO()
    doc = SimpleDocTemplate(
        buffer,
        pagesize=A4,
        leftMargin=18 * mm,
        rightMargin=18 * mm,
        topMargin=16 * mm,
        bottomMargin=16 * mm,
        title=f"Estimate {estimate.estimate_number}",
        author=ws.legal_name or ws.name,
    )
    story = []

    business = [f"<b>{escape(ws.legal_name or ws.name)}</b>"]
    if ws.address:
        business.append(escape(ws.address).replace("\n", "<br/>"))
    if ws.gstin:
        business.append(f"GSTIN: {escape(ws.gstin)}")
    meta = [
        f"<b>Estimate #</b> {escape(estimate.estimate_number)}",
        f"<b>Date</b> {estimate.estimate_date.strftime('%d %b %Y')}",
    ]
    if estimate.valid_until:
        meta.append(f"<b>Valid until</b> {estimate.valid_until.strftime('%d %b %Y')}")
    header = Table(
        [
            [
                Paragraph("<br/>".join(business), body),
                [Paragraph("ESTIMATE", title), Paragraph("<br/>".join(meta), right)],
            ]
        ],
        colWidths=[95 * mm, 79 * mm],
    )
    header.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP")]))
    story += [header, Spacer(1, 8 * mm)]

    if estimate.party:
        story += [
            Paragraph("<b>Prepared for</b>", small),
            _p(estimate.party.display_name, body),
            Spacer(1, 6 * mm),
        ]

    rows = [["#", "Description", "Qty", "Unit price", "GST", "Disc.", "Amount"]]
    for number, line in enumerate(estimate.line_items.all(), 1):
        data = line_item_payload(line)
        rows.append(
            [
                str(number),
                _p(line.description, body),
                data["quantity"].rstrip("0").rstrip("."),
                money(line.unit_price_paise, cur),
                _percent(line.tax_rate_bps),
                _percent(line.discount_bps) if line.discount_bps else "-",
                money(line.line_total_paise, cur),
            ]
        )
    lines_table = Table(
        rows,
        colWidths=[8 * mm, 62 * mm, 14 * mm, 28 * mm, 14 * mm, 14 * mm, 34 * mm],
        repeatRows=1,
    )
    lines_table.setStyle(
        TableStyle(
            [
                ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                ("FONTSIZE", (0, 0), (-1, -1), 9),
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#f1f5f9")),
                ("LINEBELOW", (0, 0), (-1, -1), 0.25, colors.HexColor("#cbd5e1")),
                ("ALIGN", (2, 0), (-1, -1), "RIGHT"),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ]
        )
    )
    story += [lines_table, Spacer(1, 5 * mm)]

    totals = [["Subtotal", money(estimate.subtotal_paise, cur)]]
    if estimate.discount_paise:
        totals.append(["Discount", "-" + money(estimate.discount_paise, cur)])
    totals += [
        ["Tax", money(estimate.tax_amount_paise, cur)],
        ["Total", money(estimate.total_paise, cur)],
    ]
    totals_table = Table(totals, colWidths=[40 * mm, 40 * mm], hAlign="RIGHT")
    totals_table.setStyle(
        TableStyle(
            [
                ("ALIGN", (0, 0), (-1, -1), "RIGHT"),
                ("FONTNAME", (0, -1), (-1, -1), "Helvetica-Bold"),
                ("LINEABOVE", (0, -1), (-1, -1), 0.75, colors.black),
            ]
        )
    )
    story += [totals_table, Spacer(1, 8 * mm)]

    for heading, text in (("Notes", estimate.notes), ("Terms & conditions", estimate.terms)):
        if text:
            story += [Paragraph(f"<b>{heading}</b>", body), _p(text, body), Spacer(1, 4 * mm)]

    doc.build(story)
    return buffer.getvalue()
