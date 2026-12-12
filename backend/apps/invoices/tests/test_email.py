"""Phase 12: invoice / estimate emails, password-reset email, reminders, invoice portal."""

from datetime import date, timedelta
from io import StringIO
from unittest import mock

import pytest
from django.core import mail, signing
from django.core.management import call_command

from apps.invoices import portal
from apps.invoices.models import Invoice, ReminderLog
from apps.parties.models import Party
from apps.workspaces.models import AuditLog, Workspace

pytestmark = pytest.mark.django_db

TODAY = date(2026, 12, 10)


@pytest.fixture(autouse=True)
def frozen_today():
    with mock.patch("apps.invoices.services.today_in_tz", return_value=TODAY):
        yield


@pytest.fixture(autouse=True)
def email_settings(settings):
    settings.EMAIL_BACKEND = "django.core.mail.backends.locmem.EmailBackend"
    settings.FRONTEND_URL = "https://app.example.test"
    mail.outbox.clear()


@pytest.fixture
def customer(user):
    return Party.objects.create(
        workspace=user.profile.workspace,
        type="customer",
        display_name="Zenith Retail",
        email="ap@zenith.example",
    )


def invoice_for(client, party, make_confirmed_invoice, **fields):
    return make_confirmed_invoice(party_obj=party, **fields)


def send(client, invoice_id):
    return client.post(f"/api/invoices/{invoice_id}/send/")


def pay(client, invoice_id, amount):
    response = client.post(
        f"/api/invoices/{invoice_id}/payments/",
        {"amount": amount, "payment_date": str(TODAY), "method": "upi"},
        format="json",
    )
    assert response.status_code == 201, response.json()


class TestSendInvoice:
    def test_sends_email_with_portal_link(
        self, auth_client, customer, make_confirmed_invoice, user
    ):
        Workspace.objects.filter(pk=user.profile.workspace.pk).update(
            legal_name="Acme Traders Pvt Ltd", email="accounts@acme.example"
        )
        invoice = invoice_for(
            auth_client,
            customer,
            make_confirmed_invoice,
            invoice_number="INV-9",
            due_date="2026-12-31",
        )
        response = send(auth_client, invoice["id"])
        assert response.status_code == 200, response.json()
        body = response.json()["data"]
        assert body["sent_to"] == "ap@zenith.example"

        [message] = mail.outbox
        assert message.to == ["ap@zenith.example"]
        assert message.subject == "Invoice INV-9 from Acme Traders Pvt Ltd"
        assert message.reply_to == ["accounts@acme.example"]
        stored = Invoice.objects.get(pk=invoice["id"])
        link = f"https://app.example.test/invoice-portal/{stored.share_token}"
        assert link in message.body
        html = message.alternatives[0][0]
        assert link in html and "View Invoice" in html and "₹1,000.00" in html
        assert "You received this because you are listed as a contact." in message.body
        # No internal ids outside the signed share link (TimestampSigner signs, it doesn't
        # encrypt, so the link itself carries the id by design).
        without_link = (message.body + html).replace(stored.share_token, "")
        assert invoice["id"] not in without_link
        assert stored.email_sent_at is not None
        entry = AuditLog.objects.get(entity_id=invoice["id"], action="emailed")
        assert entry.changes == {"to": "ap@zenith.example"}

    def test_resend_reuses_a_fresh_link(self, auth_client, customer, make_confirmed_invoice):
        invoice = invoice_for(auth_client, customer, make_confirmed_invoice)
        send(auth_client, invoice["id"])
        first = Invoice.objects.get(pk=invoice["id"]).share_token
        send(auth_client, invoice["id"])
        assert Invoice.objects.get(pk=invoice["id"]).share_token == first
        assert len(mail.outbox) == 2

    def test_party_without_email(self, auth_client, party, make_confirmed_invoice):
        invoice = make_confirmed_invoice()
        response = send(auth_client, invoice["id"])
        assert response.status_code == 422
        assert response.json()["error"]["code"] == "party_has_no_email"
        assert mail.outbox == []

    def test_pending_and_archived_are_refused(
        self, auth_client, customer, make_confirmed_invoice, upload
    ):
        pending = upload("pdf").json()["data"]["invoice_id"]
        assert send(auth_client, pending).status_code == 409
        invoice = invoice_for(auth_client, customer, make_confirmed_invoice)
        auth_client.post(f"/api/invoices/{invoice['id']}/archive/")
        assert send(auth_client, invoice["id"]).status_code == 409
        assert mail.outbox == []

    def test_send_failure_is_500_and_not_recorded(
        self, auth_client, customer, make_confirmed_invoice
    ):
        invoice = invoice_for(auth_client, customer, make_confirmed_invoice)
        with mock.patch(
            "apps.invoices.emails.send_email",
            return_value={"sent": False, "method": "smtp", "reason": "send_failed"},
        ):
            response = send(auth_client, invoice["id"])
        assert response.status_code == 500
        assert response.json()["error"]["code"] == "email_send_failed"
        assert Invoice.objects.get(pk=invoice["id"]).email_sent_at is None
        assert not AuditLog.objects.filter(action="emailed").exists()

    def test_other_workspace_is_403(
        self, other_client, customer, make_confirmed_invoice, auth_client
    ):
        invoice = invoice_for(auth_client, customer, make_confirmed_invoice)
        assert send(other_client, invoice["id"]).status_code == 403

    def test_email_log(self, auth_client, customer, make_confirmed_invoice, user):
        invoice = invoice_for(auth_client, customer, make_confirmed_invoice)
        send(auth_client, invoice["id"])
        log = auth_client.get(f"/api/invoices/{invoice['id']}/email-log/").json()["data"]
        assert [(e["kind"], e["to"], e["actor_name"]) for e in log] == [
            ("invoice", "ap@zenith.example", user.name)
        ]

    def test_detail_exposes_party_email_and_sent_at(
        self, auth_client, customer, make_confirmed_invoice
    ):
        invoice = invoice_for(auth_client, customer, make_confirmed_invoice)
        send(auth_client, invoice["id"])
        data = auth_client.get(f"/api/invoices/{invoice['id']}/").json()["data"]
        assert data["party"]["email"] == "ap@zenith.example"
        assert data["email_sent_at"] is not None


