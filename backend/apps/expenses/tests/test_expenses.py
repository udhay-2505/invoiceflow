"""Phase 16: expenses, receipts, summary, roles."""

from datetime import timedelta

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from rest_framework.test import APIClient

from apps.expenses.models import Expense, ExpenseReceipt
from apps.invoices.services import workspace_today
from apps.parties.models import Party
from apps.workspaces.models import AuditLog, WorkspaceMembership
from conftest import sample_file
from services.storage import get_storage_backend

pytestmark = pytest.mark.django_db


@pytest.fixture
def workspace(user):
    return user.profile.workspace


@pytest.fixture
def role_client(make_user, workspace):
    def _client(role: str):
        other = make_user(email=f"{role}@example.com", workspace_name=f"{role} own")
        WorkspaceMembership.objects.create(workspace=workspace, user=other, role=role)
        client = APIClient()
        client.force_login(other)
        client.post("/api/workspaces/switch/", {"workspace_id": str(workspace.id)}, format="json")
        return client

    return _client


def create(client, **overrides):
    payload = {
        "title": "Flight to Pune",
        "category": "travel",
        "amount": "1000.50",
        "tax": "180.09",
        "date": "2026-12-05",
        "payment_method": "upi",
        "vendor_name": "IndiGo",
        **overrides,
    }
    return client.post("/api/expenses/", payload, format="json")


def upload(client, expense_id, file):
    return client.post(f"/api/expenses/{expense_id}/receipts/", {"file": file}, format="multipart")


# --- create / update ---------------------------------------------------------------------------


class TestCreate:
    def test_paise_and_total_computed(self, auth_client, workspace):
        response = create(auth_client)
        assert response.status_code == 201, response.json()
        data = response.json()["data"]
        assert (data["amount"], data["tax"], data["total"]) == ("1000.50", "180.09", "1180.59")
        expense = Expense.objects.get()
        assert (expense.amount_paise, expense.tax_paise, expense.total_paise) == (
            100050,
            18009,
            118059,
        )
        assert expense.workspace_id == workspace.id
        assert data["category_label"] == "Travel & Transport" and data["receipt_count"] == 0
        assert data["created_by_name"] == "Asha Rao"
        entry = AuditLog.objects.get(action="expense_created")
        assert entry.changes["total"] == "1180.59"

    def test_tax_defaults_to_zero_and_client_total_is_ignored(self, auth_client):
        payload = {
            "title": "Pens",
            "category": "office_supplies",
            "amount": "250",
            "date": "2026-12-01",
            "payment_method": "cash",
            "total": "999999.00",
        }
        data = auth_client.post("/api/expenses/", payload, format="json").json()["data"]
        assert (data["tax"], data["total"]) == ("0.00", "250.00")

    @pytest.mark.parametrize(
        ("field", "value"),
        [("amount", "0"), ("amount", "-5"), ("amount", "abc"), ("tax", "-1"), ("date", ""),
         ("title", "  "), ("category", "yachts"), ("payment_method", "barter")],
    )  # fmt: skip
    def test_validation(self, auth_client, field, value):
        response = create(auth_client, **{field: value})
        assert response.status_code == 422
        assert field in response.json()["error"]["fields"]

    def test_float_amount_rejected(self, auth_client):
        assert create(auth_client, amount=10.5).status_code == 422

    def test_vendor_gstin_validated(self, auth_client):
        assert create(auth_client, vendor_gstin="27AAPFU0939F1ZV").status_code == 201
        assert create(auth_client, vendor_gstin="NOTAGSTIN").status_code == 422

    def test_party_only_when_billable(self, auth_client, workspace):
        party = Party.objects.create(workspace=workspace, type="customer", display_name="Zenith")
        data = create(auth_client, is_billable=True, party_id=str(party.id)).json()["data"]
        assert data["party"] == {"id": str(party.id), "name": "Zenith"}
        data = create(auth_client, is_billable=False, party_id=str(party.id)).json()["data"]
        assert data["party"] is None

    def test_party_from_other_workspace_rejected(self, auth_client, other_user):
        theirs = Party.objects.create(
            workspace=other_user.profile.workspace, type="customer", display_name="Theirs"
        )
        response = create(auth_client, is_billable=True, party_id=str(theirs.id))
        assert response.status_code == 422 and "party_id" in response.json()["error"]["fields"]

    def test_patch_recomputes_total(self, auth_client):
        expense_id = create(auth_client).json()["data"]["id"]
        response = auth_client.patch(f"/api/expenses/{expense_id}/", {"tax": "0"}, format="json")
        assert response.status_code == 200
        assert response.json()["data"]["total"] == "1000.50"
        response = auth_client.patch(
            f"/api/expenses/{expense_id}/", {"amount": "2000"}, format="json"
        )
        assert response.json()["data"]["total"] == "2000.00"
        assert Expense.objects.get().total_paise == 200000
        entry = AuditLog.objects.filter(action="expense_updated").order_by("created_at").last()
        assert entry.changes["amount"] == {"before": "1000.50", "after": "2000.00"}

    def test_put_not_allowed(self, auth_client):
        expense_id = create(auth_client).json()["data"]["id"]
        assert auth_client.put(f"/api/expenses/{expense_id}/", {}, format="json").status_code == 405


