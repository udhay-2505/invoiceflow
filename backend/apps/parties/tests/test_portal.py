"""Phase 13: reminder cadence, unsubscribe, extended invoice portal, client portal."""

from contextlib import contextmanager
from datetime import date, datetime, time, timedelta
from io import StringIO
from unittest import mock
from zoneinfo import ZoneInfo

import pytest
from django.core import mail, signing
from django.core.management import call_command

from apps.invoices.models import Invoice, ReminderLog
from apps.parties import links
from apps.parties.models import Party
from apps.workspaces.models import AuditLog

pytestmark = pytest.mark.django_db

TODAY = date(2026, 12, 10)


@pytest.fixture(autouse=True)
def frozen_today():
    with mock.patch("apps.invoices.services.today_in_tz", return_value=TODAY):
        yield


@pytest.fixture(autouse=True)
def email_settings(settings):
    settings.RESEND_API_KEY = "re_test_key"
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


@pytest.fixture
def other_customer(user):
    return Party.objects.create(
        workspace=user.profile.workspace,
        type="customer",
        display_name="Globex",
        email="ap@globex.example",
    )


def run_reminders(*args) -> str:
    out = StringIO()
    call_command("send_reminders", *args, stdout=out)
    return out.getvalue()


def invoice(make_confirmed_invoice, party, due_in=None, **fields):
    if due_in is not None:
        fields["due_date"] = str(TODAY + timedelta(days=due_in))
    return make_confirmed_invoice(party_obj=party, invoice_date="2026-10-01", **fields)


def pay(client, invoice_id, amount, method="upi"):
    response = client.post(
        f"/api/invoices/{invoice_id}/payments/",
        {
            "amount": amount,
            "payment_date": "2026-11-15",
            "method": method,
            "reference": "SECRET-REF",
        },
        format="json",
    )
    assert response.status_code == 201, response.json()


def types_sent():
    return sorted(ReminderLog.objects.values_list("reminder_type", flat=True))


@contextmanager
def at(day: date):
    """Simulate `day` consistently: the workspace's "today" AND the wall clock (so
    ReminderLog.sent_at, used by the "already reminded today" check, falls on that day).
    Patching only "today" made this depend on the real date."""
    noon = datetime.combine(day, time(12, 0), tzinfo=ZoneInfo("Asia/Kolkata"))
    with (
        mock.patch("apps.invoices.services.today_in_tz", return_value=day),
        mock.patch("django.utils.timezone.now", return_value=noon),
    ):
        yield


class TestCadence:
    def test_due_soon_only_inside_the_window(self, customer, make_confirmed_invoice):
        created = invoice(make_confirmed_invoice, customer, due_in=8)  # window is 7
        run_reminders()
        assert types_sent() == []
        with at(TODAY + timedelta(days=1)):  # now 7 days before due
            run_reminders()
        assert types_sent() == ["due_soon"]
        with at(TODAY + timedelta(days=2)):  # still inside the window, but sent once only
            run_reminders()
        assert types_sent() == ["due_soon"]
        assert Invoice.objects.get(pk=created["id"]).reminders.count() == 1

    def test_full_cadence_each_step_once(self, customer, make_confirmed_invoice):
        invoice(make_confirmed_invoice, customer, due_in=0)
        due = TODAY
        sent_on = {}
        for offset in range(0, 40):
            day = due + timedelta(days=offset)
            before = set(types_sent())
            with at(day):
                run_reminders()
                run_reminders()  # same-day rerun never adds anything
            new = set(types_sent()) - before
            for kind in new:
                sent_on[kind] = offset
        assert sent_on == {
            "due_today": 0,
            "overdue_1": 1,
            "overdue_3": 3,
            "overdue_7": 7,
            "overdue_14": 14,
            "overdue_30": 30,
        }
        assert len(mail.outbox) == 6

    def test_missed_days_send_only_the_latest_step(self, customer, make_confirmed_invoice):
        invoice(make_confirmed_invoice, customer, due_in=-10)  # first run when 10 days late
        run_reminders()
        assert types_sent() == ["overdue_7"]
        assert "overdue by 10 days" in mail.outbox[0].subject

    def test_opted_out_party_gets_nothing(self, customer, make_confirmed_invoice):
        invoice(make_confirmed_invoice, customer, due_in=-1)
        Party.objects.filter(pk=customer.pk).update(reminder_opt_out=True)
        output = run_reminders()
        assert mail.outbox == [] and types_sent() == []
        assert "party opted out" in output

    def test_paid_invoice_gets_nothing(self, auth_client, customer, make_confirmed_invoice):
        created = invoice(make_confirmed_invoice, customer, due_in=-3)
        pay(auth_client, created["id"], "1000.00")
        run_reminders()
        assert mail.outbox == []

    def test_reminder_carries_unsubscribe_link(self, customer, make_confirmed_invoice):
        invoice(make_confirmed_invoice, customer, due_in=2)
        run_reminders()
        [message] = mail.outbox
        token = links.unsubscribe_token(customer).split(":")[0]  # signed value = party id
        assert "https://app.example.test/unsubscribe/" in message.body
        assert message.extra_headers["List-Unsubscribe"].startswith(
            "<https://app.example.test/unsubscribe/"
        )
        assert "Unsubscribe" in message.alternatives[0][0]
        assert token == str(customer.id)


