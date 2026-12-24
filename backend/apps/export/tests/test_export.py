"""Phase 7: invoice list filter coverage, and the streaming CSV exports."""

import csv
import io
from datetime import date, timedelta
from unittest import mock

import pytest

from apps.parties.models import Party

pytestmark = pytest.mark.django_db

TODAY = date(2026, 12, 9)
LIST = "/api/invoices/"
INVOICES_CSV = "/api/export/invoices/csv/"
PAYMENTS_CSV = "/api/export/payments/csv/"


@pytest.fixture(autouse=True)
def frozen_today():
    with mock.patch("apps.invoices.services.today_in_tz", return_value=TODAY):
        yield


def days(n: int) -> str:
    return str(TODAY + timedelta(days=n))


def pay(client, invoice_id, amount, on=None, **extra):
    response = client.post(
        f"/api/invoices/{invoice_id}/payments/",
        {"amount": amount, "payment_date": str(on or TODAY), "method": "upi", **extra},
        format="json",
    )
    assert response.status_code == 201, response.json()


def numbers(client, query: str) -> list[str]:
    response = client.get(LIST + query)
    assert response.status_code == 200, response.json()
    return [row["invoice_number"] for row in response.json()["data"]]


def read_csv(response) -> list[list[str]]:
    assert response.status_code == 200
    body = b"".join(response.streaming_content).decode("utf-8")
    assert body.startswith("﻿")  # BOM so Excel reads UTF-8
    return list(csv.reader(io.StringIO(body.removeprefix("﻿"))))


@pytest.fixture
def acme(user):
    return Party.objects.create(
        workspace=user.profile.workspace, type="customer", display_name="ACME Industries"
    )


@pytest.fixture
def supplier(user):
    return Party.objects.create(
        workspace=user.profile.workspace, type="supplier", display_name="Bharat Steel"
    )


@pytest.fixture
def book(auth_client, make_confirmed_invoice, acme, supplier, upload):
    """A small, varied set of invoices (plus a pending and an archived one)."""
    m = make_confirmed_invoice
    inv = {
        "INV-001": m(
            invoice_number="INV-001",
            total="1000.00",
            invoice_date="2026-01-01",
            due_date=days(-5),
            description="Cotton yarn",
        ),
        "INV-002": m(
            invoice_number="INV-002",
            total="250.00",
            invoice_date="2026-06-30",
            due_date=days(10),
            party_obj=acme,
        ),
        "INV-003": m(
            invoice_number="INV-003",
            total="5000.00",
            invoice_date="2026-07-01",
            due_date=days(-2),
            party_obj=acme,
        ),
        "BILL-01": m(
            invoice_number="BILL-01",
            total="750.00",
            invoice_date="2025-12-31",
            due_date=days(-1),
            direction="outgoing",
            party_obj=supplier,
        ),
    }
    pay(auth_client, inv["INV-003"]["id"], "5000.00")  # paid in full, past due
    pay(auth_client, inv["BILL-01"]["id"], "100.00")  # partially paid
    upload()  # pending_review: never listed or exported
    archived = m(invoice_number="ARCH-1", total="99.00", due_date=days(-9))
    auth_client.post(f"/api/invoices/{archived['id']}/archive/")
    return inv