# --- roles + scoping ---------------------------------------------------------------------------


class TestRoles:
    def test_member_cannot_post(self, role_client):
        assert create(role_client("member")).status_code == 403
        assert not Expense.objects.exists()

    def test_admin_can_post(self, role_client):
        assert create(role_client("admin")).status_code == 201

    def test_member_can_read_but_not_change(self, auth_client, role_client):
        expense_id = create(auth_client).json()["data"]["id"]
        member = role_client("member")
        assert member.get("/api/expenses/").json()["meta"]["total"] == 1
        assert member.get(f"/api/expenses/{expense_id}/").status_code == 200
        assert member.get("/api/expenses/summary/").status_code == 200
        assert (
            member.patch(f"/api/expenses/{expense_id}/", {"title": "x"}, format="json").status_code
            == 403
        )
        assert member.delete(f"/api/expenses/{expense_id}/").status_code == 403
        assert upload(member, expense_id, sample_file("png")).status_code == 403

    def test_other_workspace_is_404(self, auth_client, other_client):
        expense_id = create(auth_client).json()["data"]["id"]
        assert other_client.get(f"/api/expenses/{expense_id}/").status_code == 404
        assert other_client.get("/api/expenses/").json()["meta"]["total"] == 0


# --- receipts ---------------------------------------------------------------------------------