class TestUnsubscribe:
    def test_sets_opt_out_and_is_idempotent(self, api_client, customer, user):
        token = links.unsubscribe_token(customer)
        response = api_client.get(f"/api/unsubscribe/{token}/")
        assert response.status_code == 200
        assert response.json()["data"]["message"] == (
            "You have been unsubscribed from payment reminders."
        )
        customer.refresh_from_db()
        assert customer.reminder_opt_out and customer.reminder_opt_out_at is not None
        first_at = customer.reminder_opt_out_at
        assert api_client.get(f"/api/unsubscribe/{token}/").status_code == 200
        customer.refresh_from_db()
        assert customer.reminder_opt_out_at == first_at
        assert (
            AuditLog.objects.filter(entity_id=customer.id, action="reminders_opted_out").count()
            == 1
        )

    def test_invalid_token_is_400(self, api_client):
        response = api_client.get("/api/unsubscribe/not-a-token/")
        assert response.status_code == 400
        assert response.json()["error"]["code"] == "invalid_link"

    def test_expired_token_is_400_with_contact(self, api_client, customer, user):
        from apps.workspaces.models import Workspace

        Workspace.objects.filter(pk=user.profile.workspace.pk).update(email="hello@acme.example")
        with mock.patch("django.core.signing.time.time", return_value=0):
            old = signing.TimestampSigner(salt=links.UNSUBSCRIBE_SALT).sign(str(customer.id))
        response = api_client.get(f"/api/unsubscribe/{old}/")
        assert response.status_code == 400
        body = response.json()
        assert body["error"]["code"] == "link_expired"
        assert body["workspace_email"] == "hello@acme.example"
        customer.refresh_from_db()
        assert customer.reminder_opt_out is False

    def test_workspace_can_resubscribe_via_party_api(self, auth_client, customer):
        links.opt_out(customer)
        url = f"/api/parties/{customer.id}/"
        assert auth_client.get(url).json()["data"]["reminder_opt_out"] is True
        response = auth_client.put(url, {"reminder_opt_out": False}, format="json")
        assert response.status_code == 200, response.json()
        data = response.json()["data"]
        assert data["reminder_opt_out"] is False and data["reminder_opt_out_at"] is None
        response = auth_client.put(url, {"reminder_opt_out": True}, format="json")
        assert response.json()["data"]["reminder_opt_out_at"] is not None


