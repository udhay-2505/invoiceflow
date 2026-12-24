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
    # GST layout only (PdfDocument.gst_split): code and the derived split of the tax.
    hsn_sac_code: str = ""
    tax_type: str = "igst"
    cgst_rate: str = "0"
    sgst_rate: str = "0"
    igst_rate: str = "0"
    cgst_paise: int = 0
    sgst_paise: int = 0
    igst_paise: int = 0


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
    # Line table with HSN/SAC and CGST/SGST/IGST columns instead of one "GST" column.
    gst_split: bool = False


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

    def paint(canvas, pdf):  # noqa: ARG001 - reportlab's onPage signature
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


# --- Shared by every invoice layout (standard here, shipping in apps/invoices/shipping_pdf.py),
# so both carry the same Invoice settings branding: header, accent color and footer.


def letterhead_header(workspace: Workspace, styles) -> list:
    """The letterhead (logo, name, tagline, address, GSTIN/PAN, phone, email, website) and the
    accent-colored rule under it."""
    return [
        *_letterhead(workspace, styles),
        Spacer(1, 4 * mm),
        HRFlowable(width="100%", thickness=1.2, color=accent_color(workspace), spaceAfter=5 * mm),
    ]


def title_bar(workspace: Workspace, title: str, number: str) -> Table:
    """The document label ("TAX INVOICE") and its number, on the accent color."""
    accent = accent_color(workspace)
    bar_title = ParagraphStyle(
        "bar_title",
        fontName="Helvetica-Bold",
        fontSize=15,
        leading=18,
        textColor=text_color_on(accent),
    )
    bar_right = ParagraphStyle("bar_right", parent=bar_title, fontSize=11, alignment=TA_RIGHT)
    bar = Table(
        [[Paragraph(escape(title), bar_title), Paragraph(escape(number), bar_right)]],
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
    return bar


def footer_space(workspace: Workspace, without: float) -> float:
    """Bottom margin: room for the letterhead footer when there is one."""
    return 30 * mm if (workspace.letterhead_footer or "").strip() else without


def build_with_footer(pdf: SimpleDocTemplate, story: list, workspace: Workspace, styles) -> None:
    """Build the PDF, drawing the letterhead footer (if any) on every page."""
    footer = (workspace.letterhead_footer or "").strip()
    if footer:
        paint = _footer_painter(footer, styles)
        pdf.build(story, onFirstPage=paint, onLaterPages=paint)
    else:
        pdf.build(story)


def _line_rows(doc: PdfDocument, body) -> list:
    """The classic line table: one GST % column."""
    cur = doc.currency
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
    return rows


def plain_money(paise: int) -> str:
    """12,34,567.89 without the currency (the header names it), for narrow GST columns."""
    return money(paise, "INR").removeprefix("INR ")


def _gst_line_rows(doc: PdfDocument, body) -> tuple[list, list, float, int]:
    """Line table for GST invoices. Columns appear only when some line needs them:
    HSN/SAC (a line has a code), Disc. (a line has a discount), CGST/SGST (a line is
    intra-state), IGST (a line is inter-state). A levy that doesn't apply to a line shows
    "-". Headers wrap onto two lines; when both levies appear (rare: one invoice is usually
    either intra- or inter-state) columns and font shrink so the description stays legible.
    """
    lines = doc.lines
    cur = doc.currency
    has_hsn = any(line.hsn_sac_code for line in lines)
    has_discount = any(line.discount_bps for line in lines)
    has_split = any(line.tax_type == "cgst_sgst" for line in lines)
    has_igst = any(line.tax_type == "igst" for line in lines)
    compact = has_split and has_igst
    # Widths in mm: (normal, compact).
    w = {
        "#": (6, 5),
        "hsn": (15, 13),
        "qty": (9, 8),
        "rate": (19, 17),
        "disc": (10, 8),
        "pct": (10, 8),
        "amt": (18, 16),
        "amount": (21, 19),
    }

    def width(key: str) -> float:
        return w[key][1 if compact else 0] * mm

    font_size = 7 if compact else 8.5
    body = ParagraphStyle("gst_body", parent=body, fontSize=font_size, leading=font_size + 2)
    fmt = plain_money if cur == "INR" else (lambda paise: money(paise, cur))
    unit = "\n(INR)" if cur == "INR" else ""

    def levy_cell(attr: str, kind: str):
        def cell(line, n):
            levy = attr.split("_")[0]
            applies = line.tax_type == ("igst" if levy == "igst" else "cgst_sgst")
            if not applies:
                return "-"
            value = getattr(line, attr)
            return f"{value}%" if kind == "pct" else fmt(value)

        return cell

    # (header, width, cell(line, number)); the description takes the remaining width.
    columns = [
        ("#", width("#"), lambda line, n: str(n)),
        ("Description", None, lambda line, n: Paragraph(escape(line.description), body)),
    ]
    if has_hsn:
        columns.append(("HSN/SAC", width("hsn"), lambda line, n: line.hsn_sac_code or "-"))
    columns.append(("Qty", width("qty"), lambda line, n: line.quantity))
    columns.append((f"Rate{unit}", width("rate"), lambda line, n: fmt(line.unit_price_paise)))
    if has_discount:
        columns.append(
            (
                "Disc.",
                width("disc"),
                lambda line, n: percent(line.discount_bps) if line.discount_bps else "-",
            )
        )
    for levy, enabled in (("cgst", has_split), ("sgst", has_split), ("igst", has_igst)):
        if enabled:
            upper = levy.upper()
            columns.append((f"{upper}\n%", width("pct"), levy_cell(f"{levy}_rate", "pct")))
            columns.append((f"{upper}\nAmt", width("amt"), levy_cell(f"{levy}_paise", "amt")))
    columns.append((f"Amount{unit}", width("amount"), lambda line, n: fmt(line.line_total_paise)))

    fixed = sum(col_width for _, col_width, _ in columns if col_width)
    widths = [col_width or PAGE_WIDTH - fixed for _, col_width, _ in columns]
    rows = [[header for header, _, _ in columns]]
    for number, line in enumerate(lines, 1):
        rows.append([cell(line, number) for _, _, cell in columns])
    # Right-align from Qty on (the HSN/SAC code stays left-aligned with the description).
    return rows, widths, font_size, 3 if has_hsn else 2


def render(doc: PdfDocument) -> bytes:
    styles = getSampleStyleSheet()
    body = styles["BodyText"]
    small = ParagraphStyle("small", parent=body, fontSize=8.5, leading=11, textColor=colors.grey)
    right = ParagraphStyle("right", parent=body, alignment=TA_RIGHT)
    ws, cur = doc.workspace, doc.currency
    accent = accent_color(ws)
    on_accent = text_color_on(accent)

    buffer = io.BytesIO()
    pdf = SimpleDocTemplate(
        buffer,
        pagesize=A4,
        leftMargin=18 * mm,
        rightMargin=18 * mm,
        topMargin=16 * mm,
        bottomMargin=footer_space(ws, 16 * mm),
        title=f"{doc.title.title()} {doc.meta[0][1] if doc.meta else ''}".strip(),
        author=ws.legal_name or ws.name,
    )

    story = letterhead_header(ws, styles)
    number = doc.meta[0][1] if doc.meta else ""
    story += [title_bar(ws, doc.title, number), Spacer(1, 5 * mm)]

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

    if doc.gst_split:
        rows, widths, font_size, numeric_from = _gst_line_rows(doc, body)
    else:
        rows, widths, font_size, numeric_from = _line_rows(doc, body), None, 9, 2
    table = Table(
        rows,
        colWidths=widths
        or [8 * mm, PAGE_WIDTH - 112 * mm, 14 * mm, 28 * mm, 14 * mm, 14 * mm, 34 * mm],
        repeatRows=1,
    )
    table.setStyle(
        TableStyle(
            [
                ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                ("FONTSIZE", (0, 0), (-1, -1), font_size),
                ("BACKGROUND", (0, 0), (-1, 0), accent),
                ("TEXTCOLOR", (0, 0), (-1, 0), on_accent),
                ("LINEBELOW", (0, 0), (-1, -1), 0.25, colors.HexColor("#cbd5e1")),
                ("ALIGN", (numeric_from, 0), (-1, -1), "RIGHT"),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ]
        )
    )
    if doc.gst_split:  # more columns: tighter cell padding
        table.setStyle(
            TableStyle(
                [
                    ("LEFTPADDING", (0, 0), (-1, -1), 3),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 3),
                    ("VALIGN", (0, 0), (-1, 0), "BOTTOM"),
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

    build_with_footer(pdf, story, ws, styles)
    return buffer.getvalue()
