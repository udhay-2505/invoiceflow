"""Invoice endpoints. Every queryset is scoped by WorkspaceScopeMixin."""

from django.db import transaction
from rest_framework import mixins, status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import NotFound, ValidationError
from rest_framework.request import Request
from rest_framework.response import Response

from apps.extraction import services as extraction_services
from apps.invoices import services
from apps.invoices.filters import filter_invoices
from apps.invoices.models import Invoice
from apps.invoices.serializers import InvoiceSerializer, InvoiceUpdateSerializer
from apps.payments.services import paid_total
from apps.workspaces.audit import diff, log_action
from apps.workspaces.mixins import WorkspaceContextMixin, WorkspaceScopeMixin
from invoiceflow.utils.fields import paise_to_str
from invoiceflow.utils.pagination import StandardPagination
from invoiceflow.utils.views import EnvelopeMixin


def invoice_snapshot(invoice: Invoice) -> dict:
    """Audit-relevant invoice fields (amounts as decimal strings)."""
    return {
        "invoice_number": invoice.invoice_number,
        "party_id": invoice.party_id,
        "direction": invoice.direction,
        "invoice_date": invoice.invoice_date,
        "due_date": invoice.due_date,
        "currency": invoice.currency,
        "description": invoice.description,
        "subtotal": paise_to_str(invoice.subtotal_paise),
        "discount": paise_to_str(invoice.discount_paise),
        "tax_amount": paise_to_str(invoice.tax_amount_paise),
        "total": paise_to_str(invoice.total_paise),
    }


def archived_response() -> Response:
    """405: archived invoices are read-only until unarchived."""
    return Response(
        {
            "error": {
                "message": "Unarchive the invoice before editing.",
                "code": "invoice_is_archived",
            }
        },
        status=status.HTTP_405_METHOD_NOT_ALLOWED,
    )


def overpayment_response(paid_paise: int, new_total_paise: int) -> Response:
    """409: the new total is below what's already been paid; needs explicit confirmation."""
    response = Response(
        {
            "error": {
                "message": (
                    f"Payments of {paise_to_str(paid_paise)} are already recorded; a total of "
                    f"{paise_to_str(new_total_paise)} would overpay this invoice by "
                    f"{paise_to_str(paid_paise - new_total_paise)}."
                ),
                "code": "overpayment_would_result",
            },
            "requires_overpayment_confirmation": True,
            "total_paid_paise": paid_paise,
            "new_total_paise": new_total_paise,
        },
        status=status.HTTP_409_CONFLICT,
    )
    response.enveloped = True  # already in its final shape
    return response