class TestSendEstimate:
    def _estimate(self, client, party):
        return client.post(
            "/api/estimates/",
            {
                "party_id": str(party.id),
                "estimate_date": "2026-12-01",
                "valid_until": "2026-12-31",
                "line_items": [{"description": "Design", "quantity": "1", "unit_price": "500"}],
            },
            format="json",
        ).json()["data"]

    def test_send_marks_sent_and_emails_link(self, auth_client, customer):
        estimate = self._estimate(auth_client, customer)
        response = auth_client.post(f"/api/estimates/{estimate['id']}/send-email/")
        assert response.status_code == 200, response.json()
        assert response.json()["data"]["sent_to"] == "ap@zenith.example"
        detail = auth_client.get(f"/api/estimates/{estimate['id']}/").json()["data"]
        assert detail["status"] == "sent"
        [message] = mail.outbox
        assert message.subject.startswith(f"Estimate {estimate['estimate_number']} from")
        assert f"https://app.example.test{detail['share_url']}" in message.body
        assert "Accept" in message.alternatives[0][0]
        assert AuditLog.objects.filter(entity_id=estimate["id"], action="emailed").exists()

    def test_no_email_and_converted_are_refused(self, auth_client, party, customer):
        no_email = self._estimate(auth_client, party)
        response = auth_client.post(f"/api/estimates/{no_email['id']}/send-email/")
        assert response.status_code == 422
        converted = self._estimate(auth_client, customer)
        auth_client.post(f"/api/estimates/{converted['id']}/convert/")
        assert auth_client.post(f"/api/estimates/{converted['id']}/send-email/").status_code == 409
        assert mail.outbox == []

    def test_failed_email_changes_nothing(self, auth_client, customer):
        estimate = self._estimate(auth_client, customer)
        with mock.patch(
            "apps.workspaces.email.EmailMultiAlternatives.send", side_effect=OSError("smtp down")
        ):
            response = auth_client.post(f"/api/estimates/{estimate['id']}/send-email/")
        assert response.status_code == 500
        detail = auth_client.get(f"/api/estimates/{estimate['id']}/").json()["data"]
        assert detail["status"] == "draft" and detail["share_url"] is None


