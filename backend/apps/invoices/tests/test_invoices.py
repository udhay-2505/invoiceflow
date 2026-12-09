"""Invoice list/detail/update/confirm/delete, duplicates, status and isolation."""

from datetime import date, timedelta
from unittest import mock

import pytest

from apps.documents.models import Document
from apps.invoices.models import Invoice
from apps.parties.models import Party

pytestmark = pytest.mark.django_db

URL = "/api/invoices/"


def detail(invoice_id) -> str:
    return f"{URL}{invoice_id}/"


def confirm(client, invoice_id):
    return client.post(f"{URL}{invoice_id}/confirm/")


@pytest.fixture
def pending_id(upload):
    return upload("pdf").json()["data"]["invoice_id"]


@pytest.fixture
def frozen_today():
    """Pin the workspace 'today' so timing status is deterministic."""
    today = date(2026, 11, 15)
    with mock.patch("apps.invoices.services.today_in_tz", return_value=today):
        yield today


def stored_files(upload_dir) -> list:
    return [p for p in upload_dir.rglob("*") if p.is_file()]


class TestList:
    def test_only_confirmed_invoices_listed(self, auth_client, make_confirmed_invoice, pending_id):
        confirmed = make_confirmed_invoice(invoice_number="INV-1")
        response = auth_client.get(URL)
        assert response.status_code == 200
        body = response.json()
        assert [i["id"] for i in body["data"]] == [confirmed["id"]]
        assert body["meta"] == {"total": 1, "page": 1, "page_size": 20}
        assert pending_id not in {i["id"] for i in body["data"]}

    def test_response_shape(self, auth_client, make_confirmed_invoice, party, frozen_today):
        make_confirmed_invoice(
            invoice_number="INV-7",
            invoice_date="2026-11-01",
            due_date="2026-12-01",
            subtotal="900.00",
            tax_amount="100",
            total="1000",
            description="Cotton fabric",
        )
        item = auth_client.get(URL).json()["data"][0]
        expected_keys = {
            "id", "direction", "invoice_number", "invoice_date", "due_date", "currency",
            "description", "subtotal", "discount", "tax_amount", "total", "review_status",
            "is_duplicate_flag", "party", "documents", "payment_status", "timing_status",
            "amount_paid", "outstanding", "overpaid", "created_at",
        }  # fmt: skip
        assert expected_keys <= set(item)
        assert item["invoice_number"] == "INV-7"
        assert item["invoice_date"] == "2026-11-01"
        assert item["due_date"] == "2026-12-01"
        assert (item["subtotal"], item["discount"], item["tax_amount"], item["total"]) == (
            "900.00",
            "0.00",
            "100.00",
            "1000.00",
        )
        assert item["party"] == {
            "id": str(party.id),
            "display_name": "Sharma Textiles",
            "email": "",
        }
        assert item["documents"][0]["original_filename"] == "invoice.pdf"
        assert (
            item["documents"][0]["file_url"] == f"/api/documents/{item['documents'][0]['id']}/file/"
        )
        assert item["payment_status"] == "unpaid"
        assert item["timing_status"] == "not_due"  # due in 16 days, window is 7
        assert (item["amount_paid"], item["outstanding"], item["overpaid"]) == (
            "0.00",
            "1000.00",
            "0.00",
        )

    def test_filters(self, auth_client, make_confirmed_invoice, party, user):
        other_party = Party.objects.create(
            workspace=user.profile.workspace, type="supplier", display_name="Bharat Steel"
        )
        a = make_confirmed_invoice(invoice_number="INV-100", description="Cotton")
        b = make_confirmed_invoice(
            invoice_number="PO-200", party_obj=other_party, direction="outgoing"
        )

        def ids(query):
            response = auth_client.get(URL + query)
            assert response.status_code == 200, response.json()
            return {i["id"] for i in response.json()["data"]}

        assert ids("?direction=incoming") == {a["id"]}
        assert ids("?direction=outgoing") == {b["id"]}
        assert ids(f"?party_id={other_party.id}") == {b["id"]}
        assert ids("?search=inv-1") == {a["id"]}
        assert ids("?search=cotton") == {a["id"]}
        assert ids("?search=nothing") == set()

    @pytest.mark.parametrize(
        "query", ["?direction=sideways", "?party_id=not-a-uuid", "?sort=password"]
    )
    def test_bad_filters_rejected(self, auth_client, query):
        assert auth_client.get(URL + query).status_code == 422

    def test_sorting(self, auth_client, make_confirmed_invoice):
        make_confirmed_invoice(invoice_number="B", invoice_date="2026-10-01", total="300")
        make_confirmed_invoice(invoice_number="A", invoice_date="2026-11-01", total="100")
        make_confirmed_invoice(invoice_number="C", total="200")  # no invoice date

        def numbers(sort):
            response = auth_client.get(f"{URL}?sort={sort}")
            assert response.status_code == 200
            return [i["invoice_number"] for i in response.json()["data"]]

        assert numbers("-invoice_date") == ["A", "B", "C"]  # missing dates last
        assert numbers("invoice_number") == ["A", "B", "C"]
        assert numbers("-invoice_number") == ["C", "B", "A"]
        assert numbers("total_paise") == ["A", "C", "B"]
        assert numbers("-total") == ["B", "C", "A"]
        assert numbers("due_date")  # accepted

    def test_pagination(self, auth_client, make_confirmed_invoice):
        for n in range(3):
            make_confirmed_invoice(invoice_number=f"N{n}")
        body = auth_client.get(f"{URL}?page_size=2&page=2&sort=invoice_number").json()
        assert body["meta"] == {"total": 3, "page": 2, "page_size": 2}
        assert [i["invoice_number"] for i in body["data"]] == ["N2"]

    def test_unauthenticated(self, api_client):
        assert api_client.get(URL).status_code == 401

    def test_no_create_endpoint(self, auth_client):
        response = auth_client.post(URL, {"direction": "incoming"}, format="json")
        assert response.status_code == 405


