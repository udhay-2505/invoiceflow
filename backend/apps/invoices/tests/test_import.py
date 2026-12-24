"""Excel import of invoices: template, preview, confirm."""

import io
import json
from datetime import date, datetime

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from openpyxl import Workbook, load_workbook

from apps.invoices.models import Invoice
from apps.parties.models import Party
from apps.payments.models import Payment
from apps.workspaces.models import AuditLog, WorkspaceMembership

pytestmark = pytest.mark.django_db

BASE = "/api/invoices/import"
HEADER = [
    "Invoice No*", "Invoice Date* (DD-MM-YYYY)", "Due Date (DD-MM-YYYY)", "Party Name*",
    "Direction", "Line Item Description*", "HSN/SAC", "Qty*", "Unit Price (₹)*", "Tax %",
    "Tax Type (IGST/CGST+SGST)", "Status (paid/unpaid/partial)", "Amount Paid (₹)",
]  # fmt: skip
KEYS = ["number", "date", "due", "party", "direction", "description", "hsn", "qty", "price",
        "tax", "tax_type", "status", "paid"]  # fmt: skip


def line(**cells):
    defaults = {"number": "INV-100", "date": "24-07-2026", "party": "Sharma Textiles",
                "description": "Consulting", "qty": 1, "price": 1000, "tax": 18}  # fmt: skip
    values = {**defaults, **cells}
    return [values.get(key, "") for key in KEYS]


def xlsx(rows, header=HEADER) -> SimpleUploadedFile:
    workbook = Workbook()
    sheet = workbook.active
    sheet.append(header)
    for row in rows:
        sheet.append(row)
    out = io.BytesIO()
    workbook.save(out)
    return SimpleUploadedFile("invoices.xlsx", out.getvalue())


def preview(client, rows):
    response = client.post(f"{BASE}/preview/", {"file": xlsx(rows)}, format="multipart")
    assert response.status_code == 200, response.json()
    return response.json()["data"]


def confirm(client, rows, decisions=None):
    data = {"file": xlsx(rows)}
    if decisions is not None:
        data["decisions"] = json.dumps(decisions)
    response = client.post(f"{BASE}/confirm/", data, format="multipart")
    assert response.status_code == 200, response.json()
    return response.json()["data"]


def make_invoice(**fields) -> Invoice:
    """A confirmed invoice, created by the workspace's owner."""
    membership = WorkspaceMembership.objects.filter(workspace=fields["workspace"]).first()
    defaults = {
        "direction": "incoming",
        "review_status": "confirmed",
        "created_by": membership.user,
    }
    return Invoice.objects.create(**{**defaults, **fields})


def errors(entry) -> dict:
    return {(e["row"], e["column"]): e["message"] for e in entry["errors"]}


class TestTemplate:
    def test_download(self, auth_client):
        response = auth_client.get(f"{BASE}/template/")
        assert response.status_code == 200
        assert 'filename="invoices_template.xlsx"' in response["Content-Disposition"]
        sheet = load_workbook(io.BytesIO(response.content))["Invoices"]
        assert [c.value for c in sheet[1]] == HEADER
        assert sheet["A2"].value == "INV-0001"

    def test_untouched_template_imports_nothing(self, auth_client):
        response = auth_client.post(
            f"{BASE}/preview/",
            {"file": SimpleUploadedFile("t.xlsx", auth_client.get(f"{BASE}/template/").content)},
            format="multipart",
        )
        assert response.status_code == 422


