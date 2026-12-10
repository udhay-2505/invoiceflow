"""Branded business-document PDFs (estimates, invoices) with ReportLab.

The header carries the workspace's branding, loaded at render time: logo (if set), name,
legal name, address, GSTIN, PAN, phone, email and website. Helvetica has no rupee glyph,
so amounts print as "INR 1,23,456.00".
"""

from __future__ import annotations

import io
import logging
from dataclasses import dataclass, field
from datetime import date
from xml.sax.saxutils import escape

from PIL import Image as PILImage
from reportlab.lib import colors
from reportlab.lib.enums import TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Image, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from apps.workspaces.models import Workspace
from services.storage import get_storage_backend
from utils.money import format_inr

logger = logging.getLogger(__name__)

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


def business_lines(workspace: Workspace) -> list[str]:
    """Escaped, display-ready lines describing the business."""
    lines = []
    display_name = workspace.legal_name or workspace.name
    lines.append(f"<b>{escape(display_name)}</b>")
    if workspace.legal_name and workspace.name and workspace.name != workspace.legal_name:
        lines.append(escape(workspace.name))
    lines += [escape(line) for line in workspace.address_lines]
    ids = []
    if workspace.gstin:
        ids.append(f"GSTIN: {escape(workspace.gstin)}")
    if workspace.pan:
        ids.append(f"PAN: {escape(workspace.pan)}")
    if ids:
        lines.append("  ·  ".join(ids))
    contact = [escape(v) for v in (workspace.phone, workspace.email, workspace.website) if v]
    if contact:
        lines.append("  ·  ".join(contact))
    return lines


def render(doc: PdfDocument) -> bytes:
    styles = getSampleStyleSheet()
    body = styles["BodyText"]
    small = ParagraphStyle("small", parent=body, fontSize=8.5, leading=11, textColor=colors.grey)
    business = ParagraphStyle("business", parent=body, fontSize=9, leading=12)
    right = ParagraphStyle("right", parent=body, alignment=TA_RIGHT)
    title = ParagraphStyle("title", parent=styles["Title"], alignment=TA_RIGHT, fontSize=22)
    ws, cur = doc.workspace, doc.currency

    buffer = io.BytesIO()
    pdf = SimpleDocTemplate(
        buffer,
        pagesize=A4,
        leftMargin=18 * mm,
        rightMargin=18 * mm,
        topMargin=16 * mm,
        bottomMargin=16 * mm,
        title=f"{doc.title.title()} {doc.meta[0][1] if doc.meta else ''}".strip(),
        author=ws.legal_name or ws.name,
    )

    left = []
    logo = _logo(ws)
    if logo is not None:
        left += [logo, Spacer(1, 3 * mm)]
    left.append(Paragraph("<br/>".join(business_lines(ws)), business))
    meta = "<br/>".join(f"<b>{escape(label)}</b> {escape(value)}" for label, value in doc.meta)
    header = Table(
        [[left, [Paragraph(escape(doc.title), title), Paragraph(meta, right)]]],
        colWidths=[100 * mm, 74 * mm],
    )
    header.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP")]))
    story = [header, Spacer(1, 8 * mm)]

    if doc.party_name:
        story += [
            Paragraph(f"<b>{escape(doc.party_label)}</b>", small),
            Paragraph(escape(doc.party_name), body),
            Spacer(1, 6 * mm),
        ]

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
        colWidths=[8 * mm, 62 * mm, 14 * mm, 28 * mm, 14 * mm, 14 * mm, 34 * mm],
        repeatRows=1,
    )
    table.setStyle(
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

    pdf.build(story)
    return buffer.getvalue()
