"""POST /api/invoices/{id}/extract/, GET .../extraction/ and the confirm hook."""

from unittest import mock

import pytest

from apps.extraction.models import ExtractionRecord
from apps.invoices.models import Invoice
from apps.parties.models import Party
from services.extraction import ExtractionResult, ExtractionService, FieldValue

pytestmark = pytest.mark.django_db

CANNED: dict[str, tuple[str | None, str]] = {}


class FakeExtractionService(ExtractionService):
    """Returns whatever CANNED holds; records the file it was given."""

    model_name = "fake-model"
    calls: list[tuple[str, str]] = []

    def extract(self, file_path, mime_type):
        FakeExtractionService.calls.append((file_path, mime_type))
        if not CANNED:
            return ExtractionResult(status="failed", fields={}, raw_response=None)
        fields = {k: FieldValue(value=v, confidence=c) for k, (v, c) in CANNED.items()}
        found = sum(1 for v, _ in CANNED.values() if v)
        status = "success" if found == 11 else ("partial" if found else "failed")
        return ExtractionResult(status=status, fields=fields, raw_response={"text": "{}"})


@pytest.fixture(autouse=True)
def fake_service(settings):
    settings.EXTRACTION_SERVICE = f"{__name__}.FakeExtractionService"
    CANNED.clear()
    FakeExtractionService.calls = []
    yield
    CANNED.clear()


def canned(**values):
    """values: name -> value or (value, confidence)."""
    CANNED.clear()
    for name, value in values.items():
        CANNED[name] = value if isinstance(value, tuple) else (value, "high")


@pytest.fixture
def pending(upload):
    return upload("pdf").json()["data"]


def extract(client, invoice_id):
    return client.post(f"/api/invoices/{invoice_id}/extract/")