class TestListFilters:
    def test_search_by_invoice_number(self, auth_client, book):
        assert numbers(auth_client, "?search=INV-001") == ["INV-001"]

    def test_search_by_party_name_case_insensitive(self, auth_client, book):
        assert sorted(numbers(auth_client, "?search=acme")) == ["INV-002", "INV-003"]

    def test_search_by_description(self, auth_client, book):
        assert numbers(auth_client, "?search=cotton YARN") == ["INV-001"]

    def test_party_id(self, auth_client, book, acme):
        assert sorted(numbers(auth_client, f"?party_id={acme.id}")) == ["INV-002", "INV-003"]

    def test_payment_status(self, auth_client, book):
        assert numbers(auth_client, "?payment_status=paid") == ["INV-003"]
        assert sorted(numbers(auth_client, "?payment_status=unpaid")) == ["INV-001", "INV-002"]

    def test_timing_status_overdue(self, auth_client, book):
        # INV-003 is past due but paid, so never overdue; archived ARCH-1 is hidden.
        assert sorted(numbers(auth_client, "?timing_status=overdue")) == ["BILL-01", "INV-001"]

    def test_date_range_inclusive_boundaries(self, auth_client, book):
        assert sorted(numbers(auth_client, "?date_from=2026-01-01&date_to=2026-06-30")) == [
            "INV-001",
            "INV-002",
        ]

    def test_sort_by_total(self, auth_client, book):
        assert numbers(auth_client, "?sort=total_paise") == [
            "INV-002",
            "BILL-01",
            "INV-001",
            "INV-003",
        ]
        assert numbers(auth_client, "?sort=-total_paise") == [
            "INV-003",
            "INV-001",
            "BILL-01",
            "INV-002",
        ]

    def test_sort_by_party_name(self, auth_client, book):
        first, *_rest, last = numbers(auth_client, "?sort=party__display_name")
        assert first in {"INV-002", "INV-003"}  # ACME…
        assert last == "INV-001"  # Sharma Textiles
        assert numbers(auth_client, "?sort=-party__display_name")[0] == "INV-001"

    def test_combined_filters(self, auth_client, book):
        query = "?direction=incoming&payment_status=unpaid&timing_status=overdue"
        assert numbers(auth_client, query) == ["INV-001"]

    def test_pending_and_archived_never_in_default_list(self, auth_client, book):
        listed = numbers(auth_client, "")
        assert sorted(listed) == ["BILL-01", "INV-001", "INV-002", "INV-003"]

    def test_page_size_capped_at_100(self, auth_client, book):
        body = auth_client.get(LIST + "?page_size=500").json()
        assert body["meta"]["page_size"] == 100


class TestInvoiceCsv:
    def test_header_and_content_type(self, auth_client, book):
        response = auth_client.get(INVOICES_CSV)
        assert response["Content-Type"].startswith("text/csv")
        assert response["Content-Disposition"] == 'attachment; filename="invoices_2026-12-09.csv"'
        rows = read_csv(response)
        assert rows[0] == [
            "Invoice Number",
            "Party",
            "Direction",
            "Invoice Date",
            "Due Date",
            "Currency",
            "Subtotal",
            "Discount",
            "Tax Amount",
            "Total",
            "Amount Paid",
            "Outstanding",
            "Overpaid",
            "Payment Status",
            "Timing Status",
            "Review Status",
            "Archived",
            "Notes",
            "Created At",
        ]
        assert sorted(r[0] for r in rows[1:]) == ["BILL-01", "INV-001", "INV-002", "INV-003"]

    def test_row_values(self, auth_client, book):
        rows = {r[0]: r for r in read_csv(auth_client.get(INVOICES_CSV))[1:]}
        bill = rows["BILL-01"]
        assert bill[1:6] == ["Bharat Steel", "outgoing", "2025-12-31", days(-1), "INR"]
        assert bill[6] == ""  # no subtotal -> empty, not "None"
        assert bill[7:13] == ["0.00", "0.00", "750.00", "100.00", "650.00", "0.00"]
        assert bill[13:17] == ["partially_paid", "overdue", "confirmed", "No"]
        assert bill[18].startswith("20") and "+05:30" in bill[18]  # workspace tz (IST)
        paid = rows["INV-003"]
        assert (paid[13], paid[14]) == ("paid", "")  # paid: no timing status
        assert rows["INV-001"][17] == "Cotton yarn"

    def test_amounts_are_decimal_strings(self, auth_client, book):
        rows = read_csv(auth_client.get(INVOICES_CSV))[1:]
        for row in rows:
            for cell in row[7:13]:
                assert cell == "" or (cell.count(".") == 1 and len(cell.split(".")[1]) == 2)
        assert "100000" not in {c for r in rows for c in r}  # never raw paise

    def test_filters_apply(self, auth_client, book):
        incoming = read_csv(auth_client.get(INVOICES_CSV + "?direction=incoming"))[1:]
        assert {r[2] for r in incoming} == {"incoming"}
        paid = read_csv(auth_client.get(INVOICES_CSV + "?payment_status=paid"))[1:]
        assert [r[0] for r in paid] == ["INV-003"]
        sorted_rows = read_csv(auth_client.get(INVOICES_CSV + "?sort=-total_paise"))[1:]
        assert [r[0] for r in sorted_rows][0] == "INV-003"

    def test_archived_view_exports_archived(self, auth_client, book):
        rows = read_csv(auth_client.get(INVOICES_CSV + "?archived=true"))[1:]
        assert [(r[0], r[16]) for r in rows] == [("ARCH-1", "Yes")]

    def test_ignores_pagination(self, auth_client, make_confirmed_invoice):
        for n in range(25):
            make_confirmed_invoice(invoice_number=f"N{n:02}")
        rows = read_csv(auth_client.get(INVOICES_CSV + "?page=2&page_size=5"))[1:]
        assert len(rows) == 25

    def test_formula_injection_neutralised(self, auth_client, make_confirmed_invoice, user):
        evil = Party.objects.create(
            workspace=user.profile.workspace, type="customer", display_name="=HYPERLINK(1)"
        )
        make_confirmed_invoice(
            invoice_number="+SUM(A1)", description="@cmd", party_obj=evil, total="10.00"
        )
        row = read_csv(auth_client.get(INVOICES_CSV))[1]
        assert (row[0], row[1], row[17]) == ("'+SUM(A1)", "'=HYPERLINK(1)", "'@cmd")
        assert row[9] == "10.00"  # numbers are untouched

    def test_invalid_filter_is_422(self, auth_client):
        assert auth_client.get(INVOICES_CSV + "?payment_status=nope").status_code == 422

    def test_empty_export_has_header_only(self, auth_client):
        assert len(read_csv(auth_client.get(INVOICES_CSV))) == 1

    def test_unauthenticated(self, api_client):
        assert api_client.get(INVOICES_CSV).status_code == 401

    def test_cross_workspace(self, other_client, book):
        rows = read_csv(other_client.get(INVOICES_CSV))
        assert rows[1:] == []