class TestPasswordResetEmail:
    def test_reset_link_is_emailed_with_frontend_url(self, api_client, user):
        response = api_client.post(
            "/api/auth/password/reset/request/", {"email": user.email}, format="json"
        )
        assert response.status_code == 202
        [message] = mail.outbox
        assert message.to == [user.email]
        assert message.subject == "Reset your InvoiceBook password"
        assert "https://app.example.test/reset-password?token=" in message.body
        assert "expires in 1 hour" in message.body
        assert "Reset password" in message.alternatives[0][0]

    def test_unknown_email_sends_nothing_same_answer(self, api_client, db):
        response = api_client.post(
            "/api/auth/password/reset/request/", {"email": "nobody@example.com"}, format="json"
        )
        assert response.status_code == 202
        assert mail.outbox == []

    def test_email_failure_still_answers_the_same(self, api_client, user):
        with mock.patch("apps.workspaces.email.EmailMultiAlternatives.send", side_effect=OSError):
            response = api_client.post(
                "/api/auth/password/reset/request/", {"email": user.email}, format="json"
            )
        assert response.status_code == 202


class TestReminders:
    def run(self, *args) -> str:
        out = StringIO()
        call_command("send_reminders", *args, stdout=out)
        return out.getvalue()

    def make(self, make_confirmed_invoice, party, due_in, **fields):
        return make_confirmed_invoice(
            party_obj=party,
            due_date=str(TODAY + timedelta(days=due_in)),
            invoice_date="2026-11-01",
            **fields,
        )

    def test_due_soon_overdue_and_today(self, auth_client, customer, make_confirmed_invoice):
        soon = self.make(make_confirmed_invoice, customer, 3, invoice_number="S-1")
        late = self.make(make_confirmed_invoice, customer, -5, invoice_number="L-1")
        today = self.make(make_confirmed_invoice, customer, 0, invoice_number="T-1")
        output = self.run()
        subjects = sorted(m.subject.split(":")[0] for m in mail.outbox)
        assert subjects == [
            "Payment due in 3 days",
            "Payment due today",
            "Payment overdue by 5 days",
        ]
        types = dict(ReminderLog.objects.values_list("invoice_id", "reminder_type"))
        assert types == {
            Invoice.objects.get(pk=soon["id"]).pk: "due_soon",
            Invoice.objects.get(pk=late["id"]).pk: "overdue_3",  # 5 days late: latest step reached
            Invoice.objects.get(pk=today["id"]).pk: "due_today",
        }
        assert "Total sent: 3, skipped: 0, failed: 0" in output
        assert "Sent overdue_3 reminder for L-1 to ap@zenith.example" in output
        log = auth_client.get(f"/api/invoices/{late['id']}/email-log/").json()["data"]
        assert [(e["kind"], e["reminder_type"], e["actor_name"]) for e in log] == [
            ("reminder", "overdue_3", "Automatic")
        ]

    def test_outside_window_is_not_reminded(self, customer, make_confirmed_invoice):
        self.make(make_confirmed_invoice, customer, 10)  # window is 7 days
        self.run()
        assert mail.outbox == [] and not ReminderLog.objects.exists()

    def test_second_run_same_day_sends_nothing(self, customer, make_confirmed_invoice):
        self.make(make_confirmed_invoice, customer, 2)
        self.run()
        output = self.run()
        assert len(mail.outbox) == 1 and ReminderLog.objects.count() == 1
        assert "due_soon already sent" in output and "Total sent: 0, skipped: 1" in output

    def test_skips_no_email_paid_pending_archived_and_payables(
        self, auth_client, party, customer, make_confirmed_invoice, upload
    ):
        self.make(make_confirmed_invoice, party, 2)  # party has no email
        paid = self.make(make_confirmed_invoice, customer, 2)
        pay(auth_client, paid["id"], "1000.00")
        archived = self.make(make_confirmed_invoice, customer, -3)
        auth_client.post(f"/api/invoices/{archived['id']}/archive/")
        self.make(make_confirmed_invoice, customer, -3, direction="outgoing")  # a bill we owe
        pending = upload("pdf").json()["data"]["invoice_id"]
        Invoice.objects.filter(pk=pending).update(
            party=customer, total_paise=1000, due_date=TODAY + timedelta(days=1)
        )
        self.run()
        assert mail.outbox == []

    def test_partially_paid_is_reminded_with_amount_due(
        self, auth_client, customer, make_confirmed_invoice
    ):
        invoice = self.make(make_confirmed_invoice, customer, -1)
        pay(auth_client, invoice["id"], "400.00")
        self.run()
        [message] = mail.outbox
        assert "₹600.00" in message.alternatives[0][0]

    def test_dry_run_sends_and_records_nothing(self, customer, make_confirmed_invoice):
        self.make(make_confirmed_invoice, customer, 1, invoice_number="D-1")
        output = self.run("--dry-run")
        assert "Would send due_soon reminder for D-1" in output
        assert mail.outbox == [] and not ReminderLog.objects.exists()
        assert not Invoice.objects.exclude(share_token="").exists()

    def test_failed_send_is_retried_next_run(self, customer, make_confirmed_invoice):
        self.make(make_confirmed_invoice, customer, 1)
        with mock.patch("apps.workspaces.email.EmailMultiAlternatives.send", side_effect=OSError):
            output = self.run()
        assert "failed: 1" in output and not ReminderLog.objects.exists()
        self.run()
        assert ReminderLog.objects.count() == 1


