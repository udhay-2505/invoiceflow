"""Expense endpoints (Phase 16). Workspace-scoped; members read only (global role check).

GET    /api/expenses/                       list (20/page); filters: category, payment_method,
                                            date_from, date_to, is_billable, party_id, search;
                                            ordering: -date (default), date, -total, total
POST   /api/expenses/                       create (total = amount + tax, server-side)
GET    /api/expenses/{id}/                  detail incl. receipts
PATCH  /api/expenses/{id}/                  partial update (total recomputed)
DELETE /api/expenses/{id}/                  delete + its receipt files
POST   /api/expenses/{id}/receipts/         upload a receipt (multipart "file"; 10 MB;
                                            PDF/JPEG/PNG/WebP, checked from the file bytes)
DELETE /api/expenses/{id}/receipts/{rid}/   delete a receipt (row + file)
GET    /api/expenses/{id}/receipts/{rid}/download/   the file (?inline=1 to view)
GET    /api/expenses/summary/               month totals, by category, top vendors

Money is sent and received as decimal strings (amount, tax, total); stored as paise.
"""

from __future__ import annotations

import uuid
from datetime import date

from django.db.models import Count, Q, Sum
from django.db.models.functions import Coalesce
from django.http import FileResponse
from rest_framework import status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import ValidationError
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.request import Request
from rest_framework.response import Response

from apps.expenses import services
from apps.expenses.models import EXPENSE_CATEGORIES, PAYMENT_METHODS, Expense, ExpenseReceipt
from apps.expenses.serializers import ExpenseDetailSerializer, ExpenseSerializer, ReceiptSerializer
from apps.workspaces.audit import diff, log_action
from apps.workspaces.mixins import (
    WorkspaceContextMixin,
    WorkspaceScopeMixin,
    get_in_workspace_or_403,
)
from invoiceflow.utils.exceptions import StoredFileMissing
from invoiceflow.utils.fields import paise_to_str
from invoiceflow.utils.pagination import StandardPagination
from invoiceflow.utils.views import EnvelopeMixin
from services.storage import get_storage_backend

ORDERINGS = {
    "-date": ("-date", "-created_at"),
    "date": ("date", "created_at"),
    "-total": ("-total_paise", "-date"),
    "total": ("total_paise", "-date"),
    # the spec's names, accepted too
    "-total_paise": ("-total_paise", "-date"),
    "total_paise": ("total_paise", "-date"),
}
CATEGORY_VALUES = {c for c, _ in EXPENSE_CATEGORIES}
METHOD_VALUES = {m for m, _ in PAYMENT_METHODS}


def parse_date(params, name: str) -> date | None:
    raw = params.get(name, "").strip()
    if not raw:
        return None
    try:
        return date.fromisoformat(raw)
    except ValueError:
        raise ValidationError({name: ["Use the format YYYY-MM-DD."]}) from None


def snapshot(expense: Expense) -> dict:
    """Audited fields (no file contents, ever)."""
    return {
        "title": expense.title,
        "category": expense.category,
        "amount": paise_to_str(expense.amount_paise),
        "tax": paise_to_str(expense.tax_paise),
        "total": paise_to_str(expense.total_paise),
        "date": expense.date,
        "payment_method": expense.payment_method,
        "vendor_name": expense.vendor_name,
        "vendor_gstin": expense.vendor_gstin,
        "reference_number": expense.reference_number,
        "is_billable": expense.is_billable,
        "party_id": expense.party_id,
    }