class TestPreview:
    def test_rows_group_into_invoices(self, auth_client, party):
        data = preview(
            auth_client,
            [
                line(due="23-08-2026", hsn="998311", tax_type="CGST+SGST", status="partial",
                     paid="500"),
                line(number="INV-100", date="", party="", description="Travel", qty=2,
                     price="250.50", tax=""),
                line(number="INV-101", date=datetime(2026, 7, 25), party="sharma textiles",
                     direction="outgoing", price="₹1,234.56", tax="5%"),
            ],
        )  # fmt: skip
        assert data["counts"] == {"new": 2, "duplicate": 0, "error": 0}
        assert data["row_count"] == 3
        first, second = data["invoices"]
        assert first["invoice_number"] == "INV-100"
        assert first["rows"] == [2, 3]
        assert first["party"] == {"id": str(party.id), "name": "Sharma Textiles"}
        assert (first["invoice_date"], first["due_date"]) == ("2026-07-24", "2026-08-23")
        assert first["direction"] == "incoming"
        # 1000 + 18% = 1180.00, plus 2 x 250.50 untaxed = 501.00
        assert [ln["line_total"] for ln in first["lines"]] == ["1180.00", "501.00"]
        assert first["lines"][0]["tax_type"] == "cgst_sgst"
        assert first["lines"][0]["hsn_sac"] == "998311"
        assert first["total"] == "1681.00"
        assert (first["amount_paid"], first["payment_status"]) == ("500.00", "partially_paid")
        assert second["invoice_date"] == "2026-07-25"
        assert second["direction"] == "outgoing"
        assert second["lines"][0]["unit_price"] == "1234.56"
        assert second["lines"][0]["tax_percent"] == "5"
        assert not Invoice.objects.exists()

    def test_iso_dates_accepted(self, auth_client, party):
        entry = preview(auth_client, [line(date="2026-07-24", due="2026-08-01")])["invoices"][0]
        assert (entry["invoice_date"], entry["due_date"]) == ("2026-07-24", "2026-08-01")

    @pytest.mark.parametrize(
        ("cells", "column", "message"),
        [
            ({"date": ""}, "invoice_date", "Enter the invoice date."),
            ({"date": "31-02-2026"}, "invoice_date", "isn't a date"),
            ({"due": "01-07-2026"}, "due_date", "before the invoice date"),
            ({"party": ""}, "party_name", "Enter the party's name."),
            ({"party": "Nobody Ltd"}, "party_name", "No party called 'Nobody Ltd'"),
            ({"direction": "sideways"}, "direction", "incoming or outgoing"),
            ({"description": ""}, "description", "Enter a description."),
            ({"qty": ""}, "quantity", "Enter the quantity."),
            ({"qty": 0}, "quantity", ""),
            ({"price": ""}, "unit_price", "Enter the unit price."),
            ({"price": "abc"}, "unit_price", ""),
            ({"tax": "eighteen"}, "tax_percent", "percentage"),
            ({"tax": "120"}, "tax_percent", "between 0 and 100"),
            ({"tax": "2.555"}, "tax_percent", "2 decimals"),
            ({"tax_type": "VAT"}, "tax_type", "IGST or CGST+SGST"),
            ({"hsn": "99-83"}, "hsn_sac", "Use letters and digits only"),
            ({"status": "maybe"}, "status", "paid, unpaid or partial"),
            ({"paid": "5000"}, "amount_paid", "More than the invoice total (1180.00)"),
            ({"status": "partial"}, "amount_paid", "Enter the Amount Paid"),
            ({"status": "paid", "paid": "100"}, "status", "isn't the total"),
            ({"status": "unpaid", "paid": "100"}, "status", "Unpaid, but"),
            ({"status": "partial", "paid": "1180"}, "status", "between 0 and the total"),
            ({"price": 0}, "unit_price", "more than 0"),
        ],
    )
    def test_errors(self, auth_client, party, cells, column, message):
        entry = preview(auth_client, [line(**cells)])["invoices"][0]
        assert entry["status"] == "error"
        assert message in errors(entry)[(2, column)]

    def test_missing_number(self, auth_client, party):
        entry = preview(auth_client, [line(number="")])["invoices"][0]
        assert errors(entry)[(2, "invoice_number")] == "Enter the invoice number."

    def test_conflicting_header_values(self, auth_client, party):
        entry = preview(auth_client, [line(), line(date="25-07-2026", description="More")])[
            "invoices"
        ][0]
        assert errors(entry)[(3, "invoice_date")] == "Invoice Date differs from row 2 (24-07-2026)."

    def test_party_matching(self, auth_client, party, other_user):
        Party.objects.create(
            workspace=party.workspace, type="customer", display_name="Twin", is_archived=False
        )
        Party.objects.create(workspace=party.workspace, type="customer", display_name="twin")
        Party.objects.create(
            workspace=party.workspace, type="customer", display_name="Gone", is_archived=True
        )
        Party.objects.create(
            workspace=other_user.profile.workspace, type="customer", display_name="Theirs"
        )
        invoices = preview(
            auth_client,
            [line(number="A", party="Twin"), line(number="B", party="Gone"),
             line(number="C", party="Theirs")],
        )["invoices"]  # fmt: skip
        assert "2 parties are called" in errors(invoices[0])[(2, "party_name")]
        assert "archived" in errors(invoices[1])[(3, "party_name")]
        assert "No party called" in errors(invoices[2])[(4, "party_name")]

    def test_status_paid_means_paid_in_full(self, auth_client, party):
        entry = preview(auth_client, [line(status="paid")])["invoices"][0]
        assert (entry["amount_paid"], entry["payment_status"]) == ("1180.00", "paid")

    def test_duplicates(self, auth_client, party):
        existing = make_invoice(
            workspace=party.workspace,
            party=party,
            direction="incoming",
            invoice_number="INV-100",
            invoice_date=date(2026, 7, 1),
            total_paise=50000,
            review_status="confirmed",
        )
        entry = preview(auth_client, [line()])["invoices"][0]
        assert entry["status"] == "duplicate"
        assert entry["match"] == {
            "id": str(existing.id),
            "invoice_number": "INV-100",
            "total": "500.00",
            "amount_paid": "0.00",
            "can_update": True,
            "reason": None,
        }

    def test_bills_match_per_supplier(self, auth_client, party):
        other = Party.objects.create(
            workspace=party.workspace, type="supplier", display_name="Other Supplier"
        )
        make_invoice(
            workspace=party.workspace,
            party=other,
            direction="outgoing",
            invoice_number="101",
            invoice_date=date(2026, 7, 1),
            total_paise=50000,
            review_status="confirmed",
        )
        entry = preview(auth_client, [line(number="101", direction="outgoing")])["invoices"][0]
        assert entry["status"] == "new"  # same number, different supplier
        entry = preview(auth_client, [line(number="101", direction="incoming")])["invoices"][0]
        assert entry["status"] == "new"  # same number, other direction

    def test_update_blocked_when_payments_exceed(self, auth_client, party, user):
        existing = make_invoice(
            workspace=party.workspace,
            party=party,
            direction="incoming",
            invoice_number="INV-100",
            invoice_date=date(2026, 7, 1),
            total_paise=500000,
            review_status="confirmed",
        )
        Payment.objects.create(
            workspace=party.workspace, invoice=existing, amount_paise=300000,
            payment_date=date(2026, 7, 2), method="upi", created_by=user,
        )  # fmt: skip
        entry = preview(auth_client, [line()])["invoices"][0]
        assert entry["match"]["can_update"] is False
        assert "3000.00 is already paid" in entry["match"]["reason"]
        summary = confirm(auth_client, [line()], {"INV-100": "update"})
        assert (summary["updated"], summary["skipped"]) == (0, 1)