class TestReceipts:
    def test_valid_upload(self, auth_client):
        expense_id = create(auth_client).json()["data"]["id"]
        response = upload(auth_client, expense_id, sample_file("png", name="bill.png"))
        assert response.status_code == 201, response.json()
        data = response.json()["data"]
        assert data["file_name"] == "bill.png" and data["mime_type"] == "image/png"
        receipt = ExpenseReceipt.objects.get()
        assert get_storage_backend().local_path(receipt.storage_path).exists()
        detail = auth_client.get(f"/api/expenses/{expense_id}/").json()["data"]
        assert detail["receipt_count"] == 1 and detail["receipts"][0]["id"] == data["id"]
        entry = AuditLog.objects.get(action="receipt_uploaded")
        assert entry.changes["file_name"] == "bill.png"
        download = auth_client.get(data["download_url"])
        assert download.status_code == 200 and download["Content-Type"] == "image/png"
        assert b"".join(download.streaming_content).startswith(b"\x89PNG")

    def test_missing_receipt_file_is_404_not_500(self, auth_client):
        expense_id = create(auth_client).json()["data"]["id"]
        data = upload(auth_client, expense_id, sample_file("png")).json()["data"]
        get_storage_backend().local_path(ExpenseReceipt.objects.get().storage_path).unlink()
        response = auth_client.get(data["download_url"])
        assert response.status_code == 404
        assert response.json()["error"]["code"] == "file_missing"

    @pytest.mark.parametrize("kind", ["pdf", "jpg", "webp"])
    def test_other_allowed_types(self, auth_client, kind):
        expense_id = create(auth_client).json()["data"]["id"]
        assert upload(auth_client, expense_id, sample_file(kind)).status_code == 201

    def test_too_large_is_400(self, auth_client, settings):
        assert settings.MAX_UPLOAD_SIZE_BYTES == 10_485_760  # the hard 10 MB limit
        expense_id = create(auth_client).json()["data"]["id"]
        png = sample_file("png").read()
        big = SimpleUploadedFile(
            "big.png", png + b"\x00" * (10_485_760 - len(png) + 1), "image/png"
        )
        response = upload(auth_client, expense_id, big)
        assert response.status_code == 400
        assert "too large" in response.json()["error"]["message"]
        assert not ExpenseReceipt.objects.exists()

    def test_invalid_mime_is_400(self, auth_client):
        expense_id = create(auth_client).json()["data"]["id"]
        # a GIF / a Word file renamed to .png: sniffed, not trusted by name
        for file in (
            sample_file("gif"),
            sample_file("docx", name="sneaky.png", content_type="image/png"),
        ):
            response = upload(auth_client, expense_id, file)
            assert response.status_code == 400
            assert response.json()["error"]["code"] == "invalid_file"
        assert not ExpenseReceipt.objects.exists()

    def test_missing_file_is_400(self, auth_client):
        expense_id = create(auth_client).json()["data"]["id"]
        assert (
            auth_client.post(
                f"/api/expenses/{expense_id}/receipts/", {}, format="multipart"
            ).status_code
            == 400
        )

    def test_delete_receipt_removes_file(self, auth_client, django_capture_on_commit_callbacks):
        expense_id = create(auth_client).json()["data"]["id"]
        receipt_id = upload(auth_client, expense_id, sample_file("png")).json()["data"]["id"]
        path = get_storage_backend().local_path(ExpenseReceipt.objects.get().storage_path)
        with django_capture_on_commit_callbacks(execute=True):
            response = auth_client.delete(f"/api/expenses/{expense_id}/receipts/{receipt_id}/")
        assert response.status_code == 204
        assert not ExpenseReceipt.objects.exists() and not path.exists()
        assert AuditLog.objects.filter(action="receipt_deleted").exists()

    def test_receipt_of_another_expense_rejected(self, auth_client):
        first = create(auth_client).json()["data"]["id"]
        second = create(auth_client).json()["data"]["id"]
        receipt_id = upload(auth_client, first, sample_file("png")).json()["data"]["id"]
        response = auth_client.delete(f"/api/expenses/{second}/receipts/{receipt_id}/")
        assert response.status_code == 422
        assert ExpenseReceipt.objects.exists()

    def test_delete_expense_removes_receipt_files(
        self, auth_client, django_capture_on_commit_callbacks
    ):
        expense_id = create(auth_client).json()["data"]["id"]
        upload(auth_client, expense_id, sample_file("png"))
        upload(auth_client, expense_id, sample_file("pdf"))
        paths = [
            get_storage_backend().local_path(r.storage_path) for r in ExpenseReceipt.objects.all()
        ]
        assert all(p.exists() for p in paths)
        with django_capture_on_commit_callbacks(execute=True):
            assert auth_client.delete(f"/api/expenses/{expense_id}/").status_code == 204
        assert not Expense.objects.exists() and not ExpenseReceipt.objects.exists()
        assert not any(p.exists() for p in paths)
        entry = AuditLog.objects.get(action="expense_deleted")
        assert entry.changes["receipts_deleted"] == 2


# --- list filters ------------------------------------------------------------------------------