class TestStatus:
    @pytest.mark.parametrize(
        ("due_offset", "timing"),
        [(-1, "overdue"), (0, "due_soon"), (7, "due_soon"), (8, "not_due"), (None, "no_due_date")],
    )
    def test_unpaid_timing_status_in_list_and_detail(
        self, auth_client, make_confirmed_invoice, frozen_today, due_offset, timing
    ):
        due = None if due_offset is None else str(frozen_today + timedelta(days=due_offset))
        fields = {"due_date": due} if due else {}
        invoice = make_confirmed_invoice(**fields)
        listed = auth_client.get(URL).json()["data"][0]
        single = auth_client.get(detail(invoice["id"])).json()["data"]
        for body in (listed, single):
            assert body["payment_status"] == "unpaid"
            assert body["timing_status"] == timing
            assert body["outstanding"] == "1000.00"
        assert listed["display_badge"] == single["display_badge"]

    def test_detail_includes_day_counts(self, auth_client, make_confirmed_invoice, frozen_today):
        invoice = make_confirmed_invoice(due_date=str(frozen_today - timedelta(days=3)))
        body = auth_client.get(detail(invoice["id"])).json()["data"]
        assert body["days_overdue"] == 3
        assert body["display_badge"] == "overdue"

    def test_uses_workspace_timezone(self, auth_client, make_confirmed_invoice, user):
        workspace = user.profile.workspace
        workspace.timezone = "Pacific/Kiritimati"
        workspace.save()
        with mock.patch("apps.invoices.services.today_in_tz", return_value=date(2026, 1, 2)) as m:
            make_confirmed_invoice(due_date="2026-01-01")
            body = auth_client.get(URL).json()["data"][0]
        m.assert_called_with("Pacific/Kiritimati")
        assert body["timing_status"] == "overdue"

    def test_pending_without_total_has_null_status(self, auth_client, pending_id):
        body = auth_client.get(detail(pending_id)).json()["data"]
        assert body["review_status"] == "pending_review"
        assert body["total"] is None
        assert body["payment_status"] is None and body["timing_status"] is None