class TestPaymentCsv:
    def test_header_rows_and_running_outstanding(self, auth_client, make_confirmed_invoice):
        inv = make_confirmed_invoice(invoice_number="INV-9", total="1000.00")
        pay(auth_client, inv["id"], "300.00", on=TODAY - timedelta(days=5), reference="UTR-1")
        pay(auth_client, inv["id"], "200.00", on=TODAY)
        pay(auth_client, inv["id"], "600.00", on=TODAY, is_overpayment_confirmed=True)
        response = auth_client.get(PAYMENTS_CSV + f"?invoice_id={inv['id']}")
        assert response["Content-Type"].startswith("text/csv")
        assert response["Content-Disposition"] == 'attachment; filename="payments_2026-12-09.csv"'
        rows = read_csv(response)
        assert rows[0] == [
            "Payment ID",
            "Invoice Number",
            "Party",
            "Direction",
            "Payment Date",
            "Method",
            "Amount",
            "Reference",
            "Notes",
            "Invoice Total",
            "Invoice Outstanding After Payment",
            "Created At",
        ]
        body = rows[1:]
        assert [r[6] for r in body] == ["300.00", "200.00", "600.00"]  # oldest first
        assert [r[10] for r in body] == ["700.00", "500.00", "0.00"]  # never negative
        assert body[0][1:6] == ["INV-9", "Sharma Textiles", "incoming", days(-5), "UPI"]
        assert body[0][7] == "UTR-1" and body[0][9] == "1000.00"

    def test_running_outstanding_ignores_date_filter(self, auth_client, make_confirmed_invoice):
        """Filtering by date must not change 'outstanding after payment'."""
        inv = make_confirmed_invoice(total="1000.00")
        pay(auth_client, inv["id"], "400.00", on=TODAY - timedelta(days=30))
        pay(auth_client, inv["id"], "100.00", on=TODAY)
        rows = read_csv(auth_client.get(PAYMENTS_CSV + f"?date_from={TODAY}"))[1:]
        assert [(r[6], r[10]) for r in rows] == [("100.00", "500.00")]

    def test_invoice_filter_exports_only_that_invoice(self, auth_client, make_confirmed_invoice):
        a = make_confirmed_invoice(invoice_number="A", total="100.00")
        b = make_confirmed_invoice(invoice_number="B", total="100.00")
        pay(auth_client, a["id"], "10.00")
        pay(auth_client, b["id"], "20.00")
        rows = read_csv(auth_client.get(PAYMENTS_CSV + f"?invoice_id={a['id']}"))[1:]
        assert [(r[1], r[6]) for r in rows] == [("A", "10.00")]

    def test_direction_party_and_dates(self, auth_client, book, supplier, acme):
        out = read_csv(auth_client.get(PAYMENTS_CSV + "?direction=outgoing"))[1:]
        assert [r[1] for r in out] == ["BILL-01"]
        by_party = read_csv(auth_client.get(PAYMENTS_CSV + f"?party_id={acme.id}"))[1:]
        assert [r[1] for r in by_party] == ["INV-003"]
        none = read_csv(auth_client.get(PAYMENTS_CSV + "?date_to=2026-01-01"))[1:]
        assert none == []

    @pytest.mark.parametrize(
        "query",
        ["?invoice_id=nope", "?direction=sideways", "?date_from=2026-13-01", "?party_id=1"],
    )
    def test_invalid_params(self, auth_client, query):
        assert auth_client.get(PAYMENTS_CSV + query).status_code == 422

    def test_unauthenticated(self, api_client):
        assert api_client.get(PAYMENTS_CSV).status_code == 401

    def test_cross_workspace(self, auth_client, other_client, make_confirmed_invoice):
        inv = make_confirmed_invoice(total="100.00")
        pay(auth_client, inv["id"], "10.00")
        assert read_csv(other_client.get(PAYMENTS_CSV))[1:] == []
        # Asking for another workspace's invoice by id yields nothing, not their data.
        rows = read_csv(other_client.get(PAYMENTS_CSV + f"?invoice_id={inv['id']}"))
        assert rows[1:] == []