class TestInvoicePortalExtended:
    def _token(self, auth_client, invoice_id):
        assert auth_client.post(f"/api/invoices/{invoice_id}/send/").status_code == 200
        return Invoice.objects.get(pk=invoice_id).share_token

    def test_line_items_payments_and_derived_status(
        self, auth_client, api_client, customer, make_confirmed_invoice, user
    ):
        response = auth_client.post(
            "/api/invoices/manual/",
            {
                "direction": "incoming",
                "party_id": str(customer.id),
                "invoice_date": "2026-11-01",
                "due_date": "2026-12-01",
                "line_items": [
                    {
                        "description": "Design",
                        "quantity": "2",
                        "unit_price": "10000",
                        "tax_rate_bps": 1800,
                    }
                ],
            },
            format="json",
        )
        invoice_id = response.json()["data"]["id"]
        pay(auth_client, invoice_id, "20000.00")
        token = self._token(auth_client, invoice_id)
        response = api_client.get(f"/api/invoice-portal/{token}/")
        assert response.status_code == 200
        body = response.json()["data"]
        inv, ws = body["invoice"], body["workspace"]
        assert (inv["total"], inv["amount_paid"], inv["outstanding"]) == (
            "23600.00",
            "20000.00",
            "3600.00",
        )
        assert (inv["payment_status"], inv["timing_status"]) == ("partially_paid", "overdue")
        assert inv["line_items"][0]["line_total"] == "23600.00"
        assert inv["payments"] == [
            {"payment_date": "2026-11-15", "amount": "20000.00", "method": "upi"}
        ]
        assert set(ws) >= {"name", "logo_url", "email", "phone", "address"}
        text = response.content.decode().replace(token, "")
        for secret in (
            invoice_id,
            str(customer.id),
            str(user.profile.workspace.id),
            str(user.id),
            "SECRET-REF",
        ):
            assert secret not in text