class TestDetailAndUpdate:
    def test_detail_works_for_pending(self, auth_client, pending_id):
        response = auth_client.get(detail(pending_id))
        assert response.status_code == 200
        body = response.json()["data"]
        assert body["review_status"] == "pending_review"
        assert len(body["documents"]) == 1
        assert body["party"] is None
        assert body["invoice_number"] is None

    def test_update_all_fields(self, auth_client, pending_id, party):
        response = auth_client.put(
            detail(pending_id),
            {
                "party_id": str(party.id),
                "direction": "outgoing",
                "invoice_number": "  INV-9  ",
                "invoice_date": "2026-11-01",
                "due_date": "2026-11-30",
                "currency": "usd",
                "description": "Consulting",
                "subtotal": "1,000.00",
                "discount": "50",
                "tax_amount": "180.005",  # rounds half up
                "total": "1130.01",
            },
            format="json",
        )
        assert response.status_code == 200, response.json()
        body = response.json()["data"]
        assert body["invoice_number"] == "INV-9"
        assert body["currency"] == "USD"
        assert body["direction"] == "outgoing"
        assert (body["subtotal"], body["discount"], body["tax_amount"], body["total"]) == (
            "1000.00",
            "50.00",
            "180.01",
            "1130.01",
        )
        invoice = Invoice.objects.get(pk=pending_id)
        assert invoice.total_paise == 113001 and invoice.tax_amount_paise == 18001
        assert invoice.review_status == "pending_review"  # PUT never confirms

    def test_partial_update_keeps_other_fields(self, auth_client, pending_id):
        auth_client.put(detail(pending_id), {"invoice_number": "X1", "total": "10"}, format="json")
        auth_client.put(detail(pending_id), {"description": "note"}, format="json")
        invoice = Invoice.objects.get(pk=pending_id)
        assert (invoice.invoice_number, invoice.total_paise, invoice.description) == (
            "X1",
            1000,
            "note",
        )

    def test_blank_values_clear_fields(self, auth_client, pending_id):
        auth_client.put(
            detail(pending_id),
            {"invoice_number": "X1", "subtotal": "5", "discount": "2"},
            format="json",
        )
        auth_client.put(
            detail(pending_id),
            {"invoice_number": "", "subtotal": "", "discount": None},
            format="json",
        )
        invoice = Invoice.objects.get(pk=pending_id)
        assert invoice.invoice_number is None  # blank stored as NULL
        assert invoice.subtotal_paise is None
        assert invoice.discount_paise == 0

    def test_review_status_cannot_be_set(self, auth_client, pending_id):
        auth_client.put(
            detail(pending_id),
            {"review_status": "confirmed", "is_duplicate_flag": True},
            format="json",
        )
        invoice = Invoice.objects.get(pk=pending_id)
        assert invoice.review_status == "pending_review"
        assert invoice.is_duplicate_flag is False

    def test_due_before_invoice_date_rejected(self, auth_client, pending_id):
        response = auth_client.put(
            detail(pending_id),
            {"invoice_date": "2026-11-10", "due_date": "2026-11-01"},
            format="json",
        )
        assert response.status_code == 422
        assert "due_date" in response.json()["error"]["fields"]

    def test_due_date_checked_against_stored_invoice_date(self, auth_client, pending_id):
        auth_client.put(detail(pending_id), {"invoice_date": "2026-11-10"}, format="json")
        response = auth_client.put(detail(pending_id), {"due_date": "2026-11-09"}, format="json")
        assert response.status_code == 422

    def test_party_from_other_workspace_is_403(self, auth_client, pending_id, other_user):
        foreign = Party.objects.create(
            workspace=other_user.profile.workspace, type="customer", display_name="Not yours"
        )
        response = auth_client.put(detail(pending_id), {"party_id": str(foreign.id)}, format="json")
        assert response.status_code == 403
        assert Invoice.objects.get(pk=pending_id).party_id is None

    def test_unknown_party_is_422(self, auth_client, pending_id):
        response = auth_client.put(
            detail(pending_id),
            {"party_id": "00000000-0000-0000-0000-000000000000"},
            format="json",
        )
        assert response.status_code == 422

    @pytest.mark.parametrize(
        ("field", "value"),
        [
            ("total", "0"),
            ("total", "-5"),
            ("subtotal", "-1"),
            ("discount", "abc"),
            ("tax_amount", "1e5"),
            ("total", 12.5),  # floats are rejected; amounts are decimal strings
            ("total", "1" * 20),
            ("currency", "RUPEES"),
            ("currency", "12"),
            ("direction", "sideways"),
            ("invoice_date", "2026-02-30"),
            ("invoice_number", "x" * 101),
        ],
    )
    def test_invalid_values_rejected(self, auth_client, pending_id, field, value):
        response = auth_client.put(detail(pending_id), {field: value}, format="json")
        assert response.status_code == 422
        assert field in response.json()["error"]["fields"]

    def test_confirmed_invoice_can_be_edited_but_keeps_requirements(
        self, auth_client, make_confirmed_invoice
    ):
        invoice = make_confirmed_invoice()
        ok = auth_client.put(detail(invoice["id"]), {"total": "2500.50"}, format="json")
        assert ok.status_code == 200
        assert ok.json()["data"]["total"] == "2500.50"
        assert ok.json()["data"]["review_status"] == "confirmed"
        for field in ("total", "party_id"):
            response = auth_client.put(detail(invoice["id"]), {field: None}, format="json")
            assert response.status_code == 422
            assert field in response.json()["error"]["fields"]


