"""One AI extraction per invoice: what the model returned, kept for audit and accuracy."""

import uuid

from django.db import models

from apps.documents.models import Document
from apps.invoices.models import Invoice
from apps.workspaces.models import Workspace


class ExtractionRecord(models.Model):
    class Status(models.TextChoices):
        SUCCESS = "success", "Success"
        PARTIAL = "partial", "Partial"
        FAILED = "failed", "Failed"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    workspace = models.ForeignKey(
        Workspace, on_delete=models.CASCADE, related_name="extraction_records"
    )
    # One record per invoice; re-extracting updates it in place.
    invoice = models.OneToOneField(Invoice, on_delete=models.CASCADE, related_name="extraction")
    document = models.ForeignKey(
        Document, on_delete=models.CASCADE, related_name="extraction_records"
    )
    status = models.CharField(max_length=20, choices=Status.choices)
    model_used = models.CharField(max_length=100)  # e.g. "gemini-2.5-flash"
    # Why a failed extraction failed: a key of services.extraction.ERROR_MESSAGES (never the
    # raw API error). Empty unless status is "failed".
    error_code = models.CharField(max_length=40, blank=True, default="")
    # {field_name: {"value": str | None, "confidence": "high" | "medium" | "low"}}, after the
    # validation pass adjusted confidences. Validation notes themselves aren't stored.
    extracted_fields = models.JSONField(default=dict)
    # Full API response for audit. Never contains credentials (see services/extraction.py).
    raw_response = models.JSONField(null=True, blank=True)
    user_confirmed_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)  # changes on each re-extraction

    class Meta:
        db_table = "extraction_records"
        constraints = [
            models.CheckConstraint(
                condition=models.Q(status__in=["success", "partial", "failed"]),
                name="extraction_record_status_valid",
            ),
        ]

    def __str__(self) -> str:
        return f"Extraction {self.status} for invoice {self.invoice_id}"