class TestExportAudit:
    def test_each_export_is_logged_with_filters_and_row_count(
        self, auth_client, make_confirmed_invoice, acme
    ):
        from apps.workspaces.models import AuditLog

        make_confirmed_invoice(party_obj=acme, invoice_number="A-1")
        make_confirmed_invoice(party_obj=acme, invoice_number="A-2")
        body = read_csv(auth_client.get(INVOICES_CSV + "?search=A-1&status=unpaid"))
        read_csv(auth_client.get(PAYMENTS_CSV))

        entries = AuditLog.objects.filter(entity_type="export").order_by("created_at")
        assert [e.action for e in entries] == ["csv_export", "csv_export"]
        invoices_entry, payments_entry = entries
        assert invoices_entry.changes == {
            "dataset": "invoices",
            "filters": {"search": "A-1", "status": "unpaid"},
            "row_count": len(body) - 1,  # minus the header
        }
        assert invoices_entry.changes["row_count"] == 1
        assert payments_entry.changes == {"dataset": "payments", "filters": {}, "row_count": 0}
        assert invoices_entry.entity_id != payments_entry.entity_id

    def test_rejected_export_is_not_logged(self, auth_client):
        from apps.workspaces.models import AuditLog

        assert auth_client.get(INVOICES_CSV + "?party_id=nope").status_code == 422
        assert not AuditLog.objects.filter(entity_type="export").exists()


INVOICES_XLSX = "/api/invoices/export/"


def read_xlsx(response):
    """(header, rows, sheet) from an .xlsx response."""
    from openpyxl import load_workbook

    assert response.status_code == 200, response.content[:300]
    assert response["Content-Type"] == (
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    )
    sheet = load_workbook(io.BytesIO(response.content)).active
    values = [list(row) for row in sheet.iter_rows(values_only=True)]
    return values[0], values[1:], sheet


