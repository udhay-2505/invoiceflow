"""Stored files (invoice sources, later payment receipts). Bytes live in the storage backend."""

import uuid

from django.conf import settings
from django.db import models

from apps.invoices.models import Invoice
from apps.workspaces.models import Workspace


class Document(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    workspace = models.ForeignKey(Workspace, on_delete=models.CASCADE, related_name="documents")
    original_filename = models.CharField(max_length=255)  # display only, never a path
    storage_key = models.CharField(max_length=500, unique=True)  # "{workspace_id}/{uuid}.ext"
    mime_type = models.CharField(max_length=100)  # sniffed server-side, never client-declared
    size_bytes = models.BigIntegerField()
    invoice = models.ForeignKey(
        Invoice, on_delete=models.CASCADE, null=True, blank=True, related_name="documents"
    )
    # Receipt / proof of payment. documents.payment_id is the single authoritative link
    # (payments have no document column). SET_NULL: deleting a payment removes its
    # receipt-only documents explicitly (see apps/payments/services.py).
    payment = models.ForeignKey(
        "payments.Payment",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="documents",
    )
    uploaded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="documents_uploaded"
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "documents"
        ordering = ["created_at"]
        indexes = [
            models.Index(fields=["workspace", "invoice"]),
            models.Index(fields=["workspace", "payment"]),
        ]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(size_bytes__gt=0), name="document_size_positive"
            ),
        ]

    def __str__(self) -> str:
        return self.original_filename
