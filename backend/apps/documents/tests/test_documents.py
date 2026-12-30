"""Upload validation, storage, authenticated streaming and deletion of documents."""

import re

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile

from apps.documents.models import Document
from apps.documents.services import clean_filename
from apps.invoices.models import Invoice
from conftest import SAMPLE_FILES

pytestmark = pytest.mark.django_db

UPLOAD_URL = "/api/documents/upload/"


def file_url(document_id) -> str:
    return f"/api/documents/{document_id}/file/"


def stored_files(upload_dir) -> list:
    return [p for p in upload_dir.rglob("*") if p.is_file()]


class TestUpload:
    def test_pdf_creates_document_and_pending_invoice(self, upload, user, upload_dir):
        response = upload("pdf", direction="outgoing")
        assert response.status_code == 201, response.json()
        body = response.json()["data"]
        assert set(body) == {"document_id", "invoice_id", "direction"}
        assert body["direction"] == "outgoing"

        workspace = user.profile.workspace
        invoice = Invoice.objects.get(pk=body["invoice_id"])
        assert invoice.review_status == "pending_review"
        assert invoice.direction == "outgoing"
        assert invoice.workspace == workspace
        assert invoice.created_by == user
        assert invoice.total_paise is None and invoice.party is None

        document = Document.objects.get(pk=body["document_id"])
        assert document.invoice == invoice
        assert document.workspace == workspace
        assert document.uploaded_by == user
        assert document.mime_type == "application/pdf"
        assert document.original_filename == "invoice.pdf"
        assert document.size_bytes == len(SAMPLE_FILES["pdf"][1])

    def test_storage_key_is_uuid_based_never_the_filename(self, upload, user, upload_dir):
        upload("pdf", name="Secret Client Invoice.pdf")
        document = Document.objects.get()
        workspace_id = str(user.profile.workspace.id)
        assert re.fullmatch(rf"{workspace_id}/[0-9a-f-]{{36}}\.pdf", document.storage_key)
        assert "Secret" not in document.storage_key
        files = stored_files(upload_dir)
        assert len(files) == 1
        assert files[0].read_bytes() == SAMPLE_FILES["pdf"][1]
        assert files[0].parent.name == workspace_id

    @pytest.mark.parametrize(("kind", "mime"), [("jpg", "image/jpeg"), ("png", "image/png")])
    def test_images_accepted(self, upload, kind, mime):
        response = upload(kind)
        assert response.status_code == 201, response.json()
        document = Document.objects.get(pk=response.json()["data"]["document_id"])
        assert document.mime_type == mime
        assert document.storage_key.endswith(".jpg" if kind == "jpg" else ".png")

    def test_webp_accepted_server_side(self, upload):
        assert upload("webp").status_code == 201

    @pytest.mark.parametrize("kind", ["docx", "gif"])
    def test_disallowed_types_rejected(self, upload, upload_dir, kind):
        response = upload(kind)
        assert response.status_code == 422
        assert "file" in response.json()["error"]["fields"]
        assert not Document.objects.exists() and not Invoice.objects.exists()
        assert stored_files(upload_dir) == []

    def test_type_is_sniffed_not_trusted_from_name_or_header(self, upload):
        # A Word file pretending to be a PDF by name and Content-Type is still rejected...
        response = upload("docx", name="invoice.pdf", content_type="application/pdf")
        assert response.status_code == 422
        # ...and a real PDF with a misleading name/header is accepted as a PDF.
        response = upload("pdf", name="notes.txt", content_type="text/plain")
        assert response.status_code == 201
        assert Document.objects.get().mime_type == "application/pdf"

    def test_html_named_pdf_is_rejected(self, auth_client, upload_dir):
        fake = SimpleUploadedFile(
            "invoice.pdf", b"<html><script>alert(1)</script></html>", "application/pdf"
        )
        response = auth_client.post(
            "/api/documents/upload/", {"file": fake, "direction": "incoming"}, format="multipart"
        )
        assert response.status_code == 422
        assert stored_files(upload_dir) == []

    def test_too_large_rejected(self, auth_client, settings, upload_dir):
        settings.MAX_UPLOAD_SIZE_BYTES = 10_485_760
        big = SAMPLE_FILES["pdf"][1] + b"0" * (10_485_760 + 1 - len(SAMPLE_FILES["pdf"][1]))
        response = auth_client.post(
            UPLOAD_URL,
            {
                "file": SimpleUploadedFile("big.pdf", big, "application/pdf"),
                "direction": "incoming",
            },
            format="multipart",
        )
        assert response.status_code == 422
        assert "too large" in response.json()["error"]["fields"]["file"][0]
        assert stored_files(upload_dir) == []

    def test_exactly_at_limit_accepted(self, auth_client, settings):
        pdf = SAMPLE_FILES["pdf"][1]
        settings.MAX_UPLOAD_SIZE_BYTES = len(pdf)
        response = auth_client.post(
            UPLOAD_URL,
            {"file": SimpleUploadedFile("a.pdf", pdf, "application/pdf"), "direction": "incoming"},
            format="multipart",
        )
        assert response.status_code == 201

    def test_empty_file_rejected(self, auth_client):
        response = auth_client.post(
            UPLOAD_URL,
            {"file": SimpleUploadedFile("e.pdf", b"", "application/pdf"), "direction": "incoming"},
            format="multipart",
        )
        assert response.status_code == 422
        assert "file" in response.json()["error"]["fields"]

    def test_missing_direction_rejected(self, upload, upload_dir):
        response = upload("pdf", direction=None)
        assert response.status_code == 422
        assert "direction" in response.json()["error"]["fields"]
        assert stored_files(upload_dir) == []

    def test_invalid_direction_rejected(self, upload):
        response = upload("pdf", direction="sideways")
        assert response.status_code == 422
        assert "direction" in response.json()["error"]["fields"]

    def test_missing_file_rejected(self, auth_client):
        response = auth_client.post(UPLOAD_URL, {"direction": "incoming"}, format="multipart")
        assert response.status_code == 422
        assert "file" in response.json()["error"]["fields"]

    def test_unauthenticated_rejected(self, api_client, upload, upload_dir):
        response = upload("pdf", client=api_client)
        assert response.status_code == 401
        assert stored_files(upload_dir) == []

    def test_db_failure_removes_stored_file(self, upload, upload_dir, monkeypatch):
        def boom(*args, **kwargs):
            raise RuntimeError("db down")

        monkeypatch.setattr(Document.objects, "create", boom)
        response = upload("pdf")
        assert response.status_code == 500
        assert stored_files(upload_dir) == []
        assert not Invoice.objects.exists()


