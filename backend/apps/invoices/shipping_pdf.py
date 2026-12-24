"""Shipping invoice PDF: the layout for invoices that have ShippingDetails.

Sections, top to bottom:
    letterhead (workspace) and title bar
    1 Receiver / Billed To (the invoice's party)   2 Consignee / Shipped To   (side by side)
    3 Shipment details   4 Transportation details
    5 Invoice particulars (HSN/SAC, CGST/SGST/IGST columns, as on GST invoices)
    6 Tax summary with round-off, and the amount in words
    7 Bank details   8 Container numbers   9 Terms & conditions
    10 Authorised signatory and jurisdiction

Every amount is integer paise; the split comes from apps/invoices/line_items.py.
"""

from __future__ import annotations

import io
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import (
    HRFlowable,
    KeepTogether,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

from apps.invoices import gst
from apps.invoices import line_items as line_math
from apps.invoices.models import Invoice, ShippingDetails
from apps.invoices.shipping import DEFAULT_TERMS
from services.pdf import (
    PAGE_WIDTH,
    PdfDocument,
    PdfLine,
    _footer_painter,
    _gst_line_rows,
    _letterhead,
    accent_color,
    money,
    nice_date,
    text_color_on,
)
from utils.words import amount_in_words

BORDER = colors.HexColor("#94a3b8")
GAP = 1.5 * mm  # between sections: a typical shipping invoice fits on one A4 page
LIGHT = colors.HexColor("#f1f5f9")


def display_number(invoice: Invoice, details: ShippingDetails) -> str:
    """Prefix + number ("IMP/26-27/" + "045"), unless the number already has the prefix."""
    number = invoice.invoice_number or "-"
    prefix = details.invoice_number_prefix
    if prefix and not number.startswith(prefix):
        return f"{prefix}{number}"
    return number


def _styles():
    base = getSampleStyleSheet()["BodyText"]
    # BodyText adds 6 pt above every paragraph; this layout spaces with table padding.
    body = ParagraphStyle(
        "ship_body", parent=base, fontSize=8.5, leading=11, spaceBefore=0, spaceAfter=1
    )
    return {
        "body": body,
        "bold": ParagraphStyle("ship_bold", parent=body, fontName="Helvetica-Bold"),
        "label": ParagraphStyle(
            "ship_label",
            parent=body,
            fontSize=7.5,
            leading=9.5,
            textColor=colors.HexColor("#475569"),
        ),
        "right": ParagraphStyle("ship_right", parent=body, alignment=TA_RIGHT),
        "bold_right": ParagraphStyle(
            "ship_bold_right", parent=body, fontName="Helvetica-Bold", alignment=TA_RIGHT
        ),
        "center": ParagraphStyle("ship_center", parent=body, alignment=TA_CENTER),
        "small": ParagraphStyle("ship_small", parent=body, fontSize=7.5, leading=9.5),
    }


def _p(text: str, style) -> Paragraph:
    return Paragraph(escape(text or "").replace("\n", "<br/>"), style)


def _heading(text: str, accent, on_accent) -> Table:
    """A full-width section heading bar."""
    style = ParagraphStyle(
        "ship_heading",
        fontName="Helvetica-Bold",
        fontSize=8.5,
        leading=10,
        textColor=on_accent,
    )
    table = Table([[Paragraph(escape(text.upper()), style)]], colWidths=[PAGE_WIDTH])
    table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, -1), accent),
                ("TOPPADDING", (0, 0), (-1, -1), 3),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
            ]
        )
    )
    return table


def _boxed(rows, col_widths, *, shade_labels: bool = False) -> Table:
    table = Table(rows, colWidths=col_widths)
    commands = [
        ("BOX", (0, 0), (-1, -1), 0.6, BORDER),
        ("INNERGRID", (0, 0), (-1, -1), 0.3, BORDER),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE" if shade_labels else "TOP"),
        ("TOPPADDING", (0, 0), (-1, -1), 2),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 2.5),
    ]
    if shade_labels:  # label/value pairs: shade the label columns
        commands += [
            ("BACKGROUND", (col, 0), (col, -1), LIGHT) for col in range(0, len(col_widths), 2)
        ]
    table.setStyle(TableStyle(commands))
    return table