class TestInvoiceXlsx:
    def test_header_filename_and_layout(self, auth_client, book):
        response = auth_client.get(INVOICES_XLSX + "?format=xlsx")
        header, rows, sheet = read_xlsx(response)
        assert header == [
            "Invoice No",
            "Invoice Date",
            "Due Date",
            "Client Name",
            "Client GSTIN",
            "Status",
            "HSN/SAC",
            "Subtotal (₹)",
            "CGST (₹)",
            "SGST (₹)",
            "IGST (₹)",
            "Total Tax (₹)",
            "Total Amount (₹)",
            "Amount Paid (₹)",
            "Balance Due (₹)",
        ]
        assert response["Content-Disposition"] == 'attachment; filename="invoices_20261209.xlsx"'
        assert response["Cache-Control"] == "private, no-store"
        assert all(cell.font.bold for cell in sheet[1])
        assert sheet.freeze_panes == "A2"
        assert sheet.column_dimensions["D"].width >= len("ACME Industries")
        # Confirmed, active invoices only, oldest first; pending and archived never appear.
        assert [r[0] for r in rows] == ["BILL-01", "INV-001", "INV-002", "INV-003"]

    def test_format_defaults_to_xlsx(self, auth_client, book):
        _, rows, _ = read_xlsx(auth_client.get(INVOICES_XLSX))
        assert len(rows) == 4

    def test_row_values_in_rupees(self, auth_client, make_confirmed_invoice, acme):
        from datetime import datetime

        acme.gstin = "27AAPFU0939F1ZV"
        acme.save()
        invoice = make_confirmed_invoice(
            party_obj=acme,
            invoice_number="INV-9",
            invoice_date="2026-11-01",
            due_date=days(-3),
            subtotal="1000.00",
            tax_amount="180.50",
            total="1180.50",
        )
        pay(auth_client, invoice["id"], "200.25")
        _, rows, sheet = read_xlsx(auth_client.get(INVOICES_XLSX))
        assert rows == [
            [
                "INV-9",
                datetime(2026, 11, 1),
                datetime(2026, 12, 6),
                "ACME Industries",
                "27AAPFU0939F1ZV",
                "Overdue",
                None,  # uploaded invoice: no lines, so no codes...
                1000,
                None,  # ...and no known CGST/SGST/IGST split
                None,
                None,
                180.5,
                1180.5,
                200.25,
                980.25,
            ]
        ]
        assert sheet["H2"].number_format == "#,##0.00"
        assert sheet["B2"].number_format == "DD-MM-YYYY"

    @pytest.mark.parametrize(
        ("status", "expected"),
        [
            ("all", ["BILL-01", "INV-001", "INV-002", "INV-003"]),
            ("paid", ["INV-003"]),
            ("unpaid", ["BILL-01", "INV-001", "INV-002"]),  # partially paid counts as unpaid
            ("overdue", ["BILL-01", "INV-001"]),  # paid past due is not overdue
        ],
    )
    def test_status_filter(self, auth_client, book, status, expected):
        _, rows, _ = read_xlsx(auth_client.get(f"{INVOICES_XLSX}?status={status}"))
        assert [r[0] for r in rows] == expected

    def test_status_labels(self, auth_client, book):
        _, rows, _ = read_xlsx(auth_client.get(INVOICES_XLSX))
        assert {r[0]: r[5] for r in rows} == {
            "BILL-01": "Overdue",
            "INV-001": "Overdue",
            "INV-002": "Unpaid",
            "INV-003": "Paid",
        }

    def test_date_range_inclusive(self, auth_client, book):
        _, rows, _ = read_xlsx(auth_client.get(INVOICES_XLSX + "?from=2026-01-01&to=2026-06-30"))
        assert [r[0] for r in rows] == ["INV-001", "INV-002"]

    def test_direction_filter(self, auth_client, book):
        _, rows, _ = read_xlsx(auth_client.get(INVOICES_XLSX + "?direction=outgoing"))
        assert [r[0] for r in rows] == ["BILL-01"]

    def test_formula_text_stays_text(self, auth_client, make_confirmed_invoice, user):
        evil = Party.objects.create(
            workspace=user.profile.workspace, type="customer", display_name="=HYPERLINK(1)"
        )
        make_confirmed_invoice(invoice_number="=SUM(A1)", party_obj=evil, total="10.00")
        _, rows, sheet = read_xlsx(auth_client.get(INVOICES_XLSX))
        assert (rows[0][0], rows[0][3]) == ("=SUM(A1)", "=HYPERLINK(1)")
        assert sheet["A2"].data_type == "s" and sheet["D2"].data_type == "s"

    @pytest.mark.parametrize(
        "query",
        [
            "?format=csv",
            "?status=draft",
            "?from=2026-13-01",
            "?from=2026-02-01&to=2026-01-01",
            "?direction=sideways",
        ],
    )
    def test_invalid_params_are_422_json(self, auth_client, query):
        response = auth_client.get(INVOICES_XLSX + query)
        assert response.status_code == 422
        assert response["Content-Type"].startswith("application/json")

    def test_empty_export_has_header_only(self, auth_client):
        header, rows, _ = read_xlsx(auth_client.get(INVOICES_XLSX))
        assert header[0] == "Invoice No" and rows == []

    def test_unauthenticated(self, api_client):
        assert api_client.get(INVOICES_XLSX + "?format=xlsx").status_code == 401

    def test_cross_workspace(self, other_client, book):
        _, rows, _ = read_xlsx(other_client.get(INVOICES_XLSX))
        assert rows == []

    def test_logged_in_audit(self, auth_client, book):
        from apps.workspaces.models import AuditLog

        read_xlsx(auth_client.get(INVOICES_XLSX + "?format=xlsx&status=paid"))
        entry = AuditLog.objects.get(entity_type="export")
        assert entry.action == "xlsx_export"
        assert entry.changes == {
            "dataset": "invoices",
            "filters": {"format": "xlsx", "status": "paid"},
            "row_count": 1,
        }


