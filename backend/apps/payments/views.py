"""Payment endpoints. Workspace mismatches are 403 (per spec); unknown ids are 404.

GET    /api/payments/?page_size=5       latest payments across the workspace (by payment date)
GET    /api/invoices/{id}/payments/     payments + derived balance
POST   /api/invoices/{id}/payments/     record a payment (idempotent per key)
PUT    /api/payments/{id}/              edit amount/date/method/reference/notes
DELETE /api/payments/{id}/              hard delete; returns the new balance
GET    /api/payments/{id}/documents/    receipts attached to a payment
POST   /api/payments/{id}/documents/    attach a receipt (same checks as invoice upload)
"""

from django.db.models import Prefetch
from rest_framework import serializers, status
from rest_framework.generics import GenericAPIView
from rest_framework.parsers import FormParser, MultiPartParser
from rest_framework.request import Request
from rest_framework.response import Response

from apps.documents import services as document_services
from apps.documents.models import Document
from apps.invoices.models import Invoice
from apps.payments import services
from apps.payments.models import Payment
from apps.payments.serializers import (
    PaymentCreateSerializer,
    PaymentSerializer,
    PaymentUpdateSerializer,
    ReceiptSerializer,
    ReceiptUploadSerializer,
)
from apps.workspaces.audit import diff, log_action
from apps.workspaces.mixins import WorkspaceScopeMixin, get_in_workspace_or_403
from invoiceflow.utils.fields import paise_to_str
from invoiceflow.utils.views import EnvelopeMixin

PAYMENTS = Payment.objects.prefetch_related(
    Prefetch("documents", queryset=Document.objects.order_by("created_at"))
)


def payment_snapshot(payment: Payment) -> dict:
    """Audit-relevant payment fields (never the idempotency key: it's a client token)."""
    return {
        "invoice_id": payment.invoice_id,
        "amount": paise_to_str(payment.amount_paise),
        "payment_date": payment.payment_date,
        "method": payment.method,
        "reference": payment.reference,
        "notes": payment.notes,
        "is_overpayment_confirmed": payment.is_overpayment_confirmed,
    }


def overpayment_response(exc: services.OverpaymentNeedsConfirmation) -> Response:
    overpaid_by = paise_to_str(exc.overpaid_by_paise)
    response = Response(
        {
            "error": {
                "message": f"This payment exceeds the invoice total by {overpaid_by}.",
                "code": "overpayment_requires_confirmation",
            },
            "requires_overpayment_confirmation": True,
            "overpaid_by": overpaid_by,
        },
        status=status.HTTP_409_CONFLICT,
    )
    response.enveloped = True  # already in its final shape
    return response


def payment_body(result: services.PaymentResult) -> dict:
    payment = PAYMENTS.get(pk=result.payment.pk)
    body = {
        "payment": PaymentSerializer(payment).data,
        "balance": services.balance_payload(payment.invoice_id),
    }
    if result.warning:
        body["warning"] = result.warning
    return body


class InvoicePaymentsView(EnvelopeMixin, WorkspaceScopeMixin, GenericAPIView):
    queryset = Invoice.objects.all()

    def get_invoice(self, invoice_id) -> Invoice:
        return get_in_workspace_or_403(Invoice.objects.all(), invoice_id, self.get_workspace())

    def get(self, request: Request, invoice_id) -> Response:
        invoice = self.get_invoice(invoice_id)
        payments = PAYMENTS.filter(invoice=invoice).order_by("-payment_date", "-created_at")
        return Response(
            {
                "payments": PaymentSerializer(payments, many=True).data,
                "balance": services.balance_payload(invoice.pk),
            }
        )

    def post(self, request: Request, invoice_id) -> Response:
        invoice = self.get_invoice(invoice_id)
        serializer = PaymentCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            result = services.create_payment(
                invoice_id=invoice.pk,
                workspace=self.get_workspace(),
                user=request.user,
                data=serializer.validated_data,
            )
        except services.OverpaymentNeedsConfirmation as exc:
            return overpayment_response(exc)
        if result.created:  # an idempotent replay records nothing new
            payment = result.payment
            log_action(
                request,
                payment,
                "payment_added",
                {
                    "invoice_id": payment.invoice_id,
                    "amount": paise_to_str(payment.amount_paise),
                    "payment_date": payment.payment_date,
                    "method": payment.method,
                },
            )
            if payment.is_overpayment_confirmed:
                log_action(
                    request,
                    payment,
                    "overpayment_confirmed",
                    {"overpaid_by": services.balance_payload(payment.invoice_id)["overpaid"]},
                )
        return Response(
            payment_body(result),
            status=status.HTTP_201_CREATED if result.created else status.HTTP_200_OK,
        )