class TestInvoicePortal:
    def _sent(self, auth_client, customer, make_confirmed_invoice, **fields):
        invoice = make_confirmed_invoice(party_obj=customer, **fields)
        send(auth_client, invoice["id"])
        return invoice, Invoice.objects.get(pk=invoice["id"]).share_token

    def test_valid_token(self, auth_client, api_client, customer, make_confirmed_invoice, user):
        invoice, token = self._sent(
            auth_client, customer, make_confirmed_invoice, invoice_number="P-1"
        )
        pay(auth_client, invoice["id"], "250.00")
        response = api_client.get(f"/api/invoice-portal/{token}/")
        assert response.status_code == 200
        data = response.json()["data"]["invoice"]
        assert (data["invoice_number"], data["total"], data["outstanding"]) == (
            "P-1",
            "1000.00",
            "750.00",
        )
        assert data["payment_status"] == "partially_paid" and data["party_name"] == "Zenith Retail"
        text = response.content.decode().replace(token, "")  # the link itself is the exception
        for secret in (invoice["id"], str(user.profile.workspace.id), str(user.id), user.email):
            assert secret not in text
        pdf = api_client.get(f"/api/invoice-portal/{token}/pdf/")
        assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF-")

    def test_invalid_token_is_410(self, api_client):
        response = api_client.get("/api/invoice-portal/not-a-token/")
        assert response.status_code == 410
        # A forged/mangled token isn't "expired": the page says the link isn't valid.
        assert response.json()["error"]["code"] == "link_invalid"

    def test_expired_token_is_410(self, auth_client, api_client, customer, make_confirmed_invoice):
        invoice = make_confirmed_invoice(party_obj=customer)
        with mock.patch("django.core.signing.time.time", return_value=0):
            old = signing.TimestampSigner(salt=portal.SALT).sign(f"{invoice['id']}.nonce")
        Invoice.objects.filter(pk=invoice["id"]).update(share_token=old)
        response = api_client.get(f"/api/invoice-portal/{old}/")
        assert response.status_code == 410
        assert response.json()["error"] == {
            "message": "This link has expired. Ask the sender for a new one.",
            "code": "link_expired",
        }

    def test_replaced_token_is_invalid_not_expired(
        self, auth_client, api_client, customer, make_confirmed_invoice
    ):
        invoice = make_confirmed_invoice(party_obj=customer)
        first = portal.ensure_share_token(Invoice.objects.get(pk=invoice["id"]))
        Invoice.objects.filter(pk=invoice["id"]).update(share_token="")
        portal.ensure_share_token(Invoice.objects.get(pk=invoice["id"]))  # a newer link
        response = api_client.get(f"/api/invoice-portal/{first}/")
        assert response.status_code == 410
        assert response.json()["error"]["code"] == "link_invalid"


def test_dev_console_backend_survives_a_non_utf8_console(settings):
    """cp1252 consoles (Windows) can't print "₹": the dev backend escapes it instead of
    failing the send."""
    import io

    from apps.workspaces.email import send_email
    from services.email_backends import ConsoleEmailBackend

    raw = io.BytesIO()
    stream = io.TextIOWrapper(raw, encoding="cp1252")
    with mock.patch.object(ConsoleEmailBackend, "__init__", lambda self, **kw: None):
        backend = ConsoleEmailBackend()
    backend.stream = stream
    backend._lock = __import__("threading").RLock()
    backend.fail_silently = False
    settings.EMAIL_BACKEND = "services.email_backends.ConsoleEmailBackend"
    with mock.patch("django.core.mail.get_connection", return_value=backend):
        assert send_email(
            "a@example.com", "Amount ₹1,000", "<p>Due: ₹1,000.00</p>", "Due: ₹1,000.00"
        )
    stream.flush()
    assert b"Due: " in raw.getvalue()