class TestExtractEndpoint:
    def test_creates_record_and_prefills_invoice(self, auth_client, pending, party, upload_dir):
        canned(
            party_name="Sharma Textiles",
            invoice_number="INV-001",
            invoice_date="2026-11-01",
            due_date=("2026-12-01", "medium"),
            subtotal="1,000.00",
            tax_amount="180",
            total="1180.00",
            currency="INR",
        )
        response = extract(auth_client, pending["invoice_id"])
        assert response.status_code == 200, response.json()
        body = response.json()["data"]

        extraction = body["extraction"]
        assert extraction["status"] == "partial"
        assert extraction["model_used"] == "fake-model"
        assert set(extraction["fields"]) >= {"party_name", "total", "currency"}
        assert extraction["fields"]["invoice_number"] == {"value": "INV-001", "confidence": "high"}
        assert extraction["validation"]["matched_party_id"] == str(party.id)
        assert extraction["validation"]["currency_mismatch"] is False
        assert extraction["validation"]["due_date_before_invoice_date"] is False
        assert extraction["validation"]["duplicate_check"] == {
            "is_duplicate": False,
            "matching_invoice_id": None,
        }

        invoice = body["invoice"]
        assert invoice["invoice_number"] == "INV-001"
        assert invoice["invoice_date"] == "2026-11-01"
        assert invoice["due_date"] == "2026-12-01"  # medium confidence is applied
        assert (invoice["subtotal"], invoice["tax_amount"], invoice["total"]) == (
            "1000.00",
            "180.00",
            "1180.00",
        )
        assert invoice["party"]["id"] == str(party.id)
        assert invoice["review_status"] == "pending_review"

        record = ExtractionRecord.objects.get(invoice_id=pending["invoice_id"])
        assert record.status == "partial"
        assert str(record.document_id) == pending["document_id"]
        assert record.raw_response == {"text": "{}"}
        assert record.user_confirmed_at is None

        # The service was given the stored file's real path and sniffed MIME type.
        path, mime = FakeExtractionService.calls[0]
        assert path.startswith(str(upload_dir)) and path.endswith(".pdf")
        assert mime == "application/pdf"

    def test_low_confidence_values_are_not_applied(self, auth_client, pending):
        canned(invoice_number=("INV-9", "low"), total=("500", "low"))
        body = extract(auth_client, pending["invoice_id"]).json()["data"]
        assert body["invoice"]["invoice_number"] is None
        assert body["invoice"]["total"] is None
        assert body["extraction"]["fields"]["total"]["confidence"] == "low"

    def test_user_values_are_not_overwritten(self, auth_client, pending):
        auth_client.put(
            f"/api/invoices/{pending['invoice_id']}/",
            {"invoice_number": "MY-NUMBER", "total": "999"},
            format="json",
        )
        canned(invoice_number="INV-001", total="1180", invoice_date="2026-11-01")
        invoice = extract(auth_client, pending["invoice_id"]).json()["data"]["invoice"]
        assert invoice["invoice_number"] == "MY-NUMBER"
        assert invoice["total"] == "999.00"
        assert invoice["invoice_date"] == "2026-11-01"  # empty before, so filled

    def test_validation_notes_in_response(self, auth_client, pending):
        canned(
            invoice_date="2026-11-10",
            due_date="2026-11-01",
            currency="USD",
            total="abc",
        )
        body = extract(auth_client, pending["invoice_id"]).json()["data"]
        validation = body["extraction"]["validation"]
        assert validation["due_date_before_invoice_date"] is True
        assert validation["currency_mismatch"] is True
        assert body["extraction"]["fields"]["total"]["confidence"] == "low"
        codes = {n["code"] for n in validation["notes"]}
        assert {"due_date_before_invoice_date", "currency_mismatch", "invalid_amount"} <= codes
        invoice = body["invoice"]
        assert invoice["due_date"] is None  # never applied before the invoice date
        assert invoice["currency"] == "USD"
        # Notes are not stored.
        record = ExtractionRecord.objects.get(invoice_id=pending["invoice_id"])
        assert "notes" not in record.extracted_fields

    def test_failed_extraction_leaves_invoice_untouched(self, auth_client, pending):
        CANNED.clear()  # service returns failed with no fields
        body = extract(auth_client, pending["invoice_id"]).json()["data"]
        assert body["extraction"]["status"] == "failed"
        assert body["extraction"]["fields"]["total"] == {"value": None, "confidence": "low"}
        assert body["invoice"]["total"] is None
        record = ExtractionRecord.objects.get(invoice_id=pending["invoice_id"])
        assert record.status == "failed" and record.extracted_fields == {}
        assert record.error_code == "unknown"  # the fake gives no reason
        assert body["extraction"]["error"]["code"] == "unknown"

    def test_failure_reason_reaches_the_client(self, auth_client, pending):
        with mock.patch.object(
            FakeExtractionService,
            "extract",
            return_value=ExtractionResult.failed("quota_exceeded"),
        ):
            body = extract(auth_client, pending["invoice_id"]).json()["data"]
        assert body["extraction"]["error"] == {
            "code": "quota_exceeded",
            "message": "The AI service's usage limit has been reached. Try again later.",
        }
        assert ExtractionRecord.objects.get(invoice_id=pending["invoice_id"]).error_code == (
            "quota_exceeded"
        )
        # A later successful extraction clears it.
        canned(total="1180.00")
        body = extract(auth_client, pending["invoice_id"]).json()["data"]
        assert body["extraction"]["error"] is None
        assert ExtractionRecord.objects.get(invoice_id=pending["invoice_id"]).error_code == ""

    def test_duplicate_check(self, auth_client, pending, party, make_confirmed_invoice):
        existing = make_confirmed_invoice(invoice_number="INV-001", total="1180")
        canned(party_name="Sharma Textiles", invoice_number="INV-001", total="1180.00")
        check = extract(auth_client, pending["invoice_id"]).json()["data"]["extraction"][
            "validation"
        ]["duplicate_check"]
        assert check == {"is_duplicate": True, "matching_invoice_id": existing["id"]}

    def test_confirmed_invoice_is_409(self, auth_client, make_confirmed_invoice):
        invoice = make_confirmed_invoice()
        response = extract(auth_client, invoice["id"])
        assert response.status_code == 409
        assert not ExtractionRecord.objects.filter(invoice_id=invoice["id"]).exists()

    def test_called_twice_updates_one_record(self, auth_client, pending):
        canned(invoice_number=("INV-1", "medium"), total="100")
        extract(auth_client, pending["invoice_id"])
        first = ExtractionRecord.objects.get(invoice_id=pending["invoice_id"])

        canned(invoice_number="INV-2", total="200")
        body = extract(auth_client, pending["invoice_id"]).json()["data"]
        assert ExtractionRecord.objects.filter(invoice_id=pending["invoice_id"]).count() == 1
        second = ExtractionRecord.objects.get(invoice_id=pending["invoice_id"])
        assert second.id == first.id
        assert second.extracted_fields["invoice_number"]["value"] == "INV-2"
        assert second.updated_at > first.updated_at
        # Values the previous extraction filled (and the user didn't change) are refreshed.
        assert body["invoice"]["invoice_number"] == "INV-2"
        assert body["invoice"]["total"] == "200.00"

    def test_reextract_keeps_values_user_edited_after_first_run(self, auth_client, pending):
        canned(invoice_number="INV-1", total="100")
        extract(auth_client, pending["invoice_id"])
        auth_client.put(f"/api/invoices/{pending['invoice_id']}/", {"total": "150"}, format="json")
        canned(invoice_number="INV-2", total="200")
        invoice = extract(auth_client, pending["invoice_id"]).json()["data"]["invoice"]
        assert invoice["total"] == "150.00"  # user edit kept
        assert invoice["invoice_number"] == "INV-2"  # untouched extraction value refreshed

    def test_user_chosen_party_is_kept(self, auth_client, pending, user):
        chosen = Party.objects.create(
            workspace=user.profile.workspace, type="customer", display_name="Chosen Co"
        )
        Party.objects.create(
            workspace=user.profile.workspace, type="customer", display_name="Sharma Textiles"
        )
        auth_client.put(
            f"/api/invoices/{pending['invoice_id']}/", {"party_id": str(chosen.id)}, format="json"
        )
        canned(party_name="Sharma Textiles")
        invoice = extract(auth_client, pending["invoice_id"]).json()["data"]["invoice"]
        assert invoice["party"]["id"] == str(chosen.id)

    def test_missing_file_is_404_and_service_not_called(self, auth_client, pending, upload_dir):
        for path in upload_dir.rglob("*"):
            if path.is_file():
                path.unlink()
        canned(invoice_number="INV-001")
        response = extract(auth_client, pending["invoice_id"])
        assert response.status_code == 404
        assert response.json()["error"]["code"] == "file_missing"
        assert FakeExtractionService.calls == []

    def test_other_workspace_cannot_extract(self, other_client, pending):
        canned(total="100")
        response = extract(other_client, pending["invoice_id"])
        assert response.status_code == 404
        assert not ExtractionRecord.objects.exists()
        assert FakeExtractionService.calls == []
        assert Invoice.objects.get(pk=pending["invoice_id"]).total_paise is None

    def test_unauthenticated(self, api_client, pending):
        assert extract(api_client, pending["invoice_id"]).status_code == 401

    def test_invoice_without_document_is_409(self, auth_client, pending):
        auth_client.delete(f"/api/documents/{pending['document_id']}/")
        assert extract(auth_client, pending["invoice_id"]).status_code == 409