class TestFilenameCleaning:
    @pytest.mark.parametrize(
        ("raw", "clean"),
        [
            ("invoice.pdf", "invoice.pdf"),
            ("../../etc/passwd", "passwd"),
            ("C:\\Users\\me\\bill.pdf", "bill.pdf"),
            ("bad\x00name\n.pdf", "badname.pdf"),
            ("", "document"),
            (None, "document"),
        ],
    )
    def test_clean_filename(self, raw, clean):
        assert clean_filename(raw) == clean

    def test_long_names_keep_extension(self):
        name = clean_filename("a" * 300 + ".pdf")
        assert len(name) == 255 and name.endswith(".pdf")


class TestFileStreaming:
    def test_missing_file_is_404_not_500(self, auth_client, upload, upload_dir):
        document_id = upload("pdf").json()["data"]["document_id"]
        for path in stored_files(upload_dir):
            path.unlink()  # e.g. lost in a deploy before uploads were on a volume
        response = auth_client.get(file_url(document_id))
        assert response.status_code == 404
        assert response.json()["error"]["code"] == "file_missing"

    def test_owner_gets_file_inline(self, auth_client, upload):
        document_id = upload("pdf").json()["data"]["document_id"]
        response = auth_client.get(file_url(document_id))
        assert response.status_code == 200
        assert response["Content-Type"] == "application/pdf"
        assert response["Content-Disposition"].startswith("inline")
        assert 'filename="invoice.pdf"' in response["Content-Disposition"]
        assert response["X-Content-Type-Options"] == "nosniff"
        assert "no-store" in response["Cache-Control"]
        assert response["X-Frame-Options"] == "SAMEORIGIN"  # PDF preview in an iframe
        assert b"".join(response.streaming_content) == SAMPLE_FILES["pdf"][1]

    def test_image_served_with_its_type(self, auth_client, upload):
        document_id = upload("png").json()["data"]["document_id"]
        response = auth_client.get(file_url(document_id))
        assert response["Content-Type"] == "image/png"
        assert b"".join(response.streaming_content) == SAMPLE_FILES["png"][1]

    def test_download_flag_sets_attachment(self, auth_client, upload):
        document_id = upload("pdf").json()["data"]["document_id"]
        response = auth_client.get(file_url(document_id) + "?download=1")
        assert response["Content-Disposition"].startswith("attachment")

    def test_other_workspace_gets_404(self, upload, other_client):
        document_id = upload("pdf").json()["data"]["document_id"]
        response = other_client.get(file_url(document_id))
        assert response.status_code == 404
        assert response.json()["error"]["code"] == "not_found"

    def test_unknown_document_404(self, auth_client):
        response = auth_client.get(file_url("00000000-0000-0000-0000-000000000000"))
        assert response.status_code == 404

    def test_unauthenticated_401(self, upload, api_client):
        document_id = upload("pdf").json()["data"]["document_id"]
        assert api_client.get(file_url(document_id)).status_code == 401

    def test_uploads_directory_has_no_public_url(self, auth_client, upload):
        upload("pdf")
        key = Document.objects.get().storage_key
        for path in (f"/uploads/{key}", f"/media/{key}", f"/static/{key}", f"/{key}"):
            assert auth_client.get(path).status_code == 404

    def test_other_api_responses_still_deny_framing(self, auth_client):
        assert auth_client.get("/api/invoices/")["X-Frame-Options"] == "DENY"