class TestClientPortal:
    def generate(self, client, party):
        return client.post(
            "/api/workspace/client-portal/generate/", {"party_id": str(party.id)}, format="json"
        )

    def token_of(self, response) -> str:
        return response.json()["data"]["portal_url"].rsplit("/", 1)[1]

    def test_generate_view_revoke(
        self,
        auth_client,
        api_client,
        customer,
        other_customer,
        make_confirmed_invoice,
        upload,
        user,
    ):
        a1 = invoice(make_confirmed_invoice, customer, due_in=-5, invoice_number="A-1")
        a2 = invoice(make_confirmed_invoice, customer, due_in=20, invoice_number="A-2")
        pay(auth_client, a2["id"], "1000.00")
        archived = invoice(make_confirmed_invoice, customer, invoice_number="A-OLD")
        auth_client.post(f"/api/invoices/{archived['id']}/archive/")
        invoice(make_confirmed_invoice, customer, invoice_number="A-BILL", direction="outgoing")
        invoice(make_confirmed_invoice, other_customer, invoice_number="B-1")
        pending = upload("pdf").json()["data"]["invoice_id"]
        Invoice.objects.filter(pk=pending).update(party=customer, invoice_number="A-PENDING")

        response = self.generate(auth_client, customer)
        assert response.status_code == 201, response.json()
        token = self.token_of(response)
        customer.refresh_from_db()
        assert customer.portal_token == token and customer.portal_token_created_at is not None
        detail = auth_client.get(f"/api/parties/{customer.id}/").json()["data"]
        assert detail["portal_url"] == f"/client-portal/{token}"

        body = api_client.get(f"/api/client-portal/{token}/").json()["data"]
        assert body["party_name"] == "Zenith Retail"
        assert sorted(i["invoice_number"] for i in body["invoices"]) == ["A-1", "A-2"]
        assert body["summary"] == {
            "total_invoiced": "2000.00",
            "total_paid": "1000.00",
            "outstanding": "1000.00",
            "overdue_count": 1,
        }
        a1_row = next(i for i in body["invoices"] if i["invoice_number"] == "A-1")
        assert a1_row["timing_status"] == "overdue"
        # Each row links to the per-invoice portal, which works.
        assert api_client.get(f"/api{a1_row['portal_url']}/").status_code == 200
        listing = api_client.get(f"/api/client-portal/{token}/")
        text = listing.content.decode().replace(token, "")
        for row in listing.json()["data"]["invoices"]:  # signed links carry their own id
            text = text.replace(row["portal_url"], "")
        for secret in (a1["id"], str(customer.id), str(user.profile.workspace.id)):
            assert secret not in text

        one = api_client.get(f"/api/client-portal/{token}/invoices/A-1/")
        assert one.status_code == 200 and one.json()["data"]["invoice"]["invoice_number"] == "A-1"
        assert api_client.get(f"/api/client-portal/{token}/invoices/B-1/").status_code == 404
        assert api_client.get(f"/api/client-portal/{token}/invoices/A-BILL/").status_code == 404

        # Regenerating replaces the link; revoking kills it.
        new_token = self.token_of(self.generate(auth_client, customer))
        assert api_client.get(f"/api/client-portal/{token}/").status_code == 410
        assert auth_client.delete(f"/api/workspace/client-portal/{customer.id}/").status_code == 204
        assert api_client.get(f"/api/client-portal/{new_token}/").status_code == 410
        customer.refresh_from_db()
        assert customer.portal_token == "" and customer.portal_token_created_at is None
        actions = set(
            AuditLog.objects.filter(entity_id=customer.id).values_list("action", flat=True)
        )
        assert {"portal_link_created", "portal_link_revoked"} <= actions

    def test_invoice_numbers_with_slashes(
        self, auth_client, api_client, customer, make_confirmed_invoice
    ):
        invoice(make_confirmed_invoice, customer, invoice_number="AS/26/0141")
        token = self.token_of(self.generate(auth_client, customer))
        response = api_client.get(f"/api/client-portal/{token}/invoices/AS/26/0141/")
        assert response.status_code == 200

    def test_party_portals_are_isolated(
        self, auth_client, api_client, customer, other_customer, make_confirmed_invoice
    ):
        invoice(make_confirmed_invoice, customer, invoice_number="A-1")
        invoice(make_confirmed_invoice, other_customer, invoice_number="B-1")
        token_b = self.token_of(self.generate(auth_client, other_customer))
        body = api_client.get(f"/api/client-portal/{token_b}/").json()["data"]
        assert [i["invoice_number"] for i in body["invoices"]] == ["B-1"]
        assert api_client.get(f"/api/client-portal/{token_b}/invoices/A-1/").status_code == 404

    def test_other_workspace_party_is_404(self, auth_client, other_user):
        theirs = Party.objects.create(
            workspace=other_user.profile.workspace, type="customer", display_name="T"
        )
        # A foreign party reads as "Unknown party.", the same as a missing one.
        assert self.generate(auth_client, theirs).status_code == 422
        assert auth_client.delete(f"/api/workspace/client-portal/{theirs.id}/").status_code == 404

    def test_cross_workspace_token_cannot_reach_other_data(
        self, auth_client, other_client, api_client, other_user, make_confirmed_invoice, customer
    ):
        invoice(make_confirmed_invoice, customer, invoice_number="A-1")
        theirs = Party.objects.create(
            workspace=other_user.profile.workspace, type="customer", display_name="T"
        )
        token = self.token_of(self.generate(other_client, theirs))
        body = api_client.get(f"/api/client-portal/{token}/").json()["data"]
        assert body["invoices"] == []
        assert api_client.get(f"/api/client-portal/{token}/invoices/A-1/").status_code == 404

    def test_invalid_and_expired_tokens_are_410(self, auth_client, api_client, customer):
        assert api_client.get("/api/client-portal/garbage/").status_code == 410
        self.generate(auth_client, customer)
        with mock.patch("django.core.signing.time.time", return_value=0):
            old = signing.TimestampSigner(salt=links.CLIENT_PORTAL_SALT).sign(
                f"{customer.id}.nonce"
            )
        Party.objects.filter(pk=customer.pk).update(portal_token=old)
        assert api_client.get(f"/api/client-portal/{old}/").status_code == 410

    def test_generate_validates_party_id(self, auth_client):
        url = "/api/workspace/client-portal/generate/"
        assert auth_client.post(url, {}, format="json").status_code == 422
        assert auth_client.post(url, {"party_id": "nope"}, format="json").status_code == 422
        response = auth_client.post(
            url, {"party_id": "00000000-0000-0000-0000-000000000000"}, format="json"
        )
        assert response.status_code == 422