class TestConfirm:
    def test_creates_invoices_with_lines_and_payments(self, auth_client, party, user):
        summary = confirm(
            auth_client,
            [
                line(due="23-08-2026", hsn="998311", status="partial", paid="500"),
                line(description="Travel", qty=2, price="250.50", tax=""),
                line(number="INV-101", status="paid"),
                line(number="INV-102"),
            ],
        )
        assert {k: summary[k] for k in ("created", "updated", "skipped", "errors")} == {
            "created": 3,
            "updated": 0,
            "skipped": 0,
            "errors": 0,
        }
        invoice = Invoice.objects.get(invoice_number="INV-100")
        assert invoice.workspace_id == user.profile.workspace.id
        assert invoice.review_status == "confirmed"
        assert invoice.total_paise == 168100
        assert [li.description for li in invoice.line_items.order_by("position")] == [
            "Consulting",
            "Travel",
        ]
        assert invoice.line_items.get(position=0).hsn_sac_code == "998311"
        payment = Payment.objects.get(invoice=invoice)
        assert (payment.amount_paise, payment.payment_date, payment.method) == (
            50000,
            date(2026, 7, 24),
            "other",
        )
        # Status is derived from the payments, never stored.
        detail = auth_client.get(f"/api/invoices/{invoice.id}/").json()["data"]
        assert detail["payment_status"] == "partially_paid"
        paid = Invoice.objects.get(invoice_number="INV-101")
        assert auth_client.get(f"/api/invoices/{paid.id}/").json()["data"]["payment_status"] == (
            "paid"
        )
        assert not Payment.objects.filter(invoice__invoice_number="INV-102").exists()

        audit = AuditLog.objects.get(entity_id=invoice.id, action="created")
        assert audit.changes["source"] == "excel_import"
        assert audit.changes["line_count"] == 2
        assert AuditLog.objects.filter(action="payment_added").count() == 2

    def test_update_replaces_lines_and_adds_the_payment_difference(self, auth_client, party, user):
        existing = make_invoice(
            workspace=party.workspace,
            party=party,
            direction="incoming",
            invoice_number="INV-100",
            invoice_date=date(2026, 7, 1),
            total_paise=50000,
            review_status="confirmed",
        )
        Payment.objects.create(
            workspace=party.workspace, invoice=existing, amount_paise=20000,
            payment_date=date(2026, 7, 2), method="upi", created_by=user,
        )  # fmt: skip
        summary = confirm(
            auth_client,
            [line(date="05-07-2026", price=2000, tax=0, paid="500")],
            {"INV-100": "update"},
        )
        assert summary["updated"] == 1
        existing.refresh_from_db()
        assert (existing.total_paise, existing.invoice_date) == (200000, date(2026, 7, 5))
        assert existing.line_items.count() == 1
        assert sorted(
            Payment.objects.filter(invoice=existing).values_list("amount_paise", flat=True)
        ) == [
            20000,
            30000,
        ]
        audit = AuditLog.objects.get(entity_id=existing.id, action="updated")
        assert audit.changes["total_paise"] == {"before": "500.00", "after": "2000.00"}
        assert audit.changes["source"] == "excel_import"

    def test_duplicate_skipped_by_default(self, auth_client, party):
        make_invoice(
            workspace=party.workspace,
            party=party,
            direction="incoming",
            invoice_number="INV-100",
            invoice_date=date(2026, 7, 1),
            total_paise=50000,
            review_status="confirmed",
        )
        summary = confirm(auth_client, [line(), line(number="INV-200")])
        assert (summary["created"], summary["skipped"]) == (1, 1)
        assert Invoice.objects.get(invoice_number="INV-100").total_paise == 50000

    def test_error_invoices_are_not_imported(self, auth_client, party):
        summary = confirm(auth_client, [line(), line(number="BAD", party="Nobody")])
        assert (summary["created"], summary["errors"]) == (1, 1)
        assert not Invoice.objects.filter(invoice_number="BAD").exists()

    def test_member_cannot_import(self, auth_client, party, make_user, user):
        from rest_framework.test import APIClient

        from apps.workspaces.models import WorkspaceMembership

        member = make_user(email="member@example.com", workspace_name="Member's own")
        WorkspaceMembership.objects.create(workspace=party.workspace, user=member, role="member")
        client = APIClient()
        client.force_login(member)
        client.post(
            "/api/workspaces/switch/", {"workspace_id": str(party.workspace.id)}, format="json"
        )
        response = client.post(f"{BASE}/confirm/", {"file": xlsx([line()])}, format="multipart")
        assert response.status_code == 403
        assert not Invoice.objects.exists()

    def test_other_workspaces_invoices_are_never_touched(self, auth_client, party, other_user):
        their_party = Party.objects.create(
            workspace=other_user.profile.workspace, type="customer", display_name="Sharma Textiles"
        )
        theirs = make_invoice(
            workspace=other_user.profile.workspace,
            party=their_party,
            direction="incoming",
            invoice_number="INV-100",
            invoice_date=date(2026, 7, 1),
            total_paise=50000,
            review_status="confirmed",
        )
        assert preview(auth_client, [line()])["invoices"][0]["status"] == "new"
        confirm(auth_client, [line()], {"INV-100": "update"})
        theirs.refresh_from_db()
        assert theirs.total_paise == 50000
        mine = Invoice.objects.get(invoice_number="INV-100", workspace=party.workspace)
        assert mine.party_id == party.id

    def test_imported_number_is_skipped_by_auto_numbering(self, auth_client, party):
        confirm(auth_client, [line(number="INV-0001")])
        response = auth_client.get("/api/invoices/next-number/?direction=incoming")
        assert response.json()["data"]["invoice_number"] == "INV-0002"