class TestList:
    def test_filters_and_ordering(self, auth_client, workspace):
        create(
            auth_client,
            title="Flight",
            category="travel",
            amount="5000",
            tax="0",
            date="2026-11-20",
        )
        create(
            auth_client,
            title="Taxi",
            category="travel",
            amount="300",
            tax="0",
            date="2026-12-02",
            vendor_name="Uber",
        )
        create(
            auth_client,
            title="Figma",
            category="software",
            amount="1200",
            tax="216",
            date="2026-12-03",
            payment_method="credit_card",
        )

        def titles(q):
            return [e["title"] for e in auth_client.get(f"/api/expenses/?{q}").json()["data"]]

        assert titles("") == ["Figma", "Taxi", "Flight"]  # -date default
        assert titles("category=travel") == ["Taxi", "Flight"]
        assert titles("date_from=2026-12-01&date_to=2026-12-31") == ["Figma", "Taxi"]
        assert titles("category=travel&date_from=2026-12-01") == ["Taxi"]
        assert titles("payment_method=credit_card") == ["Figma"]
        assert titles("search=uber") == ["Taxi"]
        assert titles("ordering=-total") == ["Flight", "Figma", "Taxi"]
        assert titles("ordering=total_paise") == ["Taxi", "Figma", "Flight"]
        assert titles("ordering=date") == ["Flight", "Taxi", "Figma"]
        response = auth_client.get("/api/expenses/?category=travel")
        assert response.json()["meta"]["total"] == 2
        assert response.json()["meta"]["total_amount"] == "5300.00"

    def test_bad_filters_are_422(self, auth_client):
        for q in ("category=nope", "date_from=12/01/2026", "ordering=title", "is_billable=maybe",
                  "date_from=2026-12-10&date_to=2026-12-01"):  # fmt: skip
            assert auth_client.get(f"/api/expenses/?{q}").status_code == 422, q

    def test_billable_and_party_filters(self, auth_client, workspace):
        party = Party.objects.create(workspace=workspace, type="customer", display_name="Zenith")
        create(auth_client, title="Billable", is_billable=True, party_id=str(party.id))
        create(auth_client, title="Own cost")
        q = auth_client.get("/api/expenses/?is_billable=true").json()["data"]
        assert [e["title"] for e in q] == ["Billable"]
        q = auth_client.get(f"/api/expenses/?party_id={party.id}").json()["data"]
        assert [e["title"] for e in q] == ["Billable"]

    def test_pagination_20(self, auth_client):
        for i in range(21):
            create(auth_client, title=f"E{i}")
        response = auth_client.get("/api/expenses/").json()
        assert len(response["data"]) == 20 and response["meta"]["total"] == 21


# --- summary -----------------------------------------------------------------------------------


class TestSummary:
    def test_current_month_totals(self, auth_client, workspace):
        today = workspace_today(workspace)
        this_month = today.replace(day=1)
        last_month = this_month - timedelta(days=1)
        older = last_month.replace(day=1) - timedelta(days=1)
        create(
            auth_client,
            category="travel",
            amount="1000",
            tax="180",
            date=this_month.isoformat(),
            vendor_name="IndiGo",
        )
        create(
            auth_client,
            category="travel",
            amount="500",
            tax="0",
            date=today.isoformat(),
            vendor_name="Uber",
        )
        create(
            auth_client,
            category="software",
            amount="2000",
            tax="360",
            date=today.isoformat(),
            vendor_name="IndiGo",
        )
        create(auth_client, category="rent", amount="30000", tax="0", date=last_month.isoformat())
        create(auth_client, category="meals", amount="99", tax="0", date=older.isoformat())

        data = auth_client.get("/api/expenses/summary/").json()["data"]
        assert data["total_this_month"] == "4040.00"  # 1180 + 500 + 2360
        assert data["total_last_month"] == "30000.00"
        assert data["date_from"] == this_month.isoformat()
        assert data["period_total"] == "4040.00" and data["period_count"] == 3
        assert data["by_category"] == [
            {
                "category": "software",
                "label": "Software & Subscriptions",
                "total": "2360.00",
                "count": 1,
            },
            {"category": "travel", "label": "Travel & Transport", "total": "1680.00", "count": 2},
        ]
        assert data["top_vendors"][0] == {"vendor_name": "IndiGo", "total": "3540.00", "count": 2}

    def test_custom_range(self, auth_client):
        create(auth_client, category="rent", amount="100", tax="0", date="2025-01-10")
        data = auth_client.get(
            "/api/expenses/summary/?date_from=2025-01-01&date_to=2025-01-31"
        ).json()["data"]
        assert data["by_category"][0]["total"] == "100.00" and data["period_count"] == 1

    def test_scoped_to_workspace(self, auth_client, other_client, workspace):
        create(auth_client, date=workspace_today(workspace).isoformat())
        data = other_client.get("/api/expenses/summary/").json()["data"]
        assert data["total_this_month"] == "0.00" and data["by_category"] == []