class ExpenseViewSet(
    EnvelopeMixin, WorkspaceScopeMixin, WorkspaceContextMixin, viewsets.ModelViewSet
):
    queryset = Expense.objects.all()
    pagination_class = StandardPagination
    http_method_names = ["get", "post", "patch", "delete", "head", "options"]
    parser_classes = [JSONParser, MultiPartParser, FormParser]

    def get_serializer_class(self):
        return ExpenseSerializer if self.action == "list" else ExpenseDetailSerializer

    def get_queryset(self):
        qs = (
            super()
            .get_queryset()
            .select_related("party", "created_by")
            .annotate(receipt_total=Count("receipts"))
        )
        if self.action != "list":
            return qs.prefetch_related("receipts__uploaded_by")
        params = self.request.query_params
        category = params.get("category", "").strip()
        if category:
            if category not in CATEGORY_VALUES:
                raise ValidationError({"category": ["Unknown category."]})
            qs = qs.filter(category=category)
        method = params.get("payment_method", "").strip()
        if method:
            if method not in METHOD_VALUES:
                raise ValidationError({"payment_method": ["Unknown payment method."]})
            qs = qs.filter(payment_method=method)
        date_from, date_to = parse_date(params, "date_from"), parse_date(params, "date_to")
        if date_from and date_to and date_from > date_to:
            raise ValidationError({"date_to": ["Must be on or after date_from."]})
        if date_from:
            qs = qs.filter(date__gte=date_from)
        if date_to:
            qs = qs.filter(date__lte=date_to)
        billable = params.get("is_billable", "").strip().lower()
        if billable:
            if billable not in {"true", "false", "1", "0"}:
                raise ValidationError({"is_billable": ["Must be true or false."]})
            qs = qs.filter(is_billable=billable in {"true", "1"})
        party_id = params.get("party_id", "").strip()
        if party_id:
            try:
                qs = qs.filter(party_id=uuid.UUID(party_id))
            except ValueError:
                raise ValidationError({"party_id": ["Must be a valid id."]}) from None
        search = params.get("search", "").strip()
        if search:
            qs = qs.filter(Q(title__icontains=search) | Q(vendor_name__icontains=search))
        ordering = params.get("ordering", "-date").strip() or "-date"
        if ordering not in ORDERINGS:
            raise ValidationError({"ordering": [f"Use one of: {', '.join(ORDERINGS)}."]})
        return qs.order_by(*ORDERINGS[ordering], "id")

    def list(self, request: Request, *args, **kwargs) -> Response:
        response = super().list(request, *args, **kwargs)
        # Sum of the WHOLE filtered list (not just this page) for the "X expenses · ₹Y" footer.
        # (an id subquery, so the receipt-count join can't double-count)
        ids = self.filter_queryset(self.get_queryset()).values("pk")
        total = Expense.objects.filter(pk__in=ids).aggregate(s=Coalesce(Sum("total_paise"), 0))["s"]
        response.data["meta"]["total_amount"] = paise_to_str(total)
        return response

    def perform_create(self, serializer):
        serializer.save(workspace=self.get_workspace(), created_by=self.request.user)
        log_action(
            self.request, serializer.instance, "expense_created", snapshot(serializer.instance)
        )

    def perform_update(self, serializer):
        before = snapshot(serializer.instance)
        serializer.save()
        if changes := diff(before, snapshot(serializer.instance)):
            log_action(self.request, serializer.instance, "expense_updated", changes)

    def destroy(self, request: Request, *args, **kwargs) -> Response:
        expense = self.get_object()
        expense_id, title = expense.id, expense.title
        removed = services.delete_expense(expense)
        log_action(
            request,
            None,
            "expense_deleted",
            {"title": title, "receipts_deleted": removed},
            entity_type="expense",
            entity_id=expense_id,
        )
        return Response(status=status.HTTP_204_NO_CONTENT)

    # --- receipts ---

    @action(detail=True, methods=["post"], url_path="receipts")
    def upload_receipt(self, request: Request, pk=None) -> Response:
        expense = self.get_object()
        file = request.FILES.get("file")
        if file is None:
            return Response(
                {"error": {"message": "Choose a file to upload.", "code": "file_required"}},
                status=status.HTTP_400_BAD_REQUEST,
            )
        try:
            receipt = services.add_receipt(expense=expense, file=file, user=request.user)
        except services.UploadRejected as exc:
            return Response(
                {
                    "error": {
                        "message": str(exc),
                        "code": "invalid_file",
                        "fields": {"file": [str(exc)]},
                    }
                },
                status=status.HTTP_400_BAD_REQUEST,
            )
        log_action(
            request,
            expense,
            "receipt_uploaded",
            {
                "receipt_id": receipt.id,
                "file_name": receipt.file_name,
                "file_size": receipt.file_size,
            },
        )
        return Response(ReceiptSerializer(receipt).data, status=status.HTTP_201_CREATED)

    def _receipt(self, expense: Expense, receipt_id) -> ExpenseReceipt:
        receipt = get_in_workspace_or_403(
            ExpenseReceipt.objects.select_related("expense"), receipt_id, self.get_workspace()
        )
        if receipt.expense_id != expense.id:
            raise ValidationError({"receipt_id": ["This receipt belongs to another expense."]})
        return receipt

    @action(detail=True, methods=["delete"], url_path=r"receipts/(?P<receipt_id>[^/.]+)")
    def delete_receipt(self, request: Request, pk=None, receipt_id=None) -> Response:
        expense = self.get_object()
        receipt = self._receipt(expense, receipt_id)
        rid, name = receipt.id, receipt.file_name
        services.delete_receipt(receipt)
        log_action(request, expense, "receipt_deleted", {"receipt_id": rid, "file_name": name})
        return Response(status=status.HTTP_204_NO_CONTENT)

    @action(detail=True, methods=["get"], url_path=r"receipts/(?P<receipt_id>[^/.]+)/download")
    def download_receipt(self, request: Request, pk=None, receipt_id=None) -> FileResponse:
        expense = self.get_object()
        receipt = self._receipt(expense, receipt_id)
        inline = request.query_params.get("inline", "").lower() in {"1", "true"}
        try:
            handle = get_storage_backend().open(receipt.storage_path)
        except FileNotFoundError as exc:
            raise StoredFileMissing() from exc
        response = FileResponse(
            handle,
            content_type=receipt.mime_type,
            as_attachment=not inline,
            filename=receipt.file_name,
        )
        response["Cache-Control"] = "private, no-store"
        response["X-Content-Type-Options"] = "nosniff"
        return response

    # --- summary ---

    @action(detail=False, methods=["get"])
    def summary(self, request: Request) -> Response:
        params = request.query_params
        date_from, date_to = parse_date(params, "date_from"), parse_date(params, "date_to")
        if date_from and date_to and date_from > date_to:
            raise ValidationError({"date_to": ["Must be on or after date_from."]})
        data = services.summary(self.get_workspace(), date_from, date_to)
        return Response(
            {
                "date_from": data["date_from"].isoformat(),
                "date_to": data["date_to"].isoformat(),
                "period_total": paise_to_str(data["period_total_paise"]),
                "period_count": data["period_count"],
                "total_this_month": paise_to_str(data["total_this_month_paise"]),
                "total_last_month": paise_to_str(data["total_last_month_paise"]),
                "by_category": [
                    {
                        "category": row["category"],
                        "label": row["label"],
                        "total": paise_to_str(row["total_paise"]),
                        "count": row["count"],
                    }
                    for row in data["by_category"]
                ],
                "top_vendors": [
                    {
                        "vendor_name": row["vendor_name"],
                        "total": paise_to_str(row["total_paise"]),
                        "count": row["count"],
                    }
                    for row in data["top_vendors"]
                ],
            }
        )