class TestDocumentDelete:
    def test_delete_pending_invoice_document(self, auth_client, upload, upload_dir):
        document_id = upload("pdf").json()["data"]["document_id"]
        response = auth_client.delete(f"/api/documents/{document_id}/")
        assert response.status_code == 204
        assert not Document.objects.exists()
        assert stored_files(upload_dir) == []

    def test_cannot_delete_confirmed_invoice_document(
        self, auth_client, make_confirmed_invoice, upload_dir
    ):
        invoice = make_confirmed_invoice()
        document_id = invoice["documents"][0]["id"]
        response = auth_client.delete(f"/api/documents/{document_id}/")
        assert response.status_code == 409
        assert Document.objects.filter(pk=document_id).exists()
        assert len(stored_files(upload_dir)) == 1

    def test_other_workspace_cannot_delete(self, upload, other_client, upload_dir):
        document_id = upload("pdf").json()["data"]["document_id"]
        assert other_client.delete(f"/api/documents/{document_id}/").status_code == 404
        assert Document.objects.filter(pk=document_id).exists()
        assert len(stored_files(upload_dir)) == 1


class TestSignatureSniffing:
    """Built-in signature check: no libmagic, the same on every server."""

    @pytest.mark.parametrize(
        ("head", "mime"),
        [
            (b"%PDF-1.7\n", "application/pdf"),
            (b"\xef\xbb\xbf\n%PDF-1.4", "application/pdf"),  # a little junk first
            (b"\xff\xd8\xff\xe0\x00\x10JFIF", "image/jpeg"),
            (b"\x89PNG\r\n\x1a\n\x00\x00", "image/png"),
            (b"RIFF\x1a\x00\x00\x00WEBPVP8 ", "image/webp"),
            (b"RIFF\x1a\x00\x00\x00WAVEfmt ", "application/octet-stream"),
            (b"GIF89a", "application/octet-stream"),
            (b"PK\x03\x04", "application/octet-stream"),
            (b"<html>", "application/octet-stream"),
            (b"", "application/octet-stream"),
            (b"x" * 2000 + b"%PDF-1.4", "application/octet-stream"),  # too far in
        ],
    )
    def test_mime_from_signature(self, head, mime):
        from apps.documents.services import mime_from_signature

        assert mime_from_signature(head) == mime
