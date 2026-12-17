"""Email delivery: console backend is never "sent", PDF attachments, no localhost links,
small logos in PDFs."""

import io
from unittest import mock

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
    settings.RESEND_API_KEY = "re_test_key"
    mail.outbox.clear()


@pytest.fixture
def console_email(settings):
    settings.RESEND_API_KEY = ""
    settings.EMAIL_BACKEND = CONSOLE


def upload_logo(client, size=(1672, 941)):
    buffer = io.BytesIO()
    Image.new("RGBA", size, (37, 99, 235, 255)).save(buffer, format="PNG")
    file = SimpleUploadedFile("logo.png", buffer.getvalue(), content_type="image/png")
    assert (
        client.post("/api/workspace/logo/", {"logo": file}, format="multipart").status_code == 201
    )


class TestEmailConfigured:
    def test_flag_in_settings(self, auth_client, settings):
        settings.RESEND_API_KEY = "re_test_key"
        assert (
            auth_client.get("/api/workspace/settings/").json()["data"]["email_configured"] is True
        )
        # The Resend key is the only switch: an SMTP backend no longer counts.
        settings.RESEND_API_KEY = ""
        settings.EMAIL_BACKEND = "django.core.mail.backends.smtp.EmailBackend"
        settings.EMAIL_HOST_USER = "me@gmail.com"
        assert (
            auth_client.get("/api/workspace/settings/").json()["data"]["email_configured"] is False
        )

    def test_from_address(self, settings):
        from apps.workspaces.email import from_address

        settings.DEFAULT_FROM_NAME = "Acme"
        settings.DEFAULT_FROM_EMAIL = "InvoiceBook <noreply@example.com>"
        assert from_address() == "InvoiceBook <noreply@example.com>"  # name kept, not doubled
        settings.DEFAULT_FROM_EMAIL = "billing@acme.test"
        assert from_address() == "Acme <billing@acme.test>"

    def test_no_key_is_never_configured(self, settings):
        settings.RESEND_API_KEY = ""
        settings.EMAIL_HOST_USER = "me@gmail.com"
        assert email_configured() is False

    def test_send_email_results(self, settings, capsys):
        settings.EMAIL_BACKEND = CONSOLE
        with mock.patch("resend.Emails.send") as api:
            assert send_email("a@example.com", "Hi", "<p>x</p>") == {
                "sent": False,
                "method": "console",
                "reason": "no_email_configured",
            }
            api.assert_not_called()  # no key: printed, never sent
        assert "a@example.com" in capsys.readouterr().out
        settings.RESEND_API_KEY = "re_test_key"
        assert send_email("a@example.com", "Hi", "<p>x</p>") == {"sent": True, "method": "resend"}
        with mock.patch("resend.Emails.send", side_effect=OSError):
            assert send_email("a@example.com", "Hi", "<p>x</p>") == {
                "sent": False,
                "method": "resend",
                "reason": "send_failed",
            }

    def test_resend_payload(self, settings):
        settings.RESEND_API_KEY = "re_test_key"
        settings.DEFAULT_FROM_EMAIL = "Acme <billing@acme.test>"
        with mock.patch("resend.Emails.send", return_value={"id": "x"}) as api:
            send_email(
                "a@example.com",
                "Invoice\nINV-1",
                "<p>Hello</p>",
                attachments=[("INV-1.pdf", b"%PDF-1.4", "application/pdf")],
                reply_to="owner@acme.test",
            )
        import resend

        assert resend.api_key == "re_test_key"
        params = api.call_args.args[0]
        assert params["from"] == "Acme <billing@acme.test>"
        assert params["to"] == ["a@example.com"]
        assert params["subject"] == "Invoice INV-1"  # one line
        assert params["html"] == "<p>Hello</p>" and params["text"] == "Hello"
        assert params["reply_to"] == ["owner@acme.test"]
        assert params["attachments"] == [
            {"filename": "INV-1.pdf", "content": "JVBERi0xLjQ=", "content_type": "application/pdf"}
        ]


class TestConsoleBackend:
    def test_invoice_send_is_503_and_records_nothing(
        self, auth_client, customer, make_confirmed_invoice, console_email
    ):
        invoice = make_confirmed_invoice(party_obj=customer, invoice_number="INV-7")
        response = auth_client.post(f"/api/invoices/{invoice['id']}/send/")
        assert response.status_code == 503
        body = response.json()
        assert body["error"]["code"] == "email_not_configured"
        assert "RESEND_API_KEY" in body["error"]["message"]
        assert "mailto_url" not in body
        assert "download the PDF" in body["error"]["message"]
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
        assert response.json()["error"]["code"] == "email_not_configured"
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


class TestMailtoRemoved:
    def test_mailto_endpoints_are_gone(self, auth_client, customer, make_confirmed_invoice):
        invoice = make_confirmed_invoice(party_obj=customer)
        assert auth_client.get(f"/api/invoices/{invoice['id']}/mailto/").status_code == 404
        estimate = auth_client.post(
            "/api/estimates/",
            {
                "party_id": str(customer.id),
                "estimate_date": "2026-12-01",
                "line_items": [{"description": "Design", "quantity": "1", "unit_price": "500"}],
            },
            format="json",
        ).json()["data"]
        assert auth_client.get(f"/api/estimates/{estimate['id']}/mailto/").status_code == 404