class TestConfirm:
    def test_missing_total_rejected(self, auth_client, pending_id, party):
        auth_client.put(detail(pending_id), {"party_id": str(party.id)}, format="json")
        response = confirm(auth_client, pending_id)
        assert response.status_code == 422
        assert "total" in response.json()["error"]["fields"]
        assert Invoice.objects.get(pk=pending_id).review_status == "pending_review"

    def test_missing_party_rejected(self, auth_client, pending_id):
        auth_client.put(detail(pending_id), {"total": "100"}, format="json")
        response = confirm(auth_client, pending_id)
        assert response.status_code == 422
        assert "party_id" in response.json()["error"]["fields"]

    def test_reports_all_missing_fields(self, auth_client, pending_id):
        fields = confirm(auth_client, pending_id).json()["error"]["fields"]
        assert {"total", "party_id"} <= set(fields)

    def test_success(self, auth_client, pending_id, party):
        auth_client.put(
            detail(pending_id), {"party_id": str(party.id), "total": "500"}, format="json"
        )
        response = confirm(auth_client, pending_id)
        assert response.status_code == 200
        body = response.json()["data"]
        assert body["review_status"] == "confirmed"
        assert body["duplicate_warning"] is False
        assert body["payment_status"] == "unpaid"
        assert Invoice.objects.get(pk=pending_id).review_status == "confirmed"
        assert pending_id in {i["id"] for i in auth_client.get(URL).json()["data"]}

    def test_confirm_twice_is_409(self, auth_client, make_confirmed_invoice):
        invoice = make_confirmed_invoice()
        assert confirm(auth_client, invoice["id"]).status_code == 409

    def test_other_workspace_cannot_confirm(self, other_client, pending_id):
        assert confirm(other_client, pending_id).status_code == 403


class TestDuplicates:
    def test_same_number_party_total_warns(self, make_confirmed_invoice):
        first = make_confirmed_invoice(invoice_number="INV-1", total="1000")
        second = make_confirmed_invoice(invoice_number="INV-1", total="1000.00")
        assert first["duplicate_warning"] is False
        assert second["duplicate_warning"] is True
        assert second["duplicate_invoice_ids"] == [first["id"]]
        assert second["review_status"] == "confirmed"  # warn-only
        assert Invoice.objects.get(pk=second["id"]).is_duplicate_flag is True

    @pytest.mark.parametrize(
        "change", [{"invoice_number": "INV-2"}, {"total": "999.99"}, {"invoice_number": ""}]
    )
    def test_different_number_or_total_or_blank_number_is_not_duplicate(
        self, make_confirmed_invoice, change
    ):
        base = {"invoice_number": "INV-1", "total": "1000"}
        make_confirmed_invoice(**base)
        if change.get("invoice_number") == "":
            make_confirmed_invoice(invoice_number="", total="1000")
            assert (
                make_confirmed_invoice(invoice_number="", total="1000")["duplicate_warning"]
                is False
            )
            return
        assert make_confirmed_invoice(**{**base, **change})["duplicate_warning"] is False

    def test_different_party_is_not_duplicate(self, make_confirmed_invoice, user):
        other_party = Party.objects.create(
            workspace=user.profile.workspace, type="customer", display_name="Other"
        )
        make_confirmed_invoice(invoice_number="INV-1")
        assert (
            make_confirmed_invoice(invoice_number="INV-1", party_obj=other_party)[
                "duplicate_warning"
            ]
            is False
        )

    def test_pending_invoices_do_not_count(
        self, auth_client, upload, party, make_confirmed_invoice
    ):
        pending = upload().json()["data"]["invoice_id"]
        auth_client.put(
            detail(pending),
            {"party_id": str(party.id), "total": "1000", "invoice_number": "INV-1"},
            format="json",
        )
        assert make_confirmed_invoice(invoice_number="INV-1")["duplicate_warning"] is False

    def test_other_workspace_invoices_do_not_count(
        self, make_confirmed_invoice, other_client, other_user
    ):
        theirs = Party.objects.create(
            workspace=other_user.profile.workspace, type="customer", display_name="Sharma"
        )
        make_confirmed_invoice(client=other_client, party_obj=theirs, invoice_number="INV-1")
        assert make_confirmed_invoice(invoice_number="INV-1")["duplicate_warning"] is False

    def test_flag_refreshed_when_confirmed_invoice_edited(
        self, auth_client, make_confirmed_invoice
    ):
        make_confirmed_invoice(invoice_number="INV-1")
        second = make_confirmed_invoice(invoice_number="INV-1")
        auth_client.put(detail(second["id"]), {"invoice_number": "INV-2"}, format="json")
        assert Invoice.objects.get(pk=second["id"]).is_duplicate_flag is False


