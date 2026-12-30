"""Document upload and deletion.

The MIME type comes from the file's own signature bytes (sniff_mime_type); the client's
Content-Type and filename extension are never trusted. Only PDF, JPEG, PNG and WebP are
accepted, so a built-in signature check covers them exactly (no libmagic needed, which
Railway's image didn't reliably provide: the old fallback trusted the extension there).
Files are stored under a UUID key; the original filename is kept for display only.
"""

from __future__ import annotations

import os
import unicodedata
from dataclasses import dataclass

from django.conf import settings
from django.core.files.uploadedfile import UploadedFile
from django.db import transaction

from apps.documents.models import Document
from apps.invoices.models import Invoice
from apps.invoices.services import delete_stored_files
from apps.workspaces.models import Workspace
from invoiceflow.utils.exceptions import Conflict
from services.storage import get_storage_backend

ALLOWED_MIME_TYPES = frozenset({"application/pdf", "image/jpeg", "image/png", "image/webp"})
SNIFF_BYTES = 8192


class UploadRejected(ValueError):
    """The file can't be accepted. The message is user-facing."""


@dataclass(frozen=True)
class UploadResult:
    document: Document
    invoice: Invoice


PDF_HEADER_WINDOW = 1024  # like PDF readers, allow a little junk before "%PDF-"


def mime_from_signature(head: bytes) -> str:
    """The MIME type of PDF/JPEG/PNG/WebP bytes, else application/octet-stream."""
    if head.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return "image/webp"
    if b"%PDF-" in head[:PDF_HEADER_WINDOW]:
        return "application/pdf"
    return "application/octet-stream"


def sniff_mime_type(file: UploadedFile) -> str:
    head = file.read(SNIFF_BYTES)
    file.seek(0)
    return mime_from_signature(head)


def clean_filename(name: str | None) -> str:
    """A safe display name: no directories or control characters, at most 255 chars."""
    base = os.path.basename((name or "").replace("\\", "/"))
    base = "".join(ch for ch in base if unicodedata.category(ch)[0] != "C").strip()
    if len(base) > 255:
        stem, ext = os.path.splitext(base)
        base = stem[: 255 - len(ext[:20])] + ext[:20]
    return base or "document"


def validate_upload(file: UploadedFile) -> str:
    """Check size and sniffed type; return the MIME type to store."""
    max_bytes = settings.MAX_UPLOAD_SIZE_BYTES
    if file.size is None or file.size <= 0:
        raise UploadRejected("The file is empty.")
    if file.size > max_bytes:
        raise UploadRejected(
            f"The file is too large ({file.size / 1_048_576:.1f} MB). "
            f"The limit is {max_bytes // 1_048_576} MB."
        )
    mime_type = sniff_mime_type(file)  # from the bytes; the name/extension never counts
    if mime_type not in ALLOWED_MIME_TYPES:
        raise UploadRejected("Unsupported file type. Upload a PDF, JPG, PNG or WebP file.")
    return mime_type


def upload_invoice_document(
    *, file: UploadedFile, direction: str, workspace: Workspace, user
) -> UploadResult:
    """Store the file and create its Document plus a pending-review Invoice."""
    mime_type = validate_upload(file)
    storage = get_storage_backend()
    storage_key = storage.save(file, file.name, mime_type, workspace_id=str(workspace.id))
    try:
        with transaction.atomic():
            invoice = Invoice.objects.create(
                workspace=workspace,
                direction=direction,
                review_status=Invoice.ReviewStatus.PENDING_REVIEW,
                created_by=user,
            )
            document = Document.objects.create(
                workspace=workspace,
                invoice=invoice,
                original_filename=clean_filename(file.name),
                storage_key=storage_key,
                mime_type=mime_type,
                size_bytes=file.size,
                uploaded_by=user,
            )
    except Exception:
        storage.delete(storage_key)  # don't leave an orphan file behind
        raise
    return UploadResult(document=document, invoice=invoice)


def upload_payment_document(*, file: UploadedFile, payment, user) -> Document:
    """Store a receipt / proof of payment, linked through documents.payment_id."""
    mime_type = validate_upload(file)
    storage = get_storage_backend()
    storage_key = storage.save(file, file.name, mime_type, workspace_id=str(payment.workspace_id))
    try:
        return Document.objects.create(
            workspace_id=payment.workspace_id,
            payment=payment,
            original_filename=clean_filename(file.name),
            storage_key=storage_key,
            mime_type=mime_type,
            size_bytes=file.size,
            uploaded_by=user,
        )
    except Exception:
        storage.delete(storage_key)
        raise


def delete_document(document: Document) -> None:
    """Delete a document that isn't part of a confirmed invoice (rows, then file)."""
    if document.invoice_id is not None and document.invoice.is_confirmed:
        raise Conflict("Documents of a confirmed invoice can't be deleted on their own.")
    key = document.storage_key
    document.delete()
    delete_stored_files([key])
