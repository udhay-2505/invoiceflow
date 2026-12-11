"""Expense receipts (stored via StorageBackend) and the summary for the dashboard."""

from __future__ import annotations

from datetime import date, timedelta

from django.core.files.uploadedfile import UploadedFile
from django.db import transaction
from django.db.models import Count, Sum
from django.db.models.functions import Coalesce

from apps.documents.services import UploadRejected, clean_filename, validate_upload
from apps.expenses.models import CATEGORY_LABELS, Expense, ExpenseReceipt
from apps.invoices.services import delete_stored_files, workspace_today
from apps.workspaces.models import Workspace
from services.storage import get_storage_backend

__all__ = ["UploadRejected", "add_receipt", "delete_expense", "delete_receipt", "summary"]

TOP_VENDORS = 5


def add_receipt(*, expense: Expense, file: UploadedFile, user) -> ExpenseReceipt:
    """Validate (10 MB, sniffed PDF/JPEG/PNG/WebP), store, and record a receipt."""
    mime_type = validate_upload(file)  # raises UploadRejected
    storage = get_storage_backend()
    key = storage.save(file, file.name, mime_type, workspace_id=str(expense.workspace_id))
    try:
        return ExpenseReceipt.objects.create(
            expense=expense,
            workspace_id=expense.workspace_id,
            file_name=clean_filename(file.name),
            file_size=file.size,
            mime_type=mime_type,
            storage_path=key,
            uploaded_by=user,
        )
    except Exception:
        storage.delete(key)  # don't leave an orphan file behind
        raise


def delete_receipt(receipt: ExpenseReceipt) -> None:
    """Delete the row, then (after commit) its file."""
    key = receipt.storage_path
    receipt.delete()
    transaction.on_commit(lambda: delete_stored_files([key]))


def delete_expense(expense: Expense) -> int:
    """Delete the expense and its receipts; files are removed after commit. Returns how
    many receipt files were removed."""
    keys = list(expense.receipts.values_list("storage_path", flat=True))
    expense.delete()  # receipts cascade
    transaction.on_commit(lambda: delete_stored_files(keys))
    return len(keys)


def month_bounds(day: date) -> tuple[date, date]:
    start = day.replace(day=1)
    next_start = (start + timedelta(days=32)).replace(day=1)
    return start, next_start - timedelta(days=1)


def _total(qs) -> int:
    return int(qs.aggregate(t=Coalesce(Sum("total_paise"), 0))["t"])


def summary(workspace: Workspace, date_from: date | None, date_to: date | None) -> dict:
    """This/last calendar month totals (workspace timezone) plus, for date_from..date_to
    (default: this month), totals by category and the top vendors. Integer paise."""
    today = workspace_today(workspace)
    this_start, this_end = month_bounds(today)
    last_start, last_end = month_bounds(this_start - timedelta(days=1))
    base = Expense.objects.filter(workspace=workspace)

    period_from = date_from or this_start
    period_to = date_to or this_end
    period = base.filter(date__gte=period_from, date__lte=period_to)
    by_category = [
        {
            "category": row["category"],
            "label": CATEGORY_LABELS.get(row["category"], row["category"]),
            "total_paise": int(row["total"]),
            "count": row["count"],
        }
        for row in period.values("category")
        .annotate(total=Sum("total_paise"), count=Count("id"))
        .order_by("-total", "category")
    ]
    top_vendors = [
        {"vendor_name": row["vendor_name"], "total_paise": int(row["total"]), "count": row["count"]}
        for row in period.exclude(vendor_name="")
        .values("vendor_name")
        .annotate(total=Sum("total_paise"), count=Count("id"))
        .order_by("-total", "vendor_name")[:TOP_VENDORS]
    ]
    return {
        "date_from": period_from,
        "date_to": period_to,
        "period_total_paise": _total(period),
        "period_count": period.count(),
        "total_this_month_paise": _total(base.filter(date__gte=this_start, date__lte=this_end)),
        "total_last_month_paise": _total(base.filter(date__gte=last_start, date__lte=last_end)),
        "by_category": by_category,
        "top_vendors": top_vendors,
    }
