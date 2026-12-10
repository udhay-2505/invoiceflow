"""Email delivery fixes: console backend is never "sent", PDF attachments, mailto drafts,
no localhost links, small logos in PDFs."""

import io
from unittest import mock
from urllib.parse import parse_qs, unquote, urlsplit

import pytest
from django.core import mail
from django.core.files.uploadedfile import SimpleUploadedFile
from PIL import Image
from pypdf import PdfReader

from apps.invoices.models import Invoice
from apps.parties.models import Party
from apps.workspaces.email import email_configured, get_portal_url, send_email
from apps.workspaces.models import AuditLog

pytestmark = pytest.mark.django_db

CONSOLE = "services.email_backends.ConsoleEmailBackend"
LOCMEM = "django.core.mail.backends.locmem.EmailBackend"


@pytest.fixture
def customer(user):
    return Party.objects.create(
        workspace=user.profile.workspace,
        type="customer",
        display_name="Zenith Retail",
        email="ap@zenith.example",
    )


@pytest.fixture
def real_email(settings):
    settings.EMAIL_BACKEND = LOCMEM
    mail.outbox.clear()


@pytest.fixture
def console_email(settings):
    settings.EMAIL_BACKEND = CONSOLE


def mailto_parts(url: str) -> tuple[str, dict]:
    parts = urlsplit(url)
    return unquote(parts.path), {k: v[0] for k, v in parse_qs(parts.query).items()}


def upload_logo(client, size=(1672, 941)):
    buffer = io.BytesIO()
    Image.new("RGBA", size, (37, 99, 235, 255)).save(buffer, format="PNG")
    file = SimpleUploadedFile("logo.png", buffer.getvalue(), content_type="image/png")
    assert (
        client.post("/api/workspace/logo/", {"logo": file}, format="multipart").status_code == 201
    )


class TestEmailConfigured:
    def test_flag_in_settings(self, auth_client, settings):
        settings.EMAIL_BACKEND = "django.core.mail.backends.smtp.EmailBackend"
        settings.EMAIL_HOST_USER = "me@gmail.com"
        assert (
            auth_client.get("/api/workspace/settings/").json()["data"]["email_configured"] is True
        )
        settings.EMAIL_HOST_USER = ""
        assert (
            auth_client.get("/api/workspace/settings/").json()["data"]["email_configured"] is False
        )

    def test_console_is_never_configured(self, settings):
        settings.EMAIL_BACKEND = CONSOLE
        settings.EMAIL_HOST_USER = "me@gmail.com"
        assert email_configured() is False

    def test_send_email_results(self, settings, capsys):
        settings.EMAIL_BACKEND = CONSOLE
        assert send_email("a@example.com", "Hi", "<p>x</p>") == {
            "sent": False,
            "method": "console",
            "reason": "no_email_configured",
        }
        settings.EMAIL_BACKEND = LOCMEM
        assert send_email("a@example.com", "Hi", "<p>x</p>") == {"sent": True, "method": "smtp"}
        with mock.patch("apps.workspaces.email.EmailMultiAlternatives.send", side_effect=OSError):
            assert send_email("a@example.com", "Hi", "<p>x</p>") == {
                "sent": False,
                "method": "smtp",
                "reason": "send_failed",
            }


class TestConsoleBackend:
    def test_invoice_send_is_503_and_records_nothing(
        self, auth_client, customer, make_confirmed_invoice, console_email
    ):
        invoice = make_confirmed_invoice(party_obj=customer, invoice_number="INV-7")
        response = auth_client.post(f"/api/invoices/{invoice['id']}/send/")
        assert response.status_code == 503
        body = response.json()
        assert body["error"]["code"] == "email_not_configured"
        assert "EMAIL_HOST_USER" in body["error"]["message"]
        assert body["mailto_url"].startswith("mailto:ap@zenith.example?")
        assert Invoice.objects.get(pk=invoice["id"]).email_sent_at is None
        assert not AuditLog.objects.filter(action="emailed").exists()

    def test_estimate_send_is_503_and_stays_draft(self, auth_client, customer, console_email):
        estimate = auth_client.post(
            "/api/estimates/",
            {
                "party_id": str(customer.id),
                "estimate_date": "2026-12-01",
                "line_items": [{"description": "Design", "quantity": "1", "unit_price": "500"}],
            },
            format="json",
        ).json()["data"]
        response = auth_client.post(f"/api/estimates/{estimate['id']}/send-email/")
        assert response.status_code == 503
        assert response.json()["mailto_url"].startswith("mailto:")
        detail = auth_client.get(f"/api/estimates/{estimate['id']}/").json()["data"]
        assert detail["status"] == "draft"
        assert not AuditLog.objects.filter(action="emailed").exists()