def _label_value_grid(pairs: list[tuple[str, str]], s, columns: int = 2) -> Table:
    """(label, value) pairs laid out `columns` pairs per row, boxed."""
    label_w = 30 * mm
    value_w = PAGE_WIDTH / columns - label_w
    rows, row = [], []
    for label, value in pairs:
        row += [_p(label, s["label"]), _p(value or "-", s["body"])]
        if len(row) == columns * 2:
            rows.append(row)
            row = []
    if row:
        row += [""] * (columns * 2 - len(row))
        rows.append(row)
    return _boxed(rows, [label_w, value_w] * columns, shade_labels=True)


def _party_block(title: str, lines: list[tuple[str, str]], name: str, s) -> list:
    block = [_p(title, s["label"]), _p(name or "-", s["bold"])]
    for label, value in lines:
        if value:
            block.append(_p(f"{label}{value}" if label else value, s["body"]))
    return block


def _state_text(state: str, code: str) -> str:
    if state and code:
        return f"{state} (Code {code})"
    return state or (f"Code {code}" if code else "")


def render_shipping_pdf(invoice: Invoice, details: ShippingDetails, lines: list[PdfLine]) -> bytes:
    ws = invoice.workspace
    cur = invoice.currency
    s = _styles()
    accent = accent_color(ws)
    on_accent = text_color_on(accent)
    footer = (ws.letterhead_footer or "").strip()
    number = display_number(invoice, details)

    buffer = io.BytesIO()
    pdf = SimpleDocTemplate(
        buffer,
        pagesize=A4,
        leftMargin=18 * mm,
        rightMargin=18 * mm,
        topMargin=12 * mm,
        bottomMargin=(30 if footer else 14) * mm,
        title=f"Tax Invoice {number}",
        author=ws.legal_name or ws.name,
    )
    story = _letterhead(ws, getSampleStyleSheet())
    story += [
        Spacer(1, 2 * mm),
        HRFlowable(width="100%", thickness=1.2, color=accent, spaceAfter=2 * mm),
    ]

    # Title bar and the invoice's own details.
    title = ParagraphStyle(
        "ship_title", fontName="Helvetica-Bold", fontSize=14, leading=17, textColor=on_accent
    )
    title_right = ParagraphStyle("ship_title_r", parent=title, fontSize=10.5, alignment=TA_RIGHT)
    bar = Table(
        [[Paragraph("TAX INVOICE", title), Paragraph(escape(number), title_right)]],
        colWidths=[PAGE_WIDTH * 0.5, PAGE_WIDTH * 0.5],
    )
    bar.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, -1), accent),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("TOPPADDING", (0, 0), (-1, -1), 5),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
            ]
        )
    )
    story += [bar, Spacer(1, 2 * mm)]
    meta = [
        ("Invoice No.", number),
        ("Invoice date", nice_date(invoice.invoice_date)),
        ("Financial year", details.financial_year),
        ("Due date", nice_date(invoice.due_date) if invoice.due_date else ""),
        ("State", details.state),
        ("State code", details.state_code),
    ]
    story += [_label_value_grid(meta, s, columns=3), Spacer(1, GAP)]

    # 1 + 2: Receiver (billed to) and consignee (shipped to), side by side.
    party = invoice.party
    party_code = gst.gstin_state_code(party.gstin) if party else None
    receiver = _party_block(
        "RECEIVER / BILLED TO",
        [
            ("", party.billing_address if party else ""),
            ("GSTIN: ", party.gstin if party else ""),
            ("State: ", _state_text(gst.STATE_NAMES.get(party_code or "", ""), party_code or "")),
        ],
        party.display_name if party else "",
        s,
    )
    consignee = _party_block(
        "CONSIGNEE / SHIPPED TO",
        [
            ("", details.consignee_address),
            ("GSTIN: ", details.consignee_gstin),
            ("State: ", _state_text(details.consignee_state, details.consignee_state_code)),
        ],
        details.consignee_name,
        s,
    )
    story += [_boxed([[receiver, consignee]], [PAGE_WIDTH / 2, PAGE_WIDTH / 2]), Spacer(1, GAP)]

    # 3 + 4: shipment and transportation details.
    shipment = [
        ("Port", details.port),
        ("Vessel / Flight", details.vessel_flight),
        ("Weight", details.weight),
        ("Containers", details.containers_count),
        ("Cargo", details.cargo_description),
        ("B/E No.", details.be_number),
        ("B/L No.", details.bl_number),
        ("Doc No.", details.doc_number),
    ]
    story += [
        KeepTogether(
            [
                _heading("Shipment details", accent, on_accent),
                _label_value_grid(shipment, s, columns=2),
            ]
        ),
        Spacer(1, GAP),
        KeepTogether(
            [
                _heading("Transportation details", accent, on_accent),
                _label_value_grid(
                    [("From", details.transport_from), ("To", details.transport_to)], s
                ),
            ]
        ),
        Spacer(1, GAP),
    ]

    # 5: particulars, the same GST table as standard invoices.
    rows, widths, font_size, numeric_from = _gst_line_rows(
        PdfDocument(
            title="",
            workspace=ws,
            currency=cur,
            meta=[],
            party_label="",
            party_name=None,
            lines=lines,
            gst_split=True,
        ),
        s["body"],
    )
    particulars = Table(rows, colWidths=widths, repeatRows=1)
    particulars.setStyle(
        TableStyle(
            [
                ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                ("FONTSIZE", (0, 0), (-1, -1), font_size),
                ("BACKGROUND", (0, 0), (-1, 0), LIGHT),
                ("BOX", (0, 0), (-1, -1), 0.6, BORDER),
                ("INNERGRID", (0, 0), (-1, -1), 0.3, BORDER),
                ("ALIGN", (numeric_from, 0), (-1, -1), "RIGHT"),
                ("VALIGN", (0, 0), (-1, 0), "BOTTOM"),
                ("VALIGN", (0, 1), (-1, -1), "TOP"),
                ("LEFTPADDING", (0, 0), (-1, -1), 3),
                ("RIGHTPADDING", (0, 0), (-1, -1), 3),
            ]
        )
    )
    story += [_heading("Invoice particulars", accent, on_accent), particulars, Spacer(1, GAP)]

    # 6: tax summary, round-off and the amount in words.
    stored = list(invoice.line_items.all())
    split = line_math.invoice_gst_totals(stored)
    taxable = (invoice.subtotal_paise or 0) - (invoice.discount_paise or 0)
    summary = [["Taxable value", money(taxable, cur)]]
    if split.uses_cgst_sgst:
        summary += [["CGST", money(split.cgst_paise, cur)], ["SGST", money(split.sgst_paise, cur)]]
    if split.uses_igst:
        summary.append(["IGST", money(split.igst_paise, cur)])
    summary.append(["Total tax", money(invoice.tax_amount_paise or 0, cur)])
    if details.roundoff_amount:
        sign = "+" if details.roundoff_amount > 0 else "-"
        summary.append(["Round off", f"{sign} {money(abs(details.roundoff_amount), cur)}"])
    summary.append(["Grand total", money(invoice.total_paise or 0, cur)])
    totals = Table(summary, colWidths=[38 * mm, 38 * mm])
    totals.setStyle(
        TableStyle(
            [
                ("FONTSIZE", (0, 0), (-1, -1), 8.5),
                ("TOPPADDING", (0, 0), (-1, -1), 2),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 2.5),
                ("ALIGN", (0, 0), (-1, -1), "RIGHT"),
                ("BOX", (0, 0), (-1, -1), 0.6, BORDER),
                ("INNERGRID", (0, 0), (-1, -1), 0.3, BORDER),
                ("FONTNAME", (0, -1), (-1, -1), "Helvetica-Bold"),
                ("BACKGROUND", (0, -1), (-1, -1), LIGHT),
            ]
        )
    )
    words = (
        amount_in_words(invoice.total_paise or 0)
        if cur == "INR"
        else f"{cur} {money(invoice.total_paise or 0, cur)}"
    )
    words_block = [_p("AMOUNT IN WORDS", s["label"]), _p(words, s["bold"])]
    summary_row = Table(
        [[words_block, totals]], colWidths=[PAGE_WIDTH - 80 * mm, 80 * mm], hAlign="LEFT"
    )
    summary_row.setStyle(
        TableStyle(
            [
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LEFTPADDING", (0, 0), (0, 0), 0),
                ("RIGHTPADDING", (-1, 0), (-1, 0), 0),
                ("ALIGN", (1, 0), (1, 0), "RIGHT"),
            ]
        )
    )
    story += [KeepTogether([summary_row]), Spacer(1, GAP)]

    # 7: bank details (only when any are given).
    bank = [
        ("Account name", details.bank_account_name),
        ("Account no.", details.bank_account_number),
        ("Account type", details.bank_account_type),
        ("IFSC", details.bank_ifsc),
        ("Bank address", details.bank_address),
    ]
    if any(value for _, value in bank):
        story += [
            KeepTogether([_heading("Bank details", accent, on_accent), _label_value_grid(bank, s)]),
            Spacer(1, GAP),
        ]

    # 8: container numbers, numbered, four per row.
    containers = details.container_numbers or []
    if containers:
        per_row = 4
        cells = [_p(f"{n}. {number}", s["body"]) for n, number in enumerate(containers, 1)]
        grid = [cells[i : i + per_row] for i in range(0, len(cells), per_row)]
        grid[-1] += [""] * (per_row - len(grid[-1]))
        story += [
            KeepTogether(
                [
                    _heading(f"Container numbers ({len(containers)})", accent, on_accent),
                    _boxed(grid, [PAGE_WIDTH / per_row] * per_row),
                ]
            ),
            Spacer(1, GAP),
        ]

    # 9 + 10: terms, then the signatory and jurisdiction.
    terms = [_p(f"{n}. {term}", s["small"]) for n, term in enumerate(DEFAULT_TERMS, 1)]
    company = ws.legal_name or ws.name
    signature = [
        _p(f"For {company}", s["bold_right"]),
        Spacer(1, 8 * mm),
        _p(details.signatory_name or "", s["bold_right"]),
        _p(details.signatory_designation or "Authorised Signatory", s["right"]),
    ]
    rows = [[[_p("TERMS & CONDITIONS", s["label"]), *terms], signature]]
    commands = [
        ("BOX", (0, 0), (-1, -1), 0.6, BORDER),
        ("INNERGRID", (0, 0), (-1, -1), 0.3, BORDER),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
    ]
    if details.jurisdiction:  # full-width last row of the same box
        rows.append([_p(details.jurisdiction.upper(), s["center"]), ""])
        commands += [("SPAN", (0, 1), (1, 1)), ("BACKGROUND", (0, 1), (1, 1), LIGHT)]
    closing = Table(rows, colWidths=[PAGE_WIDTH * 0.6, PAGE_WIDTH * 0.4])
    closing.setStyle(TableStyle(commands))
    story.append(KeepTogether([closing]))

    if footer:
        paint = _footer_painter(footer, getSampleStyleSheet())
        pdf.build(story, onFirstPage=paint, onLaterPages=paint)
    else:
        pdf.build(story)
    return buffer.getvalue()
