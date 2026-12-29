"""Invoice endpoints. Every queryset is scoped by WorkspaceScopeMixin."""

import re

from django.db import transaction
from django.http import HttpResponse
from django.utils import timezone
from rest_framework import mixins, status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import NotFound, ValidationError
from rest_framework.negotiation import DefaultContentNegotiation
from rest_framework.parsers import MultiPartParser
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.settings import api_settings

from apps.export import tally, xlsx
from apps.export.views import log_export
from apps.extraction import services as extraction_services
from apps.invoices import gst as gst_rules
from apps.invoices import importer as invoice_importer
from apps.invoices import line_items as line_item_service
from apps.invoices import portal as invoice_portal
from apps.invoices import services
from apps.invoices import shipping as shipping_service
from apps.invoices.emails import send_invoice_email
from apps.invoices.filters import filter_invoices
from apps.invoices.models import Invoice
from apps.invoices.numbering import generate_invoice_number, preview_invoice_number
from apps.invoices.pdf import render_invoice_pdf
from apps.invoices.serializers import (
    InvoiceSerializer,
    InvoiceUpdateSerializer,
    LineItemsReplaceSerializer,
    ManualInvoiceSerializer,
    ShippingDetailsSerializer,
)
from apps.payments import online
from apps.payments.services import paid_total
from apps.workspaces.audit import diff, log_action
from apps.workspaces.email import (
    no_email_response,
    not_configured_response,
    send_failed_response,
)
from apps.workspaces.mixins import WorkspaceContextMixin, WorkspaceScopeMixin
from apps.workspaces.models import AuditLog
from invoiceflow.utils.exceptions import Conflict
from invoiceflow.utils.fields import paise_to_str
from invoiceflow.utils.pagination import StandardPagination
from invoiceflow.utils.views import EnvelopeMixin
from utils.xlsx_import import parse_decisions, xlsx_response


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


class _NoFormatOverride:
    """api_settings, except that ?format= doesn't pick a DRF renderer."""

    URL_FORMAT_OVERRIDE = None

    def __getattr__(self, name):
        return getattr(api_settings, name)