class TestInvoiceXlsxClientFilter:
    def test_party_filter_and_filename(self, auth_client, book, acme):
        response = auth_client.get(f"{INVOICES_XLSX}?party_id={acme.id}")
        _, rows, _ = read_xlsx(response)
        assert [r[0] for r in rows] == ["INV-002", "INV-003"]
        assert {r[3] for r in rows} == {"ACME Industries"}
        assert response["Content-Disposition"] == (
            'attachment; filename="invoices_ACME_Industries_20261209.xlsx"'
        )

    def test_combines_with_other_filters(self, auth_client, book, acme):
        _, rows, _ = read_xlsx(auth_client.get(f"{INVOICES_XLSX}?party_id={acme.id}&status=paid"))
        assert [r[0] for r in rows] == ["INV-003"]

    def test_archived_party_still_exports(self, auth_client, book, acme):
        acme.is_archived = True
        acme.save()
        _, rows, _ = read_xlsx(auth_client.get(f"{INVOICES_XLSX}?party_id={acme.id}"))
        assert len(rows) == 2

    def test_no_party_keeps_plain_filename(self, auth_client, book):
        response = auth_client.get(f"{INVOICES_XLSX}?party_id=")
        assert response["Content-Disposition"] == 'attachment; filename="invoices_20261209.xlsx"'

    @pytest.mark.parametrize(
        ("name", "expected"),
        [
            ("Sharma & Sons, Pvt. Ltd.", "Sharma_Sons_Pvt._Ltd"),
            ('Evil"/..\\name', "Evil_.._name"),
            ("राम ट्रेडर्स", "client"),
        ],
    )
    def test_filename_is_sanitised(self, name, expected):
        from apps.export.xlsx import export_filename

        party = Party(display_name=name)
        assert export_filename(TODAY, party) == f"invoices_{expected}_20261209.xlsx"

    def test_other_workspace_party_is_422(self, auth_client, other_user, book):
        from apps.workspaces.models import AuditLog

        foreign = Party.objects.create(
            workspace=other_user.profile.workspace, type="customer", display_name="Theirs"
        )
        response = auth_client.get(f"{INVOICES_XLSX}?party_id={foreign.id}")
        assert response.status_code == 422
        assert "Unknown client." in str(response.json())
        assert not AuditLog.objects.filter(entity_type="export").exists()

    def test_invalid_uuid_is_422(self, auth_client):
        assert auth_client.get(f"{INVOICES_XLSX}?party_id=nope").status_code == 422
