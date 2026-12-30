"""Shared pytest fixtures."""

import base64
import io
import struct
import zipfile
import zlib

import pytest
from django.core import mail
from django.core.files.uploadedfile import SimpleUploadedFile
from rest_framework.test import APIClient

from apps.auth_ext.services import register_user

DEFAULT_PASSWORD = "Str0ng-Passw0rd!"


@pytest.fixture(autouse=True)
def _fast_password_hashing(settings):
    # PBKDF2 is deliberately slow; tests don't need that.
    settings.PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]


@pytest.fixture(autouse=True)
def _no_real_ai_calls(settings):
    """Tests never reach Gemini: the stub service is the default and the key is blanked.
    Tests of GeminiExtractionService mock the SDK client explicitly."""
    settings.EXTRACTION_SERVICE = "services.extraction.StubExtractionService"
    settings.GEMINI_API_KEY = ""


def _resend_to_outbox(params):
    """Stand-in for resend.Emails.send: the payload, rebuilt as a Django message, lands in
    mail.outbox, so tests check exactly what would have been sent to Resend."""
    message = mail.EmailMultiAlternatives(
        subject=params["subject"],
        body=params.get("text", ""),
        from_email=params["from"],
        to=params["to"],
        reply_to=params.get("reply_to"),
        headers=params.get("headers"),
    )
    message.attach_alternative(params["html"], "text/html")
    for item in params.get("attachments", []):
        message.attach(item["filename"], base64.b64decode(item["content"]), item["content_type"])
    mail.outbox.append(message)
    return {"id": "re_test_email"}


@pytest.fixture(autouse=True)
def _no_real_emails(settings, monkeypatch):
    """Tests never reach Resend. No key by default (emails are only printed, to the locmem
    outbox here); tests that send set settings.RESEND_API_KEY."""
    settings.RESEND_API_KEY = ""
    monkeypatch.setattr("resend.Emails.send", _resend_to_outbox)


@pytest.fixture(autouse=True)
def _online_payments_off(settings):
    """Online payments start off whatever the developer's .env says; Razorpay tests turn
    them on with their own `enabled` fixture and test keys."""
    settings.RAZORPAY_ENABLED = False
    settings.RAZORPAY_KEY_ID = ""
    settings.RAZORPAY_KEY_SECRET = ""
    settings.RAZORPAY_WEBHOOK_SECRET = ""


@pytest.fixture
def api_client() -> APIClient:
    return APIClient()


@pytest.fixture
def make_user(db):
    """Register a user (and their workspace) through the real service. Verified by default
    (an established account); pass email_verified=False for a fresh, unverified one."""

    def _make(email: str = "owner@example.com", workspace_name: str = "Acme Traders", **kwargs):
        return register_user(
            name=kwargs.get("name", "Asha Rao"),
            email=email,
            password=kwargs.get("password", DEFAULT_PASSWORD),
            workspace_name=workspace_name,
            email_verified=kwargs.get("email_verified", True),
        )

    return _make


@pytest.fixture
def user(make_user):
    return make_user()


@pytest.fixture
def auth_client(user) -> APIClient:
    client = APIClient()
    client.force_login(user)
    return client


@pytest.fixture
def other_user(make_user):
    return make_user(email="bob@example.com", workspace_name="Bob's Workspace")


@pytest.fixture
def other_client(other_user) -> APIClient:
    client = APIClient()
    client.force_login(other_user)
    return client


# --- uploads -----------------------------------------------------------------------


@pytest.fixture(autouse=True)
def _clear_cache():
    """Rate-limit counters live in the cache: every test starts with none."""
    from django.core.cache import cache

    cache.clear()
    yield
    cache.clear()


@pytest.fixture(autouse=True)
def upload_dir(settings, tmp_path):
    """Every test stores files in its own temp dir, never the real uploads/ folder."""
    path = tmp_path / "uploads"
    path.mkdir()
    settings.UPLOAD_DIR = path
    return path


def _png_bytes() -> bytes:
    def chunk(kind: bytes, data: bytes) -> bytes:
        crc = zlib.crc32(kind + data) & 0xFFFFFFFF
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", crc)

    header = struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", header)
        + chunk(b"IDAT", zlib.compress(b"\x00\xff\x00\x00"))
        + chunk(b"IEND", b"")
    )


def _docx_bytes() -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("[Content_Types].xml", "<Types/>")
        archive.writestr("word/document.xml", "<w:document/>")
    return buffer.getvalue()


# Minimal but genuine files: python-magic identifies each one from its bytes.
SAMPLE_FILES: dict[str, tuple[str, bytes, str]] = {
    # key: (filename, bytes, client-declared content type)
    "pdf": ("invoice.pdf", b"%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF\n", "application/pdf"),
    "png": ("scan.png", _png_bytes(), "image/png"),
    "jpg": (
        "photo.jpg",
        b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00\xff\xd9",
        "image/jpeg",
    ),
    "webp": (
        "pic.webp",
        b"RIFF\x1a\x00\x00\x00WEBPVP8 \x0e\x00\x00\x00" + b"\x00" * 14,
        "image/webp",
    ),
    "gif": (
        "anim.gif",
        b"GIF89a\x01\x00\x01\x00\x80\x00\x00\x00\x00\x00\xff\xff\xff!\xf9\x04\x01\x00\x00\x00"
        b"\x00,\x00\x00\x00\x00\x01\x00\x01\x00\x00\x02\x02D\x01\x00;",
        "image/gif",
    ),
    "docx": (
        "letter.docx",
        _docx_bytes(),
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ),
}


def sample_file(kind: str, name: str | None = None, content_type: str | None = None):
    filename, data, declared = SAMPLE_FILES[kind]
    return SimpleUploadedFile(name or filename, data, content_type=content_type or declared)


@pytest.fixture
def upload(auth_client):
    """POST a sample file to the upload endpoint; returns the response."""

    def _upload(kind="pdf", direction="incoming", client=None, **file_kwargs):
        payload = {"file": sample_file(kind, **file_kwargs)}
        if direction is not None:
            payload["direction"] = direction
        return (client or auth_client).post("/api/documents/upload/", payload, format="multipart")

    return _upload


@pytest.fixture
def party(user):
    from apps.parties.models import Party

    return Party.objects.create(
        workspace=user.profile.workspace, type="customer", display_name="Sharma Textiles"
    )


@pytest.fixture
def make_confirmed_invoice(auth_client, upload, party):
    """Upload, fill in and confirm an invoice; returns the confirm response body."""

    def _make(client=None, party_obj=None, **fields):
        client = client or auth_client
        invoice_id = upload(client=client).json()["data"]["invoice_id"]
        payload = {"party_id": str((party_obj or party).id), "total": "1000.00", **fields}
        response = client.put(f"/api/invoices/{invoice_id}/", payload, format="json")
        assert response.status_code == 200, response.json()
        response = client.post(f"/api/invoices/{invoice_id}/confirm/")
        assert response.status_code == 200, response.json()
        return response.json()["data"]

    return _make
