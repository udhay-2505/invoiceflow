"""Reading and writing the .xlsx files of the Excel imports (parties, invoices).

The reader matches columns by header text, not position, so users may reorder or drop
optional columns: a header matches a column when, lowercased and stripped of "*", text in
brackets ("(₹)", "(DD-MM-YYYY)") and punctuation, it equals the column's name or an alias.
Cells come back as stripped strings ("" when empty), except dates, which stay `date`
objects; numbers lose a spurious ".0" (a phone typed as 9876543210 reads "9876543210"),
and a percent-formatted number reads "18%". Fully empty rows are ignored. At most
MAX_ROWS data rows; a row equal to the template's sample row is reported, not imported.

An .xlsx is a zip: a few MB can unpack to gigabytes (a "zip bomb"). The archive's listed
sizes are checked before openpyxl opens it (MAX_UNPACKED_BYTES, MAX_ZIP_ENTRIES).
"""

from __future__ import annotations

import io
import re
import zipfile
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation
from rest_framework.exceptions import ValidationError

MAX_ROWS = 1000
MAX_BYTES = 5 * 1024 * 1024
MAX_UNPACKED_BYTES = 50 * 1024 * 1024  # 1000 rows unpack to well under 1 MB
MAX_ZIP_ENTRIES = 500
XLSX_CONTENT_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"

_BRACKETS_RE = re.compile(r"\([^)]*\)|\[[^\]]*\]")
_NON_WORD_RE = re.compile(r"[^a-z0-9%]+")


@dataclass(frozen=True)
class Column:
    key: str
    header: str  # as written in the template, e.g. "Name*" or "Unit Price (₹)*"
    aliases: tuple[str, ...] = ()
    required: bool = False  # the column must be present (cells are checked by the importer)
    choices: tuple[str, ...] = ()  # offered as a dropdown in the template
    text: bool = False  # format the template column as text (GSTINs, phones, pincodes)
    width: int = 16
    note: str = ""  # for the Instructions sheet


@dataclass
class Row:
    number: int  # the spreadsheet row number, for messages ("Row 5")
    values: dict[str, object] = field(default_factory=dict)

    def get(self, key: str) -> str:
        value = self.values.get(key, "")
        return value if isinstance(value, str) else str(value)


def file_error(message: str) -> ValidationError:
    return ValidationError({"file": [message]})


def normalise_header(text: str) -> str:
    text = _BRACKETS_RE.sub(" ", str(text).lower().replace("*", " "))
    return " ".join(_NON_WORD_RE.sub(" ", text).split())


def _cell_value(cell) -> object:
    value = cell.value
    if value is None:
        return ""
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, bool):
        return "TRUE" if value else "FALSE"
    if isinstance(value, int | float):
        number = Decimal(str(value))
        if "%" in (getattr(cell, "number_format", "") or ""):
            return f"{(number * 100).normalize():f}%"
        if number == number.to_integral_value():
            return str(int(number))
        return f"{number.normalize():f}"
    lines = (" ".join(line.split()) for line in str(value).strip().splitlines())
    return "\n".join(line for line in lines if line)


class _Value:
    """A stand-in cell, to normalise sample values the way cells are read."""

    number_format = "General"

    def __init__(self, value):
        self.value = value


def check_unpacked_size(content: io.BytesIO) -> None:
    """422 unless `content` is a zip whose entries unpack to a sane size."""
    try:
        with zipfile.ZipFile(content) as archive:
            entries = archive.infolist()
    except (zipfile.BadZipFile, OSError, ValueError) as exc:
        raise file_error("This file can't be read as an .xlsx workbook.") from exc
    finally:
        content.seek(0)
    if len(entries) > MAX_ZIP_ENTRIES or sum(e.file_size for e in entries) > MAX_UNPACKED_BYTES:
        raise file_error("This workbook is too large to import. Use the template.")