class PaymentDetailView(EnvelopeMixin, WorkspaceScopeMixin, GenericAPIView):
    queryset = Payment.objects.all()

    def get_payment(self, pk) -> Payment:
        return get_in_workspace_or_403(Payment.objects.all(), pk, self.get_workspace())

    def put(self, request: Request, pk) -> Response:
        payment = self.get_payment(pk)
        before = payment_snapshot(payment)
        serializer = PaymentUpdateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            result = services.update_payment(
                payment=payment, workspace=self.get_workspace(), data=serializer.validated_data
            )
        except services.OverpaymentNeedsConfirmation as exc:
            return overpayment_response(exc)
        after = payment_snapshot(result.payment)
        changed = diff(before, after)
        if changed:
            log_action(
                request,
                result.payment,
                "payment_updated",
                {
                    "before": {k: v["before"] for k, v in changed.items()},
                    "after": {k: v["after"] for k, v in changed.items()},
                },
            )
            if after["is_overpayment_confirmed"] and not before["is_overpayment_confirmed"]:
                log_action(
                    request,
                    result.payment,
                    "overpayment_confirmed",
                    {
                        "overpaid_by": services.balance_payload(result.payment.invoice_id)[
                            "overpaid"
                        ]
                    },
                )
        return Response(payment_body(result))

    def delete(self, request: Request, pk) -> Response:
        payment = self.get_payment(pk)
        payment_id = str(payment.pk)
        snapshot = payment_snapshot(payment)
        invoice_id = services.delete_payment(payment=payment, workspace=self.get_workspace())
        log_action(
            request,
            payment,
            "payment_deleted",
            {
                "invoice_id": snapshot["invoice_id"],
                "amount": snapshot["amount"],
                "payment_date": snapshot["payment_date"],
                "method": snapshot["method"],
            },
            entity_type="payment",
            entity_id=payment_id,
        )
        return Response({"id": payment_id, "balance": services.balance_payload(invoice_id)})


class PaymentDocumentsView(EnvelopeMixin, WorkspaceScopeMixin, GenericAPIView):
    queryset = Payment.objects.all()
    parser_classes = [MultiPartParser, FormParser]

    def get(self, request: Request, pk) -> Response:
        payment = get_in_workspace_or_403(Payment.objects.all(), pk, self.get_workspace())
        documents = Document.objects.filter(payment=payment).order_by("created_at")
        return Response(ReceiptSerializer(documents, many=True).data)

    def post(self, request: Request, pk) -> Response:
        payment = get_in_workspace_or_403(Payment.objects.all(), pk, self.get_workspace())
        serializer = ReceiptUploadSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            document = document_services.upload_payment_document(
                file=serializer.validated_data["file"], payment=payment, user=request.user
            )
        except document_services.UploadRejected as exc:
            raise serializers.ValidationError({"file": [str(exc)]}) from exc
        return Response(ReceiptSerializer(document).data, status=status.HTTP_201_CREATED)


RECENT_MAX = 50


class RecentPaymentsView(EnvelopeMixin, WorkspaceScopeMixin, GenericAPIView):
    """Latest payments in the workspace with invoice context.

    ?page_size= (1-50, default 5). Ordered by payment date, newest first; payments on
    the same date by when they were recorded.
    """

    queryset = Payment.objects.all()

    def get(self, request: Request) -> Response:
        try:
            size = int(request.query_params.get("page_size", "5"))
        except ValueError:
            size = 0
        if not 1 <= size <= RECENT_MAX:
            raise serializers.ValidationError(
                {"page_size": [f"Must be a whole number from 1 to {RECENT_MAX}."]}
            )
        payments = (
            Payment.objects.filter(workspace=self.get_workspace())
            .select_related("invoice__party")
            .order_by("-payment_date", "-created_at", "-id")[:size]
        )
        return Response(
            [
                {
                    "id": str(p.id),
                    "amount": paise_to_str(p.amount_paise),
                    "payment_date": p.payment_date.isoformat(),
                    "method": p.method,
                    "invoice": {
                        "id": str(p.invoice_id),
                        "invoice_number": p.invoice.invoice_number,
                        "direction": p.invoice.direction,
                    },
                    "party": (
                        {
                            "id": str(p.invoice.party_id),
                            "display_name": p.invoice.party.display_name,
                        }
                        if p.invoice.party_id
                        else None
                    ),
                    "created_at": p.created_at.isoformat(),
                }
                for p in payments
            ]
        )