class FileFormatNegotiation(DefaultContentNegotiation):
    """For the export: ?format=xlsx names the file type, so DRF must not treat it as a
    renderer name (which would 404). Errors still render as JSON."""

    settings = _NoFormatOverride()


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
    POST   /api/invoices/manual/        create a confirmed invoice from line items (Phase 9)
    GET    /api/invoices/next-number/?direction=   preview the next auto-generated number
    GET    /api/invoices/import/template/   invoices_template.xlsx
    POST   /api/invoices/import/preview/    file -> new/duplicate/error per invoice (saves nothing)
    POST   /api/invoices/import/confirm/    file + decisions {"<invoice no>": "update"} -> summary
    GET    /api/invoices/export/?format=xlsx|tally&from=&to=&status=all|paid|unpaid|overdue
                                        (tally: TallyPrime voucher XML, apps/export/tally.py;
                                        &company= names the Tally company)
                                        Excel download of confirmed, active invoices
                                        (optional &direction=&party_id=); see
                                        apps/export/xlsx.py
    GET    /api/invoices/{id}/pdf/      branded PDF ("TAX INVOICE" / "BILL"); confirmed only
    POST   /api/invoices/{id}/send/     email the invoice (PDF attached) to the party; 503
                                        email_not_configured on the console backend, where
                                        nothing is sent or recorded
    POST   /api/invoices/{id}/razorpay-order/  Razorpay order for the balance (Phase 14)
    POST   /api/invoices/{id}/razorpay-verify/ Checkout callback: verify and record the payment
    GET    /api/invoices/{id}/email-log/  invoice emails and automated reminders sent
    PUT    /api/invoices/{id}/shipping/   create/replace shipping details (shipping invoice)
    DELETE /api/invoices/{id}/shipping/   remove them (standard invoice again)
    PUT    /api/invoices/{id}/line-items/  replace the lines and recompute the totals; 405
                                        while archived; 409 if the new total is below the
                                        amount paid and not confirmed

    There is no create: invoices only come from POST /api/documents/upload/.
    An invoice in another workspace is 403 on every detail endpoint (WorkspaceScopeMixin).
    """

    queryset = Invoice.objects.select_related("party", "shipping_details").prefetch_related(
        "documents"
    )
    serializer_class = InvoiceSerializer
    pagination_class = StandardPagination
    http_method_names = ["get", "post", "put", "delete", "head", "options"]

    def get_serializer_context(self):
        # Detail responses include the invoice's line items; list rows don't.
        return {**super().get_serializer_context(), "include_line_items": self.action != "list"}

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
            retyped = self._retype_lines_for_party(invoice, before["party_id"])
            details = shipping_service.get_details(invoice)
            if details is not None and before["invoice_date"] != invoice.invoice_date:
                shipping_service.derive(details, invoice)  # financial year follows the date
                details.save()
        # Only edits to confirmed invoices are audited; review-step autosaves aren't records yet.
        changes = diff(before, invoice_snapshot(invoice))
        if retyped:
            changes["line_tax_type"] = retyped
        if invoice.is_confirmed and changes:
            if overpaid_confirmed:
                changes["overpayment_confirmed"] = True
            log_action(request, invoice, "updated", changes)
        return Response(self._detail(invoice.pk))

    @action(detail=True, methods=["put", "delete"])
    def shipping(self, request: Request, pk=None) -> Response:
        """PUT: create or replace the shipping details (makes it a shipping invoice).
        DELETE: remove them (back to a standard invoice). Both recompute the round-off."""
        with transaction.atomic():
            invoice = Invoice.objects.select_for_update().get(pk=self.get_object().pk)
            if invoice.is_archived:
                return archived_response()
            if not invoice.is_confirmed:
                raise Conflict("Confirm the invoice before adding shipping details.")
            existing = shipping_service.get_details(invoice)
            before = shipping_service.payload(existing) if existing else None
            if request.method == "DELETE":
                if existing is None:
                    raise NotFound("This invoice has no shipping details.")
                shipping_service.remove_details(invoice)
                after = None
            else:
                serializer = ShippingDetailsSerializer(
                    data=request.data, context=self.get_serializer_context()
                )
                serializer.is_valid(raise_exception=True)
                details = shipping_service.save_details(invoice, serializer.validated_data)
                after = shipping_service.payload(details)
        changes = diff(before or {}, after or {})
        if changes:
            changes["invoice_type"] = {
                "before": "shipping" if before else "standard",
                "after": "shipping" if after else "standard",
            }
            log_action(request, invoice, "updated", changes)
        return Response(self._detail(invoice.pk))

    @staticmethod
    def _retype_lines_for_party(invoice: Invoice, old_party_id) -> dict | None:
        """A new party can move the supply across a state line: set every line's tax type
        to the one its GSTIN suggests. Returns {"before": [...], "after": type} if any line
        changed (for the audit log), else None. Amounts are unchanged: only the split moves."""
        if invoice.party_id == old_party_id:
            return None
        new_type = gst_rules.suggested_tax_type(invoice.workspace, invoice.party)
        lines = invoice.line_items.all()
        old_types = sorted(set(lines.values_list("tax_type", flat=True)))
        if not old_types or old_types == [new_type]:
            return None
        lines.update(tax_type=new_type)
        return {"before": old_types, "after": new_type}

    @action(detail=False, methods=["post"])
    def manual(self, request: Request) -> Response:
        """Create a confirmed invoice without a document. Totals come from the lines."""
        workspace = self.get_workspace()
        serializer = ManualInvoiceSerializer(
            data=request.data, context=self.get_serializer_context()
        )
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        lines = data["line_items"]
        totals = line_item_service.sum_lines(
            [
                line_item_service.compute_line(
                    line["unit_price_paise"],
                    line["quantity"],
                    line["tax_rate_bps"],
                    line["discount_bps"],
                )
                for line in lines
            ]
        )
        with transaction.atomic():
            number = data.get("invoice_number") or generate_invoice_number(
                workspace, data["direction"]
            )
            invoice = Invoice.objects.create(
                workspace=workspace,
                party_id=data["party_id"],
                direction=data["direction"],
                invoice_number=number,
                invoice_date=data["invoice_date"],
                due_date=data.get("due_date"),
                currency=data["currency"],
                description=data["notes"],
                subtotal_paise=totals.subtotal_paise,
                discount_paise=totals.discount_paise,
                tax_amount_paise=totals.tax_amount_paise,
                total_paise=totals.total_paise,
                review_status=Invoice.ReviewStatus.CONFIRMED,
                created_by=request.user,
            )
            line_item_service.replace_line_items(invoice, lines)
            if data.get("shipping_details") is not None:
                shipping_service.save_details(invoice, data["shipping_details"])
            duplicates = services.refresh_duplicate_flag(invoice)
        log_action(
            request,
            invoice,
            "created",
            {
                "source": "manual",
                "invoice_number": number,
                "direction": invoice.direction,
                "total": paise_to_str(invoice.total_paise),
                "line_count": len(lines),
                "invoice_type": "shipping"
                if data.get("shipping_details") is not None
                else "standard",
            },
        )
        body = self._detail(invoice.pk)
        body["duplicate_warning"] = bool(duplicates)
        body["duplicate_invoice_ids"] = [str(i) for i in duplicates]
        return Response(body, status=status.HTTP_201_CREATED)

    # --- Excel import (template -> preview -> confirm); see apps/invoices/importer.py ---

    @action(detail=False, methods=["get"], url_path="import/template")
    def import_template(self, request: Request) -> HttpResponse:
        return xlsx_response(invoice_importer.template(), "invoices_template.xlsx")

    @action(
        detail=False, methods=["post"], url_path="import/preview", parser_classes=[MultiPartParser]
    )
    def import_preview(self, request: Request) -> Response:
        """Validate the uploaded file; nothing is saved."""
        workspace = self.get_workspace()
        groups, sample_rows = invoice_importer.analyse(workspace, request.FILES.get("file"))
        return Response(invoice_importer.preview_payload(workspace, groups, sample_rows))

    @action(
        detail=False, methods=["post"], url_path="import/confirm", parser_classes=[MultiPartParser]
    )
    def import_confirm(self, request: Request) -> Response:
        """Import the file again sent, with {"<invoice no>": "update"} for duplicates to update."""
        decisions = parse_decisions(request.data.get("decisions"))
        summary = invoice_importer.confirm(
            request, self.get_workspace(), request.FILES.get("file"), decisions
        )
        return Response(summary)

    @action(detail=False, methods=["get"], url_path="next-number")
    def next_number(self, request: Request) -> Response:
        """Preview the next auto-generated number for ?direction= (nothing is reserved)."""
        direction = request.query_params.get("direction", "").strip()
        if direction not in Invoice.Direction.values:
            raise ValidationError({"direction": ["Must be incoming or outgoing."]})
        return Response({"invoice_number": preview_invoice_number(self.get_workspace(), direction)})

    @action(detail=True, methods=["put"], url_path="line-items")
    def line_items(self, request: Request, pk=None) -> Response:
        """Replace all line items of a confirmed invoice and recompute its totals."""
        with transaction.atomic():
            # Same row lock payment writes take, so the paid total can't change mid-check.
            invoice = Invoice.objects.select_for_update().get(pk=self.get_object().pk)
            if invoice.is_archived:
                return archived_response()
            if not invoice.is_confirmed:
                raise Conflict("Line items can only be edited on a confirmed invoice.")
            serializer = LineItemsReplaceSerializer(
                data=request.data, context=self.get_serializer_context()
            )
            serializer.is_valid(raise_exception=True)
            lines = serializer.validated_data["line_items"]
            new_total = line_item_service.sum_lines(
                [
                    line_item_service.compute_line(
                        line["unit_price_paise"],
                        line["quantity"],
                        line["tax_rate_bps"],
                        line["discount_bps"],
                    )
                    for line in lines
                ]
            ).total_paise
            if shipping_service.get_details(invoice) is not None:
                new_total += shipping_service.roundoff_for(new_total)

            overpaid_confirmed = False
            paid = paid_total(invoice.pk)
            if max(0, paid - new_total) > max(0, paid - invoice.total_paise):
                if not serializer.validated_data.get("is_overpayment_confirmed"):
                    return overpayment_response(paid, new_total)
                overpaid_confirmed = True

            before_lines = [
                line_item_service.line_audit_summary(line) for line in invoice.line_items.all()
            ]
            before_total = paise_to_str(invoice.total_paise)
            line_item_service.replace_line_items(invoice, lines)
            services.refresh_duplicate_flag(invoice)

        changes = {
            "line_items": {
                "before": before_lines,
                "after": [
                    line_item_service.line_audit_summary(line) for line in invoice.line_items.all()
                ],
            },
            "total": {"before": before_total, "after": paise_to_str(invoice.total_paise)},
        }
        if overpaid_confirmed:
            changes["overpayment_confirmed"] = True
        log_action(request, invoice, "updated", changes)
        return Response(self._detail(invoice.pk))

    @action(detail=False, methods=["get"], content_negotiation_class=FileFormatNegotiation)
    def export(self, request: Request) -> HttpResponse:
        """Download invoices as .xlsx (amounts in rupees, two decimals) or Tally XML."""
        workspace = self.get_workspace()
        filters = xlsx.parse_export_params(request.query_params, workspace)
        fmt = filters.pop("format")
        today = services.workspace_today(workspace)
        if fmt == "tally":
            company = tally.parse_company(request.query_params, workspace)
            content, count = tally.build_xml(xlsx.export_queryset(workspace, **filters), company)
            log_export(request, "invoices", count, action="tally_export")
            filename, content_type = tally.export_filename(today), tally.XML_CONTENT_TYPE
        else:
            content, count = xlsx.build_workbook(xlsx.export_queryset(workspace, **filters))
            log_export(request, "invoices", count, action="xlsx_export")
            filename = xlsx.export_filename(today, filters["party"])
            content_type = xlsx.XLSX_CONTENT_TYPE
        response = HttpResponse(content, content_type=content_type)
        response["Content-Disposition"] = f'attachment; filename="{filename}"'
        response["Cache-Control"] = "private, no-store"
        response["X-Content-Type-Options"] = "nosniff"
        return response

    @action(detail=True, methods=["get"])
    def pdf(self, request: Request, pk=None) -> HttpResponse:
        invoice = self.get_object()
        if not invoice.is_confirmed:
            raise Conflict("Confirm the invoice before downloading it as a PDF.")
        content = render_invoice_pdf(invoice)
        name = re.sub(r"[^A-Za-z0-9._-]+", "-", invoice.invoice_number or str(invoice.id))
        response = HttpResponse(content, content_type="application/pdf")
        response["Content-Disposition"] = f'attachment; filename="invoice-{name.strip("-")}.pdf"'
        response["Cache-Control"] = "private, no-store"
        return response

    @action(detail=True, methods=["post"])
    def send(self, request: Request, pk=None) -> Response:
        """Email the invoice to its party, with a link to the public invoice portal."""
        with transaction.atomic():
            invoice = (
                Invoice.objects.select_for_update(of=("self",))
                .select_related("party", "workspace")
                .get(pk=self.get_object().pk)
            )
            if not invoice.is_confirmed:
                raise Conflict("Confirm the invoice before sending it.")
            if invoice.is_archived:
                raise Conflict("This invoice is archived. Unarchive it to send it.")
            to = (invoice.party.email if invoice.party else "").strip()
            if not to:
                return no_email_response()
            invoice_portal.ensure_share_token(invoice)
            result = send_invoice_email(invoice, to)
            if result["method"] == "console":
                # Only printed to the terminal: not "sent", nothing recorded.
                return not_configured_response()
            if not result["sent"]:
                return send_failed_response()
            invoice.email_sent_at = timezone.now()
            invoice.save(update_fields=["email_sent_at", "updated_at"])
        log_action(request, invoice, "emailed", {"to": to})
        return Response({"sent_to": to, "sent_at": invoice.email_sent_at.isoformat()})

    @action(detail=True, methods=["post"], url_path="razorpay-order")
    def razorpay_order(self, request: Request, pk=None) -> Response:
        """Create (or reuse) a Razorpay order for the invoice's balance (Phase 14)."""
        invoice = self.get_object()  # workspace-scoped: another workspace's invoice -> 403
        try:
            order = online.create_order_for(invoice)
        except online.OnlinePaymentError as exc:
            return Response(
                {"error": {"message": exc.message, "code": exc.code}}, status=exc.status
            )
        return Response(online.order_payload(order))

    @action(detail=True, methods=["post"], url_path="razorpay-verify")
    def razorpay_verify(self, request: Request, pk=None) -> Response:
        """In-app Collect payment: Checkout's success callback (same checks as the portal)."""
        from apps.invoices.portal_views import checkout_callback_response

        response = checkout_callback_response(self.get_object(), request.data)
        response.enveloped = True  # already {"data": …} / {"error": …}
        return response

    @action(detail=True, methods=["get"], url_path="email-log")
    def email_log(self, request: Request, pk=None) -> Response:
        """Emails sent for this invoice, newest first: manual sends and automated reminders."""
        invoice = self.get_object()
        entries = (
            AuditLog.objects.filter(
                workspace=self.get_workspace(),
                entity_id=invoice.pk,
                action__in=["emailed", "reminder_sent"],
            )
            .select_related("actor")
            .order_by("-created_at")[:100]
        )
        return Response(
            [
                {
                    "kind": "invoice" if entry.action == "emailed" else "reminder",
                    "reminder_type": (entry.changes or {}).get("reminder_type"),
                    "to": (entry.changes or {}).get("to"),
                    "actor_name": entry.actor.name if entry.actor else "Automatic",
                    "created_at": entry.created_at.isoformat(),
                }
                for entry in entries
            ]
        )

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