def read_rows(upload, columns: list[Column], sample: dict[str, object] | None = None):
    """Parse an uploaded .xlsx. Returns (rows, sample_rows): the data rows, and the numbers of
    rows identical to the template's sample (left out of `rows`). Raises a 422 for a file
    that isn't a readable .xlsx, lacks a required column, or has more than MAX_ROWS rows."""
    if upload is None:
        raise file_error("Choose an .xlsx file to upload.")
    if getattr(upload, "size", 0) > MAX_BYTES:
        raise file_error("The file is larger than 5 MB.")
    name = (getattr(upload, "name", "") or "").lower()
    if name and not name.endswith((".xlsx", ".xlsm")):
        raise file_error("Upload an Excel .xlsx file (use the template).")
    content = io.BytesIO(upload.read())
    check_unpacked_size(content)
    try:
        workbook = load_workbook(content, read_only=True, data_only=True)
    except Exception as exc:  # openpyxl raises many types for a bad file
        raise file_error("This file can't be read as an .xlsx workbook.") from exc
    try:
        sheet = workbook.worksheets[0]
        rows_iter = sheet.iter_rows()
        header = next(rows_iter, None)
        if header is None:
            raise file_error("The sheet is empty: keep the header row from the template.")

        names = {normalise_header(c.header): c.key for c in columns}
        names.update({normalise_header(a): c.key for c in columns for a in c.aliases})
        positions: dict[str, int] = {}
        for index, cell in enumerate(header):
            key = names.get(normalise_header(cell.value or ""))
            if key and key not in positions:
                positions[key] = index
        missing = [c.header.rstrip("*") for c in columns if c.required and c.key not in positions]
        if missing:
            raise file_error(
                f"Missing column{'s' if len(missing) > 1 else ''}: {', '.join(missing)}. "
                "Use the header row from the template."
            )

        expected = {key: _cell_value(_Value(v)) for key, v in (sample or {}).items()}
        rows: list[Row] = []
        sample_rows: list[int] = []
        for number, cells in enumerate(rows_iter, start=2):
            values = {
                key: _cell_value(cells[index]) if index < len(cells) else ""
                for key, index in positions.items()
            }
            if not any(value != "" for value in values.values()):
                continue
            if expected and all(values.get(key, "") == value for key, value in expected.items()):
                sample_rows.append(number)
                continue
            if len(rows) == MAX_ROWS:
                raise file_error(
                    f"Too many rows: at most {MAX_ROWS} per import. Split the file and import "
                    "each part."
                )
            rows.append(Row(number=number, values=values))
    finally:
        workbook.close()
    if not rows:
        raise file_error("No rows to import: add your data below the header row.")
    return rows, sample_rows


def build_template(
    columns: list[Column], sample: dict[str, object], title: str, instructions: list[str]
) -> bytes:
    """A workbook with the header row, one sample row, dropdowns for choice columns, and an
    Instructions sheet."""
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = title
    sheet.append([c.header for c in columns])
    sheet.append([sample.get(c.key, "") for c in columns])
    header_fill = PatternFill("solid", fgColor="1A56DB")
    for index, column in enumerate(columns, start=1):
        letter = get_column_letter(index)
        cell = sheet.cell(row=1, column=index)
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = header_fill
        cell.alignment = Alignment(vertical="center")
        sheet.column_dimensions[letter].width = column.width
        if column.text:
            for row in range(2, MAX_ROWS + 2):
                sheet.cell(row=row, column=index).number_format = "@"
        if column.choices:
            rule = DataValidation(
                type="list",
                formula1='"' + ",".join(column.choices) + '"',
                allow_blank=True,
                showErrorMessage=False,
            )
            rule.add(f"{letter}2:{letter}{MAX_ROWS + 1}")
            sheet.add_data_validation(rule)
    sheet.freeze_panes = "A2"

    notes = workbook.create_sheet("Instructions")
    notes.column_dimensions["A"].width = 28
    notes.column_dimensions["B"].width = 90
    notes.append(["How to use this template"])
    notes["A1"].font = Font(bold=True, size=13)
    for line in instructions:
        notes.append([line])
    notes.append([])
    notes.append(["Column", "What to enter"])
    for cell in notes[notes.max_row]:
        cell.font = Font(bold=True)
    for column in columns:
        notes.append([column.header, column.note])

    out = io.BytesIO()
    workbook.save(out)
    return out.getvalue()


def parse_decisions(raw) -> dict[str, str]:
    """The confirm step's choices for duplicates: JSON {"<key>": "skip" | "update"}."""
    import json

    if raw in (None, ""):
        return {}
    try:
        data = json.loads(raw) if isinstance(raw, str) else raw
    except ValueError as exc:
        raise ValidationError({"decisions": ["Must be a JSON object."]}) from exc
    if not isinstance(data, dict) or any(v not in ("skip", "update") for v in data.values()):
        raise ValidationError({"decisions": ['Map each row to "skip" or "update".']})
    return {str(key): value for key, value in data.items()}


def xlsx_response(content: bytes, filename: str):
    from django.http import HttpResponse

    response = HttpResponse(content, content_type=XLSX_CONTENT_TYPE)
    response["Content-Disposition"] = f'attachment; filename="{filename}"'
    return response


def parse_date(value: object) -> date:
    """A date cell, or text as DD-MM-YYYY / YYYY-MM-DD (also with / or . separators)."""
    if isinstance(value, date):
        return value
    text = str(value).strip()
    for pattern in ("%d-%m-%Y", "%Y-%m-%d", "%d/%m/%Y", "%Y/%m/%d", "%d.%m.%Y"):
        try:
            return datetime.strptime(text, pattern).date()
        except ValueError:
            continue
    raise ValueError(f'"{text}" isn\'t a date: use DD-MM-YYYY, e.g. 24-07-2026.')