class InvoiceViewSet(
    EnvelopeMixin,
    WorkspaceScopeMixin,
    WorkspaceContextMixin,
    mixins.ListModelMixin,
    mixins.RetrieveModelMixin,
    viewsets.GenericViewSet,
):
    """
    GET    /api/invoices/               confirmed, not archived (?archived=true: archived only);
                                        filters: see apps/invoices/filters.py; &page=&page_size=
    GET    /api/invoices/alerts/        overdue + due soon (confirmed, active), most urgent first
    GET    /api/invoices/{id}/          pending_review, confirmed or archived
    PUT    /api/invoices/{id}/          review/edit fields (never review_status); 405 while
                                        archived; 409 if a new total below the amount paid
                                        isn't confirmed (is_overpayment_confirmed=true)
    POST   /api/invoices/{id}/confirm/  pending_review -> confirmed (+ duplicate warning)
    POST   /api/invoices/{id}/extract/  run AI extraction and pre-fill (pending_review only)
    GET    /api/invoices/{id}/extraction/  the saved extraction (404 if none yet)
    POST   /api/invoices/{id}/archive/    confirmed -> archived
    POST   /api/invoices/{id}/unarchive/  archived -> active
    DELETE /api/invoices/{id}/          pending, or confirmed/archived without payments;
                                        removes its documents too (409 if it has payments)

    There is no create: invoices only come from POST /api/documents/upload/.
    An invoice in another workspace is 403 on every detail endpoint (WorkspaceScopeMixin).
    """

    queryset = Invoice.objects.select_related("party").prefetch_related("documents")
    serializer_class = InvoiceSerializer
    pagination_class = StandardPagination
    http_method_names = ["get", "post", "put", "delete", "head", "options"]

    def get_queryset(self):
        qs = super().get_queryset()
        if self.action != "list":
            return qs
        # All list filters live in apps/invoices/filters.py (shared with the CSV export).
        return filter_invoices(qs, self.request.query_params, self.get_workspace())

    def update(self, request: Request, *args, **kwargs) -> Response:
        """Partial semantics: fields left out of the body keep their current values."""
        with transaction.atomic():
            # Same row lock payment writes take, so the paid total can't change mid-check.
            invoice = Invoice.objects.select_for_update().get(pk=self.get_object().pk)
            if invoice.is_archived:
                return archived_response()
            before = invoice_snapshot(invoice)
            serializer = InvoiceUpdateSerializer(
                invoice, data=request.data, partial=True, context=self.get_serializer_context()
            )
            serializer.is_valid(raise_exception=True)

            overpaid_confirmed = False
            new_total = serializer.validated_data.get("total")
            if invoice.is_confirmed and new_total is not None:
                paid = paid_total(invoice.pk)
                # Same rule as payments: only a change that creates or increases an
                # overpayment needs confirming.
                if max(0, paid - new_total) > max(0, paid - invoice.total_paise):
                    if not serializer.validated_data.get("is_overpayment_confirmed"):
                        return overpayment_response(paid, new_total)
                    overpaid_confirmed = True

            serializer.save()
        # Only edits to confirmed invoices are audited; review-step autosaves aren't records yet.
        changes = diff(before, invoice_snapshot(invoice))
        if invoice.is_confirmed and changes:
            if overpaid_confirmed:
                changes["overpayment_confirmed"] = True
            log_action(request, invoice, "updated", changes)
        return Response(self._detail(invoice.pk))

    @action(detail=False, methods=["get"])
    def alerts(self, request: Request) -> Response:
        return Response(services.deadline_alerts(self.get_workspace()))

    @action(detail=True, methods=["post"])
    def confirm(self, request: Request, pk=None) -> Response:
        invoice = self.get_object()  # scoped: 403 for other workspaces
        try:
            invoice, duplicates = services.confirm_invoice(invoice.pk, self.get_workspace())
        except services.ConfirmationError as exc:
            raise ValidationError(exc.fields) from exc
        log_action(
            request,
            invoice,
            "confirmed",
            {"total": paise_to_str(invoice.total_paise), "duplicate_warning": bool(duplicates)},
        )
        data = self._detail(invoice.pk)
        data["duplicate_warning"] = bool(duplicates)
        data["duplicate_invoice_ids"] = [str(i) for i in duplicates]
        return Response(data)

    @action(detail=True, methods=["post"])
    def extract(self, request: Request, pk=None) -> Response:
        invoice = self.get_object()  # scoped: 403 for other workspaces
        outcome = extraction_services.run_extraction(invoice, self.get_workspace())
        return Response(
            {
                "extraction": extraction_services.extraction_payload(outcome),
                "invoice": self._detail(outcome.invoice.pk),
            }
        )

    @action(detail=True, methods=["get"])
    def extraction(self, request: Request, pk=None) -> Response:
        invoice = self.get_object()
        outcome = extraction_services.stored_extraction(invoice, self.get_workspace())
        if outcome is None:
            raise NotFound("This invoice hasn't been extracted yet.")
        return Response(
            {
                "extraction": extraction_services.extraction_payload(outcome),
                "invoice": self._detail(invoice.pk),
            }
        )

    @action(detail=True, methods=["post"])
    def archive(self, request: Request, pk=None) -> Response:
        invoice = services.archive_invoice(self.get_object(), self.get_workspace())
        log_action(request, invoice, "archived")
        return Response(self._detail(invoice.pk))

    @action(detail=True, methods=["post"])
    def unarchive(self, request: Request, pk=None) -> Response:
        invoice = services.unarchive_invoice(self.get_object(), self.get_workspace())
        log_action(request, invoice, "unarchived")
        return Response(self._detail(invoice.pk))

    def destroy(self, request: Request, *args, **kwargs) -> Response:
        invoice = self.get_object()
        invoice_id = invoice.pk  # Django clears pk on delete
        snapshot = invoice_snapshot(invoice)
        snapshot["review_status"] = invoice.review_status
        deleted_documents = services.delete_invoice(invoice, self.get_workspace())
        snapshot["deleted_documents"] = deleted_documents
        log_action(
            request, invoice, "deleted", snapshot, entity_type="invoice", entity_id=invoice_id
        )
        invoice_id = str(invoice_id)
        return Response({"id": invoice_id, "deleted_documents": deleted_documents})

    def _detail(self, pk) -> dict:
        fresh = self.get_queryset().get(pk=pk)
        return InvoiceSerializer(fresh, context=self.get_serializer_context()).data