class TestStoredExtraction:
    def test_404_before_extraction(self, auth_client, pending):
        response = auth_client.get(f"/api/invoices/{pending['invoice_id']}/extraction/")
        assert response.status_code == 404

    def test_returns_saved_extraction_without_rerunning(self, auth_client, pending):
        canned(invoice_number="INV-1", currency="USD")
        extract(auth_client, pending["invoice_id"])
        calls = len(FakeExtractionService.calls)
        response = auth_client.get(f"/api/invoices/{pending['invoice_id']}/extraction/")
        assert response.status_code == 200
        body = response.json()["data"]
        assert body["extraction"]["fields"]["invoice_number"]["value"] == "INV-1"
        assert body["extraction"]["validation"]["currency_mismatch"] is True
        assert body["invoice"]["id"] == pending["invoice_id"]
        assert len(FakeExtractionService.calls) == calls

    def test_other_workspace_404(self, auth_client, other_client, pending):
        canned(total="1")
        extract(auth_client, pending["invoice_id"])
        response = other_client.get(f"/api/invoices/{pending['invoice_id']}/extraction/")
        assert response.status_code == 404


class TestConfirmHook:
    def test_confirm_sets_user_confirmed_at(self, auth_client, pending, party):
        canned(party_name="Sharma Textiles", total="1180")
        extract(auth_client, pending["invoice_id"])
        response = auth_client.post(f"/api/invoices/{pending['invoice_id']}/confirm/")
        assert response.status_code == 200, response.json()
        record = ExtractionRecord.objects.get(invoice_id=pending["invoice_id"])
        assert record.user_confirmed_at is not None

    def test_confirm_without_extraction_still_works(self, make_confirmed_invoice):
        assert make_confirmed_invoice()["review_status"] == "confirmed"

    def test_deleting_pending_invoice_removes_record(self, auth_client, pending):
        canned(total="1")
        extract(auth_client, pending["invoice_id"])
        auth_client.delete(f"/api/invoices/{pending['invoice_id']}/")
        assert not ExtractionRecord.objects.exists()


class TestDefaultWiring:
    def test_gemini_is_the_configured_service(self):
        from django.conf import settings as real_settings

        # conftest swaps in the stub for tests; base settings point at Gemini.
        from invoiceflow.settings import base

        assert base.EXTRACTION_SERVICE == "services.extraction.GeminiExtractionService"
        assert real_settings.EXTRACTION_SERVICE.endswith("FakeExtractionService")
