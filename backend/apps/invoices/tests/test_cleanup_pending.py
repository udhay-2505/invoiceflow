"""python manage.py cleanup_pending: abandoned uploads older than 24 hours are removed."""

from datetime import timedelta
from io import StringIO

import pytest
from django.core.management import call_command
from django.utils import timezone

from apps.documents.models import Document
from apps.invoices.models import Invoice

pytestmark = pytest.mark.django_db


def run() -> str:
    out = StringIO()
    call_command("cleanup_pending", stdout=out)
    return out.getvalue()


def age(invoice_id, hours: float) -> None:
    Invoice.objects.filter(pk=invoice_id).update(created_at=timezone.now() - timedelta(hours=hours))


def stored_files(upload_dir) -> list:
    return [p for p in upload_dir.rglob("*") if p.is_file()]


def test_old_pending_invoice_is_deleted_with_its_document(upload, upload_dir):
    invoice_id = upload("pdf").json()["data"]["invoice_id"]
    age(invoice_id, 25)
    assert len(stored_files(upload_dir)) == 1

    output = run()

    assert not Invoice.objects.filter(pk=invoice_id).exists()
    assert not Document.objects.filter(invoice_id=invoice_id).exists()
    assert stored_files(upload_dir) == []
    assert "Deleted 1 pending invoice(s) and 1 document(s)" in output


def test_recent_pending_and_confirmed_invoices_are_kept(upload, make_confirmed_invoice):
    recent = upload("pdf").json()["data"]["invoice_id"]
    age(recent, 23)
    confirmed = make_confirmed_invoice()["id"]
    age(confirmed, 24 * 30)

    output = run()

    assert Invoice.objects.filter(pk=recent).exists()
    assert Invoice.objects.filter(pk=confirmed).exists()
    assert Document.objects.count() == 2
    assert "Deleted 0 pending invoice(s) and 0 document(s)" in output


def test_safe_to_run_repeatedly(upload):
    age(upload("pdf").json()["data"]["invoice_id"], 48)
    assert "Deleted 1 " in run()
    assert "Deleted 0 " in run()