class TestRealBackend:
    def test_invoice_email_has_the_pdf_attached(
        self, auth_client, customer, make_confirmed_invoice, real_email
    ):
        invoice = make_confirmed_invoice(party_obj=customer, invoice_number="INV-42")
        response = auth_client.post(f"/api/invoices/{invoice['id']}/send/")
        assert response.status_code == 200, response.json()
        assert Invoice.objects.get(pk=invoice["id"]).email_sent_at is not None
        assert AuditLog.objects.filter(entity_id=invoice["id"], action="emailed").exists()
        [message] = mail.outbox
        [(filename, content, mimetype)] = message.attachments
        assert (filename, mimetype) == ("INV-42.pdf", "application/pdf")
        assert content.startswith(b"%PDF-")
        assert "attached as a PDF" in message.body

    def test_slashes_in_number_make_a_safe_filename(
        self, auth_client, customer, make_confirmed_invoice, real_email
    ):
        invoice = make_confirmed_invoice(party_obj=customer, invoice_number="AS/26/0141")
        auth_client.post(f"/api/invoices/{invoice['id']}/send/")
        assert mail.outbox[0].attachments[0][0] == "AS-26-0141.pdf"

    def test_estimate_email_has_the_pdf_attached(self, auth_client, customer, real_email):
        estimate = auth_client.post(
            "/api/estimates/",
            {
                "party_id": str(customer.id),
                "estimate_date": "2026-12-01",
                "line_items": [{"description": "Design", "quantity": "1", "unit_price": "500"}],
            },
            format="json",
        ).json()["data"]
        assert auth_client.post(f"/api/estimates/{estimate['id']}/send-email/").status_code == 200
        [(filename, content, _)] = mail.outbox[0].attachments
        assert filename == f"{estimate['estimate_number']}.pdf" and content.startswith(b"%PDF-")


class TestLocalhostLinks:
    def test_no_portal_link_or_remote_logo_on_localhost(
        self, auth_client, customer, make_confirmed_invoice, real_email, settings
    ):
        settings.FRONTEND_URL = "http://localhost:5173"
        upload_logo(auth_client, size=(300, 100))
        invoice = make_confirmed_invoice(party_obj=customer)
        auth_client.post(f"/api/invoices/{invoice['id']}/send/")
        [message] = mail.outbox
        html = message.alternatives[0][0]
        for text in (message.body, html):
            assert "localhost" not in text and "invoice-portal" not in text
        assert "View Invoice" not in html and "<img" not in html

    def test_public_frontend_url_keeps_the_link(
        self, auth_client, customer, make_confirmed_invoice, real_email, settings
    ):
        settings.FRONTEND_URL = "https://invoices.example.com"
        invoice = make_confirmed_invoice(party_obj=customer)
        auth_client.post(f"/api/invoices/{invoice['id']}/send/")
        assert "https://invoices.example.com/invoice-portal/" in mail.outbox[0].body

    def test_get_portal_url_helper(self, settings):
        settings.FRONTEND_URL = "http://127.0.0.1:5173"
        assert get_portal_url("t") is None
        settings.FRONTEND_URL = "https://app.example.com"
        assert get_portal_url("t") == "https://app.example.com/invoice-portal/t"


