"""CSV and PDF rendering of a ReportDocument (services/report_pdf.py).

CSV amounts are human-readable ("₹1,23,456.00"); the file starts with a UTF-8 BOM so Excel
shows the ₹ sign, and user-entered text is guarded against formula injection.
"""

from __future__ import annotations

import csv
import io
from datetime import date

from django.http import HttpResponse

from apps.export.services import BOM, safe_text
from apps.workspaces.models import Workspace
from services.report_pdf import Cell, Money, ReportDocument, ReportPdf
from utils.money import format_inr


def csv_cell(value: Cell) -> str:
    if value is None:
        return ""
    if isinstance(value, Money):
        return format_inr(value.paise)
    if isinstance(value, float):
        return f"{value:.1f}"
    if isinstance(value, int):
        return str(value)
    return safe_text(value)


def render_csv(document: ReportDocument, workspace: Workspace) -> str:
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(["Report", safe_text(document.title)])
    writer.writerow(["Workspace", safe_text(workspace.legal_name or workspace.name)])
    writer.writerow(["Period", document.period_label])
    if document.summary:
        writer.writerow([])
        writer.writerow(["Summary", "Value"])
        for label, value in document.summary:
            writer.writerow([label, csv_cell(value)])
    for table in document.tables:
        writer.writerow([])
        writer.writerow([table.heading])
        writer.writerow(table.columns)
        for row in table.rows:
            writer.writerow([csv_cell(value) for value in row])
    for note in document.notes:
        writer.writerow([])
        writer.writerow([note])
    return BOM + out.getvalue()


def _attachment(content, content_type: str, filename: str) -> HttpResponse:
    response = HttpResponse(content, content_type=content_type)
    response["Content-Disposition"] = f'attachment; filename="{filename}"'
    response["Cache-Control"] = "private, no-store"
    response["X-Content-Type-Options"] = "nosniff"
    return response


def csv_response(document: ReportDocument, workspace: Workspace, filename: str) -> HttpResponse:
    return _attachment(
        render_csv(document, workspace).encode("utf-8"), "text/csv; charset=utf-8", filename
    )


def pdf_response(
    document: ReportDocument, workspace: Workspace, filename: str, generated_on: date
) -> HttpResponse:
    content = ReportPdf(workspace, generated_on).render(document)
    return _attachment(content, "application/pdf", filename)
