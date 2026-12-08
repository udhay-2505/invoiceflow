"""Payment serializers. Amounts are decimal strings in, integer paise stored."""

from rest_framework import serializers

from apps.documents.models import Document
from apps.payments.models import Payment
from invoiceflow.utils.fields import AmountField, paise_to_str


class ReceiptSerializer(serializers.ModelSerializer):
    file_url = serializers.SerializerMethodField()

    class Meta:
        model = Document
        fields = ["id", "original_filename", "mime_type", "size_bytes", "created_at", "file_url"]

    def get_file_url(self, document: Document) -> str:
        return f"/api/documents/{document.id}/file/"


class PaymentSerializer(serializers.ModelSerializer):
    """Read shape."""

    invoice_id = serializers.UUIDField(read_only=True)
    amount = serializers.SerializerMethodField()
    documents = ReceiptSerializer(many=True, read_only=True)

    class Meta:
        model = Payment
        fields = [
            "id",
            "invoice_id",
            "amount",
            "payment_date",
            "method",
            "reference",
            "notes",
            "is_overpayment_confirmed",
            "idempotency_key",
            "documents",
            "created_at",
            "updated_at",
        ]
        read_only_fields = fields

    def get_amount(self, payment: Payment) -> str:
        return paise_to_str(payment.amount_paise)


class PaymentCreateSerializer(serializers.Serializer):
    amount = AmountField(positive=True, required=True, allow_null=False)
    payment_date = serializers.DateField()
    method = serializers.ChoiceField(choices=Payment.Method.choices)
    reference = serializers.CharField(max_length=255, required=False, allow_blank=True)
    notes = serializers.CharField(max_length=5000, required=False, allow_blank=True)
    idempotency_key = serializers.UUIDField(required=False, allow_null=True)
    is_overpayment_confirmed = serializers.BooleanField(required=False, default=False)

    def validate_amount(self, value):
        if value is None:
            raise serializers.ValidationError("Enter the amount paid.")
        return value


class PaymentUpdateSerializer(serializers.Serializer):
    """PUT /api/payments/{id}/: omitted fields keep their values. idempotency_key isn't
    accepted (it identifies the original submission and never changes)."""

    amount = AmountField(positive=True, required=False, allow_null=False)
    payment_date = serializers.DateField(required=False)
    method = serializers.ChoiceField(choices=Payment.Method.choices, required=False)
    reference = serializers.CharField(max_length=255, required=False, allow_blank=True)
    notes = serializers.CharField(max_length=5000, required=False, allow_blank=True)
    is_overpayment_confirmed = serializers.BooleanField(required=False, default=False)

    def validate_amount(self, value):
        if value is None:
            raise serializers.ValidationError("Enter the amount paid.")
        return value


class ReceiptUploadSerializer(serializers.Serializer):
    file = serializers.FileField(allow_empty_file=True)  # emptiness reported by the service