class TestMailto:
    def test_invoice_mailto(self, auth_client, customer, make_confirmed_invoice, user, settings):
        settings.FRONTEND_URL = "http://localhost:5173"
        from apps.workspaces.models import Workspace

        Workspace.objects.filter(pk=user.profile.workspace.pk).update(
            phone="+91 98200 11223", email="billing@acme.example"
        )
        invoice = make_confirmed_invoice(
            party_obj=customer, invoice_number="INV-9", description="x" * 500
        )
        response = auth_client.get(f"/api/invoices/{invoice['id']}/mailto/")
        assert response.status_code == 200
        data = response.json()["data"]
        assert data["mailto_url"].startswith("mailto:")
        assert data["pdf_url"] == f"/api/invoices/{invoice['id']}/pdf/"
        assert (data["party_email"], data["invoice_number"]) == ("ap@zenith.example", "INV-9")
        to, query = mailto_parts(data["mailto_url"])
        assert to == "ap@zenith.example"
        assert query["subject"].startswith("Invoice INV-9 from ")
        body = query["body"]
        assert len(body) < 1500
        assert "Please find the invoice PDF attached." in body
        assert "₹1,000.00" in body and "+91 98200 11223" in body and "billing@acme.example" in body
        assert "x" * 201 not in body  # notes truncated
        assert "localhost" not in data["mailto_url"] and "invoice-portal" not in data["mailto_url"]
        assert "\r\n" in body  # RFC 6068 line breaks
        assert len(data["mailto_url"]) < 2000

    def test_no_party_email(self, auth_client, party, make_confirmed_invoice):
        invoice = make_confirmed_invoice()
        response = auth_client.get(f"/api/invoices/{invoice['id']}/mailto/")
        assert response.status_code == 422
        assert response.json()["error"]["code"] == "party_has_no_email"

    def test_other_workspace_is_403(self, other_client, customer, make_confirmed_invoice):
        invoice = make_confirmed_invoice(party_obj=customer)
        assert other_client.get(f"/api/invoices/{invoice['id']}/mailto/").status_code == 403

    def test_estimate_mailto(self, auth_client, customer):
        estimate = auth_client.post(
            "/api/estimates/",
            {
                "party_id": str(customer.id),
                "estimate_date": "2026-12-01",
                "line_items": [{"description": "Design", "quantity": "1", "unit_price": "500"}],
            },
            format="json",
        ).json()["data"]
        data = auth_client.get(f"/api/estimates/{estimate['id']}/mailto/").json()["data"]
        _, query = mailto_parts(data["mailto_url"])
        assert "Please find the estimate PDF attached." in query["body"]
        assert data["pdf_url"] == f"/api/estimates/{estimate['id']}/pdf/"


class TestPdfSize:
    def test_logo_is_resized_and_pdfs_are_small(
        self, auth_client, customer, make_confirmed_invoice
    ):
        invoice = make_confirmed_invoice(party_obj=customer)
        without = auth_client.get(f"/api/invoices/{invoice['id']}/pdf/").content
        assert len(without) < 10 * 1024

        upload_logo(auth_client)  # 1672×941 PNG
        with_logo = auth_client.get(f"/api/invoices/{invoice['id']}/pdf/").content
        assert len(with_logo) < 100 * 1024
        [image] = PdfReader(io.BytesIO(with_logo)).pages[0].images
        width, height = image.image.size
        assert width <= 200 and height <= 80
        assert (width, height) == (142, 80)  # aspect ratio kept
        assert image.image.format == "JPEG"


class TestMailtoLimits:
    def test_body_under_1000_and_url_under_1500(
        self, auth_client, customer, make_confirmed_invoice
    ):
        invoice = make_confirmed_invoice(party_obj=customer, description="Typical notes. " * 40)
        data = auth_client.get(f"/api/invoices/{invoice['id']}/mailto/").json()["data"]
        _, query = mailto_parts(data["mailto_url"])
        assert len(query["body"]) < 1000
        assert len(data["mailto_url"]) < 1500
        assert data["pdf_url"].startswith("/api/invoices/") and data["pdf_url"].endswith("/pdf/")
        assert auth_client.get(data["pdf_url"]).status_code == 200  # a real, working API path

    def test_long_non_ascii_body_is_trimmed_to_fit(self):
        from apps.workspaces.mailto import MAX_URL, mailto_url

        url = mailto_url("a@example.com", "Invoice", "₹ " * 900)
        assert len(url) <= MAX_URL
        assert url.startswith("mailto:a@example.com?subject=Invoice&body=")

    def test_estimate_pdf_url_works(self, auth_client, customer):
        estimate = auth_client.post(
            "/api/estimates/",
            {
                "party_id": str(customer.id),
                "estimate_date": "2026-12-01",
                "line_items": [{"description": "Design", "quantity": "1", "unit_price": "500"}],
            },
            format="json",
        ).json()["data"]
        data = auth_client.get(f"/api/estimates/{estimate['id']}/mailto/").json()["data"]
        assert len(data["mailto_url"]) < 1500
        assert auth_client.get(data["pdf_url"]).status_code == 200

    def test_estimate_without_party_email(self, auth_client, user):
        party = Party.objects.create(
            workspace=user.profile.workspace,
            type="customer",
            display_name="No Email Co",
        )
        estimate = auth_client.post(
            "/api/estimates/",
            {
                "party_id": str(party.id),
                "estimate_date": "2026-12-01",
                "line_items": [{"description": "Design", "quantity": "1", "unit_price": "500"}],
            },
            format="json",
        ).json()["data"]
        response = auth_client.get(f"/api/estimates/{estimate['id']}/mailto/")
        assert response.status_code == 422
        assert response.json()["error"]["code"] == "party_has_no_email"