class TestDelete:
    def test_pending_invoice_deleted_with_documents_and_files(
        self, auth_client, pending_id, upload_dir
    ):
        assert len(stored_files(upload_dir)) == 1
        response = auth_client.delete(detail(pending_id))
        assert response.status_code == 200
        assert response.json()["data"] == {"id": pending_id, "deleted_documents": 1}
        assert not Invoice.objects.filter(pk=pending_id).exists()
        assert not Document.objects.exists()
        assert stored_files(upload_dir) == []

    def test_confirmed_invoice_with_payments_cannot_be_deleted(
        self, auth_client, make_confirmed_invoice, upload_dir
    ):
        # Lifecycle rule: confirmed invoices are deletable only while they have no payments.
        invoice = make_confirmed_invoice()
        auth_client.post(
            f"/api/invoices/{invoice['id']}/payments/",
            {"amount": "10.00", "payment_date": "2026-12-01", "method": "cash"},
            format="json",
        )
        response = auth_client.delete(detail(invoice["id"]))
        assert response.status_code == 409
        assert Invoice.objects.filter(pk=invoice["id"]).exists()
        assert len(stored_files(upload_dir)) == 1

    def test_other_workspace_cannot_delete(self, other_client, pending_id, upload_dir):
        assert other_client.delete(detail(pending_id)).status_code == 403
        assert Invoice.objects.filter(pk=pending_id).exists()
        assert len(stored_files(upload_dir)) == 1

    def test_party_with_invoices_cannot_be_hard_deleted(
        self, auth_client, make_confirmed_invoice, party
    ):
        make_confirmed_invoice()
        response = auth_client.delete(f"/api/parties/{party.id}/?hard=true")
        assert response.status_code == 409
        assert "Archive" in response.json()["error"]["message"]
        assert Party.objects.filter(pk=party.id).exists()


class TestWorkspaceIsolation:
    def test_cannot_list_read_or_edit_other_workspace_invoices(
        self, auth_client, other_client, make_confirmed_invoice, pending_id
    ):
        confirmed = make_confirmed_invoice()
        assert other_client.get(URL).json()["data"] == []
        for invoice_id in (confirmed["id"], pending_id):
            assert other_client.get(detail(invoice_id)).status_code == 403
            response = other_client.put(detail(invoice_id), {"total": "1"}, format="json")
            assert response.status_code == 403
        assert Invoice.objects.get(pk=confirmed["id"]).total_paise == 100000

    def test_cannot_read_other_workspace_documents(self, other_client, make_confirmed_invoice):
        invoice = make_confirmed_invoice()
        document_id = invoice["documents"][0]["id"]
        assert other_client.get(f"/api/documents/{document_id}/file/").status_code == 403

    def test_filter_by_foreign_party_returns_nothing(
        self, other_client, make_confirmed_invoice, party
    ):
        make_confirmed_invoice()
        response = other_client.get(f"{URL}?party_id={party.id}")
        assert response.json()["data"] == []


class TestDatabaseConstraints:
    def _invoice(self, user, **fields):
        fields.setdefault("direction", "incoming")
        return Invoice.objects.create(workspace=user.profile.workspace, created_by=user, **fields)

    @pytest.mark.parametrize(
        "fields",
        [
            {"direction": "sideways"},
            {"total_paise": 0},
            {"total_paise": -1},
            {"subtotal_paise": -1},
            {"discount_paise": -1},
            {"tax_amount_paise": -1},
            {"review_status": "draft"},
            {"review_status": "confirmed"},  # confirmed without party/total
        ],
    )
    def test_check_constraints(self, user, fields):
        from django.db import IntegrityError

        with pytest.raises(IntegrityError):
            self._invoice(user, **fields)

    def test_pending_invoice_may_have_no_total(self, user):
        assert self._invoice(user).total_paise is None


class TestCascades:
    def test_deleting_a_workspace_cascades_through_invoices(self, make_confirmed_invoice, user):
        """invoices.party is RESTRICT, not PROTECT: parties with invoices can't be deleted
        directly, but removing the whole workspace must still work."""
        make_confirmed_invoice()
        workspace = user.profile.workspace
        workspace.delete()
        assert not Invoice.objects.exists()
        assert not Party.objects.exists()
        assert not Document.objects.exists()
