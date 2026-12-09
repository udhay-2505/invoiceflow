"""python manage.py seed: contents and idempotency."""

from datetime import timedelta
from io import StringIO
from types import SimpleNamespace

import pytest
from django.core.management import call_command

from apps.auth_ext.models import User
from apps.documents.models import Document
from apps.invoices.models import Invoice
from apps.invoices.services import annotate_status
from apps.parties.models import CustomFieldValue, Party
from apps.parties.validators import clean_gstin, clean_pan
from apps.payments.models import Payment
from apps.workspaces.models import AuditLog, Workspace

pytestmark = pytest.mark.django_db


def run_seed() -> str:
    out = StringIO()
    call_command("seed", stdout=out)
    return out.getvalue()


@pytest.fixture
def seeded():
    output = run_seed()
    user = User.objects.get(email="demo@invoiceflow.app")
    return SimpleNamespace(output=output, user=user, workspace=user.profile.workspace)


def test_creates_workspace_and_user(seeded):
    ws = seeded.workspace
    assert (ws.name, ws.legal_name, ws.gstin, ws.timezone, ws.reminder_window_days) == (
        "Demo Company",
        "Demo Company Pvt Ltd",
        "27AADCD1234F1Z4",
        "Asia/Kolkata",
        7,
    )
    assert seeded.user.name == "Demo User"
    assert seeded.user.check_password("Demo@1234")
    for line in (
        "Workspace created: Demo Company",
        "User created: demo@invoiceflow.app",
        "5 tax rates seeded",
        "5 parties created",
        "20 invoices created",
        "Payments recorded",
        "Seed complete. Login: demo@invoiceflow.app / Demo@1234",
    ):
        assert line in seeded.output


def test_parties_with_valid_custom_values(seeded):
    parties = Party.objects.filter(workspace=seeded.workspace)
    assert parties.count() == 5
    assert {p.type for p in parties} == {"customer", "supplier", "both"}
    for party in parties:
        if party.gstin:
            assert clean_gstin(party.gstin) == party.gstin  # passes the app's own validator
    pans = CustomFieldValue.objects.filter(
        workspace=seeded.workspace, definition__label="PAN Number"
    )
    assert pans.count() == 5
    assert all(clean_pan(v.value_text) == v.value_text for v in pans)
    terms = CustomFieldValue.objects.filter(definition__label="Payment Terms")
    assert all(v.value_text in v.definition.dropdown_options for v in terms)


def test_invoices_and_payment_states(seeded):
    ws = seeded.workspace
    active = Invoice.objects.filter(workspace=ws, review_status="confirmed", is_archived=False)
    assert active.count() == 20
    assert active.filter(direction="incoming").count() == 12
    assert active.filter(direction="outgoing").count() == 8
    assert not Invoice.objects.filter(workspace=ws, review_status="pending_review").exists()

    statuses = list(annotate_status(active, ws).values_list("payment_status", flat=True))
    assert statuses.count("paid") == 6
    assert statuses.count("partially_paid") == 5
    assert statuses.count("unpaid") == 9

    overpaid = annotate_status(active, ws).filter(overpaid_paise__gt=0)
    assert overpaid.count() >= 1
    assert Payment.objects.filter(invoice__in=overpaid, is_overpayment_confirmed=True).exists()

    timing = set(annotate_status(active, ws).values_list("timing_status", flat=True))
    assert {"overdue", "due_soon", "not_due", "no_due_date"} <= timing

    methods = set(Payment.objects.filter(workspace=ws).values_list("method", flat=True))
    assert {"upi", "bank_transfer", "cash", "cheque"} <= methods
    for invoice in active:
        assert invoice.invoice_number and invoice.invoice_date and invoice.currency == "INR"
        assert invoice.subtotal_paise + invoice.tax_amount_paise == invoice.total_paise


def test_payment_dates_are_plausible_and_recent(seeded):
    from apps.invoices.services import workspace_today

    today = workspace_today(seeded.workspace)
    payments = Payment.objects.filter(workspace=seeded.workspace).select_related("invoice")
    for p in payments:
        assert p.invoice.invoice_date <= p.payment_date <= today
    # Some activity in the last week, so the dashboard's current period isn't empty.
    assert payments.filter(payment_date__gte=today - timedelta(days=6)).count() >= 3


def test_archived_invoice_has_no_payments(seeded):
    archived = Invoice.objects.get(workspace=seeded.workspace, is_archived=True)
    assert archived.review_status == "confirmed"
    assert not archived.payments.exists()


def test_documents_and_audit_log(seeded, upload_dir):
    invoices = Invoice.objects.filter(workspace=seeded.workspace)
    assert Document.objects.filter(invoice__in=invoices).count() == invoices.count() == 21
    files = [p for p in upload_dir.rglob("*.pdf")]
    assert len(files) == 21 and all(f.read_bytes().startswith(b"%PDF-") for f in files)
    actions = set(
        AuditLog.objects.filter(workspace=seeded.workspace).values_list("action", flat=True)
    )
    assert {"created", "confirmed", "payment_added", "overpayment_confirmed", "archived"} <= actions


def test_idempotent(seeded):
    output = run_seed()
    assert output.strip() == "Demo workspace already exists. Skipping."
    assert Workspace.objects.filter(name="Demo Company").count() == 1
    assert Invoice.objects.filter(workspace=seeded.workspace).count() == 21


def test_demo_user_can_log_in(seeded, api_client):
    response = api_client.post(
        "/api/auth/login/",
        {"email": "demo@invoiceflow.app", "password": "Demo@1234"},
        format="json",
    )
    assert response.status_code == 200


def test_failure_rolls_back_everything(upload_dir, monkeypatch):
    from apps.workspaces.management.commands import seed as seed_module

    monkeypatch.setattr(seed_module, "ARCHIVED", ("X", "missing-party", "incoming", 1, 0, 1))
    with pytest.raises(KeyError):
        run_seed()
    assert not User.objects.filter(email="demo@invoiceflow.app").exists()
    assert not Invoice.objects.exists()
    assert list(upload_dir.rglob("*.pdf")) == []  # stored files cleaned up too


def test_seeded_audit_log_spans_pages(seeded):
    """21 invoices plus confirm/archive/payment actions make more than one page."""
    from rest_framework.test import APIClient

    client = APIClient()
    client.force_login(seeded.user)
    first = client.get("/api/audit-log/").json()
    assert first["count"] > 50 and len(first["results"]) == 50
    second = client.get("/api/audit-log/?page=2").json()
    assert len(second["results"]) == first["count"] - 50
    actions = {e["action"] for e in first["results"] + second["results"]}
    assert {"confirmed", "archived", "payment_added"} <= actions
