"""Branded business-document PDFs (estimates, invoices) with ReportLab.

The letterhead carries the workspace's branding, loaded at render time: logo (if set) on the
left; name, tagline, address, GSTIN, PAN, phone, email and website on the right. Letterhead
contact fields override the business details when set. The letterhead color is the accent
(title bar, table header); the letterhead footer is printed on every page. Helvetica has no
rupee glyph, so amounts print as "INR 1,23,456.00".
"""

from __future__ import annotations

import io
import logging
import re
from dataclasses import dataclass, field
from datetime import date
from xml.sax.saxutils import escape

from PIL import Image as PILImage
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_LEFT, TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import (
    HRFlowable,
    Image,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

from apps.workspaces.models import Workspace
from services.storage import get_storage_backend
from utils.money import format_inr

logger = logging.getLogger(__name__)

DEFAULT_ACCENT = "#1a56db"
COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")
PAGE_WIDTH = A4[0] - 36 * mm - 12  # inside the 18 mm margins and the frame's 6 pt padding
LOGO_MAX_WIDTH = 45 * mm
LOGO_MAX_HEIGHT = 20 * mm
# Embedded logo size: resized to fit these pixels and stored as JPEG (keeps PDFs small).
LOGO_MAX_PIXELS = (200, 80)
LOGO_JPEG_QUALITY = 85


def money(paise: int, currency: str) -> str:
    if currency == "INR":
        return format_inr(paise).replace("₹", "INR ")
    whole, frac = divmod(abs(paise), 100)
    return f"{'-' if paise < 0 else ''}{currency} {whole:,}.{frac:02d}"


def percent(bps: int) -> str:
    return f"{f'{bps / 100:.2f}'.rstrip('0').rstrip('.')}%"


def quantity_text(quantity) -> str:
    """Decimal("2.500") -> "2.5"."""
    text = f"{quantity:f}"
    return text.rstrip("0").rstrip(".") if "." in text else text


def nice_date(value: date | None) -> str:
    return value.strftime("%d %b %Y") if value else "-"


@dataclass
class PdfLine:
    description: str
    quantity: str
    unit_price_paise: int
    tax_rate_bps: int
    discount_bps: int
    line_total_paise: int


@dataclass
class PdfDocument:
    title: str  # "ESTIMATE", "TAX INVOICE", "BILL"
    workspace: Workspace
    currency: str
    meta: list[tuple[str, str]]  # (label, value) shown under the title
    party_label: str  # "Bill to", "Prepared for", "Supplier"
    party_name: str | None
    lines: list[PdfLine] = field(default_factory=list)
    totals: list[tuple[str, int]] = field(default_factory=list)  # last row is bold
    after_totals: list[tuple[str, int]] = field(default_factory=list)  # e.g. paid / balance
    sections: list[tuple[str, str]] = field(default_factory=list)  # (heading, text)


def pdf_logo_bytes(storage_key: str) -> bytes:
    """The logo as a small JPEG for PDFs: fit inside LOGO_MAX_PIXELS (aspect ratio kept),
    transparency flattened onto white, quality 85. A 1 MB PNG becomes a few KB."""
    with get_storage_backend().open(storage_key) as handle, PILImage.open(handle) as source:
        source.load()
        image = source.copy()
    image.thumbnail(LOGO_MAX_PIXELS, PILImage.Resampling.LANCZOS)
    if image.mode in ("RGBA", "LA") or (image.mode == "P" and "transparency" in image.info):
        rgba = image.convert("RGBA")
        flat = PILImage.new("RGB", rgba.size, (255, 255, 255))
        flat.paste(rgba, mask=rgba.getchannel("A"))
        image = flat
    elif image.mode != "RGB":
        image = image.convert("RGB")
    out = io.BytesIO()
    image.save(out, format="JPEG", quality=LOGO_JPEG_QUALITY, optimize=True)
    return out.getvalue()


def _logo(workspace: Workspace):
    """The (downsized) logo as a flowable scaled to fit, or None (never fails the PDF)."""
    if not workspace.logo:
        return None
    try:
        image = Image(io.BytesIO(pdf_logo_bytes(workspace.logo)))
        scale = min(LOGO_MAX_WIDTH / image.imageWidth, LOGO_MAX_HEIGHT / image.imageHeight, 1)
        image.drawWidth = image.imageWidth * scale
        image.drawHeight = image.imageHeight * scale
        image.hAlign = "LEFT"
        return image
    except Exception:  # noqa: BLE001 — a bad logo file mustn't break the document
        logger.exception("Could not embed logo for workspace %s", workspace.id)
        return None


def accent_color(workspace: Workspace) -> colors.Color:
    value = workspace.letterhead_color or ""
    return colors.HexColor(value if COLOR_RE.match(value) else DEFAULT_ACCENT)


def text_color_on(background: colors.Color) -> colors.Color:
    """White or near-black, whichever reads better on the background (any accent works)."""
    r, g, b = background.red, background.green, background.blue
    luminance = 0.2126 * r + 0.7152 * g + 0.0722 * b
    return colors.white if luminance < 0.6 else colors.HexColor("#111827")


def business_lines(workspace: Workspace) -> list[str]:
    """Escaped, display-ready lines under the business name: address, tax ids, contact.
    Each letterhead field replaces its business-detail counterpart when set."""
    if workspace.letterhead_address:
        lines = [escape(line) for line in workspace.letterhead_address.splitlines() if line]
    else:
        lines = [escape(line) for line in workspace.address_lines]
    ids = []
    if workspace.gstin:
        ids.append(f"GSTIN: {escape(workspace.gstin)}")
    if workspace.pan:
        ids.append(f"PAN: {escape(workspace.pan)}")
    if ids:
        lines.append("  ·  ".join(ids))
    contact = [
        escape(value)
        for value in (
            workspace.letterhead_phone or workspace.phone,
            workspace.letterhead_email or workspace.email,
            workspace.letterhead_website or workspace.website,
        )
        if value
    ]
    if contact:
        lines.append("  ·  ".join(contact))
    return lines


def _letterhead(workspace: Workspace, styles) -> list:
    """Logo left; name, tagline and business lines right (left-aligned with no logo)."""
    logo = _logo(workspace)
    align = TA_RIGHT if logo is not None else TA_LEFT
    name_style = ParagraphStyle(
        "lh_name",
        parent=styles["BodyText"],
        fontName="Helvetica-Bold",
        fontSize=16,
        leading=19,
        alignment=align,
    )
    tagline_style = ParagraphStyle(
        "lh_tagline",
        parent=styles["BodyText"],
        fontName="Helvetica-Oblique",
        fontSize=9.5,
        leading=12,
        textColor=colors.HexColor("#4b5563"),
        alignment=align,
    )
    lines_style = ParagraphStyle(
        "lh_lines",
        parent=styles["BodyText"],
        fontSize=8.5,
        leading=11.5,
        alignment=align,
    )
    display_name = workspace.legal_name or workspace.name
    block = [Paragraph(escape(display_name), name_style)]
    if workspace.legal_name and workspace.name and workspace.name != workspace.legal_name:
        block.append(Paragraph(escape(workspace.name), lines_style))
    if workspace.letterhead_tagline:
        block.append(Paragraph(escape(workspace.letterhead_tagline), tagline_style))
    lines = business_lines(workspace)
    if lines:
        block += [Spacer(1, 2 * mm), Paragraph("<br/>".join(lines), lines_style)]
    if logo is None:
        return block
    table = Table([[logo, block]], colWidths=[LOGO_MAX_WIDTH + 5 * mm, None])
    table.setStyle(
        TableStyle(
            [
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LEFTPADDING", (0, 0), (-1, -1), 0),
                ("RIGHTPADDING", (0, 0), (-1, -1), 0),
            ]
        )
    )
    return [table]


def _footer_painter(text: str, styles):
    """Draws the letterhead footer, centered under a thin line, on every page."""
    style = ParagraphStyle(
        "lh_footer",
        parent=styles["BodyText"],
        fontSize=8.5,
        leading=11,
        alignment=TA_CENTER,
        textColor=colors.HexColor("#4b5563"),
    )

    def paint(canvas, pdf):
        paragraph = Paragraph(escape(text), style)
        left, width = pdf.leftMargin + 6, pdf.width - 12  # the frame's padding
        _, height = paragraph.wrap(width, 20 * mm)
        y = 10 * mm
        canvas.saveState()
        canvas.setStrokeColor(colors.HexColor("#cbd5e1"))
        canvas.setLineWidth(0.5)
        canvas.line(left, y + height + 2.5 * mm, left + width, y + height + 2.5 * mm)
        paragraph.drawOn(canvas, left, y)
        canvas.restoreState()

    return paint


def render(doc: PdfDocument) -> bytes:
    styles = getSampleStyleSheet()
    body = styles["BodyText"]
    small = ParagraphStyle("small", parent=body, fontSize=8.5, leading=11, textColor=colors.grey)
    right = ParagraphStyle("right", parent=body, alignment=TA_RIGHT)
    ws, cur = doc.workspace, doc.currency
    accent = accent_color(ws)
    on_accent = text_color_on(accent)
    footer = (ws.letterhead_footer or "").strip()

    buffer = io.BytesIO()
    pdf = SimpleDocTemplate(
        buffer,
        pagesize=A4,
        leftMargin=18 * mm,
        rightMargin=18 * mm,
        topMargin=16 * mm,
        bottomMargin=(30 if footer else 16) * mm,
        title=f"{doc.title.title()} {doc.meta[0][1] if doc.meta else ''}".strip(),
        author=ws.legal_name or ws.name,
    )

    story = _letterhead(ws, styles)
    story += [
        Spacer(1, 4 * mm),
        HRFlowable(width="100%", thickness=1.2, color=accent, spaceAfter=5 * mm),
    ]

    # Title bar: the document label ("TAX INVOICE") and its number on the accent color.
    bar_title = ParagraphStyle(
        "bar_title",
        parent=body,
        fontName="Helvetica-Bold",
        fontSize=15,
        leading=18,
        textColor=on_accent,
    )
    bar_right = ParagraphStyle("bar_right", parent=bar_title, fontSize=11, alignment=TA_RIGHT)
    number = doc.meta[0][1] if doc.meta else ""
    bar = Table(
        [[Paragraph(escape(doc.title), bar_title), Paragraph(escape(number), bar_right)]],
        colWidths=[PAGE_WIDTH * 0.6, PAGE_WIDTH * 0.4],
    )
    bar.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, -1), accent),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("TOPPADDING", (0, 0), (-1, -1), 6),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 7),
                ("LEFTPADDING", (0, 0), (-1, -1), 8),
                ("RIGHTPADDING", (0, 0), (-1, -1), 8),
            ]
        )
    )
    story += [bar, Spacer(1, 5 * mm)]

    # Party (left) and the document's details (right).
    party = []
    if doc.party_name:
        party = [
            Paragraph(f"<b>{escape(doc.party_label)}</b>", small),
            Paragraph(escape(doc.party_name), body),
        ]
    # The number is in the title bar; the rest (dates) goes here.
    meta = "<br/>".join(f"<b>{escape(label)}</b> {escape(value)}" for label, value in doc.meta[1:])
    details = Table([[party, Paragraph(meta, right)]], colWidths=[PAGE_WIDTH * 0.55, None])
    details.setStyle(
        TableStyle(
            [
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LEFTPADDING", (0, 0), (-1, -1), 0),
                ("RIGHTPADDING", (0, 0), (-1, -1), 0),
            ]
        )
    )
    story += [details, Spacer(1, 6 * mm)]

    rows = [["#", "Description", "Qty", "Unit price", "GST", "Disc.", "Amount"]]
    for number, line in enumerate(doc.lines, 1):
        rows.append(
            [
                str(number),
                Paragraph(escape(line.description), body),
                line.quantity,
                money(line.unit_price_paise, cur),
                percent(line.tax_rate_bps),
                percent(line.discount_bps) if line.discount_bps else "-",
                money(line.line_total_paise, cur),
            ]
        )
    table = Table(
        rows,
        colWidths=[8 * mm, PAGE_WIDTH - 112 * mm, 14 * mm, 28 * mm, 14 * mm, 14 * mm, 34 * mm],
        repeatRows=1,
    )
    table.setStyle(
        TableStyle(
            [
                ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                ("FONTSIZE", (0, 0), (-1, -1), 9),
                ("BACKGROUND", (0, 0), (-1, 0), accent),
                ("TEXTCOLOR", (0, 0), (-1, 0), on_accent),
                ("LINEBELOW", (0, 0), (-1, -1), 0.25, colors.HexColor("#cbd5e1")),
                ("ALIGN", (2, 0), (-1, -1), "RIGHT"),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ]
        )
    )
    story += [table, Spacer(1, 5 * mm)]

    total_rows = [[label, money(value, cur)] for label, value in doc.totals]
    total_rows += [[label, money(value, cur)] for label, value in doc.after_totals]
    if total_rows:
        totals = Table(total_rows, colWidths=[40 * mm, 40 * mm], hAlign="RIGHT")
        last_total = len(doc.totals) - 1
        totals.setStyle(
            TableStyle(
                [
                    ("ALIGN", (0, 0), (-1, -1), "RIGHT"),
                    ("FONTNAME", (0, last_total), (-1, last_total), "Helvetica-Bold"),
                    ("LINEABOVE", (0, last_total), (-1, last_total), 0.75, colors.black),
                ]
            )
        )
        story += [totals, Spacer(1, 8 * mm)]

    for heading, text in doc.sections:
        if text:
            story += [
                Paragraph(f"<b>{escape(heading)}</b>", body),
                Paragraph(escape(text).replace("\n", "<br/>"), body),
                Spacer(1, 4 * mm),
            ]

    if footer:
        paint = _footer_painter(footer, styles)
        pdf.build(story, onFirstPage=paint, onLaterPages=paint)
    else:
        pdf.build(story)
    return buffer.getvalue()
