"""Tally XML voucher export: GET /api/invoices/export/?format=tally."""

import xml.etree.ElementTree as ET
from datetime import date
from decimal import Decimal
from unittest import mock

import pytest

from apps.export import tally
from apps.invoices.models import Invoice
from apps.parties.models import Party
from apps.workspaces.models import AuditLog

pytestmark = pytest.mark.django_db

TODAY = date(2026, 12, 9)
EXPORT = "/api/invoices/export/"
MANUAL = "/api/invoices/manual/"
OUR_GSTIN = "24AAACR5055K1Z"  # Gujarat; check digit added by the fixture


@pytest.fixture(autouse=True)
def frozen_today():
    with mock.patch("apps.invoices.services.today_in_tz", return_value=TODAY):
        yield


@pytest.fixture
def workspace(user):
    from apps.parties.validators import gstin_check_char

    ws = user.profile.workspace
    ws.gstin = OUR_GSTIN + gstin_check_char(OUR_GSTIN)
    ws.legal_name = "Demo Traders Pvt Ltd"
    ws.save(update_fields=["gstin", "legal_name"])
    return ws


@pytest.fixture
def client_party(workspace):
    return Party.objects.create(workspace=workspace, type="customer", display_name="Kutch Salt")


@pytest.fixture
def supplier(workspace):
    return Party.objects.create(workspace=workspace, type="supplier", display_name="Bharat Steel")


def line(**fields) -> dict:
    return {
        "description": "Detention charges",
        "quantity": "1",
        "unit_price": "20261.72",
        "tax_rate_bps": 1800,
        "tax_type": "igst",
        **fields,
    }


def create(client, party, lines=None, **fields) -> dict:
    body = {
        "direction": "incoming",
        "party_id": str(party.id),
        "invoice_number": "INV-001",
        "invoice_date": "2026-04-01",
        "line_items": lines or [line()],
        **fields,
    }
    response = client.post(MANUAL, body, format="json")
    assert response.status_code == 201, response.json()
    return response.json()["data"]


def export(client, query: str = "") -> ET.Element:
    response = client.get(f"{EXPORT}?format=tally{query}")
    assert response.status_code == 200, response.content[:500]
    assert response["Content-Type"] == "application/xml; charset=utf-8"
    body = response.content
    assert body.startswith(b'<?xml version="1.0" encoding="UTF-8"?>')
    return ET.fromstring(body)


def vouchers(root: ET.Element) -> list[ET.Element]:
    return root.findall("./BODY/IMPORTDATA/REQUESTDATA/TALLYMESSAGE/VOUCHER")


def entries(voucher: ET.Element) -> list[tuple[str, str, str]]:
    """(ledger, ISDEEMEDPOSITIVE, AMOUNT) per ledger entry, in order."""
    return [
        (e.findtext("LEDGERNAME"), e.findtext("ISDEEMEDPOSITIVE"), e.findtext("AMOUNT"))
        for e in voucher.findall("ALLLEDGERENTRIES.LIST")
    ]


def balance(voucher: ET.Element) -> Decimal:
    return sum((Decimal(amount) for _, _, amount in entries(voucher)), Decimal(0))


class TestRupees:
    @pytest.mark.parametrize(
        "paise,text",
        [(0, "0.00"), (5, "0.05"), (2026172, "20261.72"), (-364711, "-3647.11"), (100, "1.00")],
    )
    def test_formats_paise_without_float(self, paise, text):
        assert tally.rupees(paise) == text


class TestEnvelope:
    def test_structure_and_download(self, auth_client, client_party):
        create(auth_client, client_party)
        response = auth_client.get(f"{EXPORT}?format=tally")
        assert response["Content-Disposition"] == 'attachment; filename="tally_export_20261209.xml"'
        assert response["Cache-Control"] == "private, no-store"
        root = ET.fromstring(response.content)
        assert root.tag == "ENVELOPE"
        assert root.findtext("./HEADER/TALLYREQUEST") == "Import Data"
        desc = root.find("./BODY/IMPORTDATA/REQUESTDESC")
        assert desc.findtext("REPORTNAME") == "Vouchers"
        assert desc.findtext("STATICVARIABLES/SVCURRENTCOMPANY") == "Demo Traders Pvt Ltd"
        assert b'<TALLYMESSAGE xmlns:UDF="TallyUDF">' in response.content

    def test_company_parameter(self, auth_client, client_party):
        root = export(auth_client, "&company=  My   Tally Co ")
        assert root.findtext(".//SVCURRENTCOMPANY") == "My Tally Co"

    def test_dash_leaves_the_company_out(self, auth_client):
        root = export(auth_client, "&company=-")
        assert root.find(".//SVCURRENTCOMPANY") is None
        assert root.find(".//STATICVARIABLES") is not None

    def test_company_falls_back_to_the_workspace_name(self, auth_client, workspace):
        workspace.legal_name = ""
        workspace.save(update_fields=["legal_name"])
        assert export(auth_client).findtext(".//SVCURRENTCOMPANY") == workspace.name

    def test_company_too_long(self, auth_client, workspace):
        response = auth_client.get(f"{EXPORT}?format=tally&company={'x' * 101}")
        assert response.status_code == 422
        assert "company" in response.json()["error"]["fields"]

    def test_unknown_format(self, auth_client):
        response = auth_client.get(f"{EXPORT}?format=json")
        assert response.status_code == 422
        assert response.json()["error"]["fields"]["format"] == ["Must be xlsx or tally."]

    def test_empty_export_is_valid(self, auth_client, workspace):
        assert vouchers(export(auth_client)) == []


class TestSalesVoucher:
    def test_the_specs_example(self, auth_client, client_party):
        invoice = create(auth_client, client_party)
        (voucher,) = vouchers(export(auth_client))
        assert voucher.attrib == {
            "REMOTEID": invoice["id"],
            "VCHTYPE": "Sales",
            "ACTION": "Create",
            "OBJVIEW": "Accounting Voucher View",
        }
        assert voucher.findtext("DATE") == "20260401"
        assert voucher.findtext("VOUCHERTYPENAME") == "Sales"
        assert voucher.findtext("VOUCHERNUMBER") == "INV-001"
        assert voucher.findtext("PARTYLEDGERNAME") == "Kutch Salt"
        assert voucher.findtext("NARRATION") == "Invoice INV-001 for Kutch Salt: Detention charges"
        assert voucher.findtext("PERSISTEDVIEW") == "Accounting Voucher View"
        assert voucher.find("CSTFORMISSUETYPE") is not None
        assert voucher.find("REFERENCE") is None
        # 20261.72 + 18% IGST (3647.11) = 23908.83. Tally: debit negative, credit positive.
        assert entries(voucher) == [
            ("Kutch Salt", "Yes", "-23908.83"),
            ("Service Income", "No", "20261.72"),
            ("IGST", "No", "3647.11"),
        ]
        assert balance(voucher) == 0

    def test_party_entry_has_a_bill_reference(self, auth_client, client_party):
        create(auth_client, client_party)
        party_entry = vouchers(export(auth_client))[0].find("ALLLEDGERENTRIES.LIST")
        assert party_entry.findtext("ISPARTYLEDGER") == "Yes"
        bill = party_entry.find("BILLALLOCATIONS.LIST")
        assert (bill.findtext("NAME"), bill.findtext("BILLTYPE"), bill.findtext("AMOUNT")) == (
            "INV-001",
            "New Ref",
            "-23908.83",
        )

    def test_one_income_entry_per_line_and_tax_summed_per_type(self, auth_client, client_party):
        create(
            auth_client,
            client_party,
            lines=[
                line(description="Freight", unit_price="1000.00", tax_type="cgst_sgst"),
                line(
                    description="Handling", unit_price="500.00", quantity="2", tax_type="cgst_sgst"
                ),
                line(description="Docs", unit_price="200.00", tax_rate_bps=0),
            ],
        )
        (voucher,) = vouchers(export(auth_client))
        assert entries(voucher) == [
            ("Kutch Salt", "Yes", "-2560.00"),
            ("Service Income", "No", "1000.00"),
            ("Service Income", "No", "1000.00"),
            ("Service Income", "No", "200.00"),
            ("CGST", "No", "180.00"),
            ("SGST", "No", "180.00"),
        ]
        assert voucher.findtext("NARRATION").endswith(": Freight; Handling; Docs")

    def test_discount_is_taken_off_the_income(self, auth_client, client_party):
        create(auth_client, client_party, lines=[line(unit_price="1000.00", discount_bps=1000)])
        assert entries(vouchers(export(auth_client))[0]) == [
            ("Kutch Salt", "Yes", "-1062.00"),
            ("Service Income", "No", "900.00"),
            ("IGST", "No", "162.00"),
        ]

    def test_gstin_is_included(self, auth_client, client_party):
        client_party.gstin = "27AAPFU0939F1ZV"
        client_party.save()
        create(auth_client, client_party)
        assert vouchers(export(auth_client))[0].findtext("PARTYGSTIN") == "27AAPFU0939F1ZV"

    def test_special_characters_are_escaped(self, auth_client, client_party):
        client_party.display_name = 'R&D <Labs> "One"'
        client_party.save()
        create(auth_client, client_party, lines=[line(description="Tea\x07 & biscuits")])
        response = auth_client.get(f"{EXPORT}?format=tally")
        assert b"R&amp;D &lt;Labs&gt;" in response.content
        voucher = vouchers(ET.fromstring(response.content))[0]
        assert voucher.findtext("PARTYLEDGERNAME") == 'R&D <Labs> "One"'
        assert voucher.findtext("NARRATION").endswith(": Tea & biscuits")


class TestShippingRoundOff:
    def test_party_gets_the_rounded_total_and_round_off_balances(self, auth_client, client_party):
        invoice = create(
            auth_client,
            client_party,
            shipping_details={"port": "Mundra", "invoice_number_prefix": "IMP/26-27/"},
        )
        assert invoice["total"] == "23909.00"
        (voucher,) = vouchers(export(auth_client))
        assert entries(voucher) == [
            ("Kutch Salt", "Yes", "-23909.00"),
            ("Service Income", "No", "20261.72"),
            ("IGST", "No", "3647.11"),
            ("Round Off", "No", "0.17"),
        ]
        assert balance(voucher) == 0
        assert voucher.findtext("VOUCHERNUMBER") == "IMP/26-27/001"

    def test_rounding_down_debits_round_off(self, auth_client, client_party):
        create(
            auth_client,
            client_party,
            lines=[line(unit_price="100.40", tax_rate_bps=0)],
            shipping_details={"port": "Mundra"},
        )
        assert entries(vouchers(export(auth_client))[0]) == [
            ("Kutch Salt", "Yes", "-100.00"),
            ("Service Income", "No", "100.40"),
            ("Round Off", "Yes", "-0.40"),
        ]


class TestPurchaseVoucher:
    def test_bills_are_purchase_vouchers_with_mirrored_signs(self, auth_client, supplier):
        create(auth_client, supplier, direction="outgoing", invoice_number="BS/778")
        (voucher,) = vouchers(export(auth_client))
        assert voucher.get("VCHTYPE") == "Purchase"
        assert voucher.findtext("VOUCHERTYPENAME") == "Purchase"
        assert voucher.findtext("REFERENCE") == "BS/778"
        assert voucher.findtext("REFERENCEDATE") == "20260401"
        assert voucher.findtext("NARRATION") == "Bill BS/778 from Bharat Steel: Detention charges"
        assert entries(voucher) == [
            ("Bharat Steel", "No", "23908.83"),
            ("Purchase", "Yes", "-20261.72"),
            ("IGST", "Yes", "-3647.11"),
        ]
        bill = voucher.find("ALLLEDGERENTRIES.LIST/BILLALLOCATIONS.LIST")
        assert bill.findtext("AMOUNT") == "23908.83"


class TestUploadedInvoice:
    """Uploaded invoices have no lines: income = total - tax, split by the GSTINs."""

    def test_inter_state_tax_is_igst(self, auth_client, make_confirmed_invoice, client_party):
        make_confirmed_invoice(
            party_obj=client_party, total="1180.00", tax_amount="180.00", invoice_date="2026-05-02"
        )
        assert entries(vouchers(export(auth_client))[0]) == [
            ("Kutch Salt", "Yes", "-1180.00"),
            ("Service Income", "No", "1000.00"),
            ("IGST", "No", "180.00"),
        ]

    def test_same_state_tax_is_cgst_and_sgst(
        self, auth_client, make_confirmed_invoice, client_party, workspace
    ):
        client_party.gstin = workspace.gstin  # same state code as the workspace
        client_party.save()
        make_confirmed_invoice(
            party_obj=client_party, total="1180.01", tax_amount="180.01", invoice_date="2026-05-02"
        )
        voucher = vouchers(export(auth_client))[0]
        assert entries(voucher)[1:] == [
            ("Service Income", "No", "1000.00"),
            ("CGST", "No", "90.01"),
            ("SGST", "No", "90.00"),
        ]
        assert balance(voucher) == 0

    def test_without_a_date_it_is_left_out(self, auth_client, make_confirmed_invoice, client_party):
        # (A confirmed invoice always has a party: a DB constraint.)
        dated = make_confirmed_invoice(party_obj=client_party, invoice_date="2026-05-02")
        undated = make_confirmed_invoice(party_obj=client_party, invoice_number="X-2")
        Invoice.objects.filter(pk=undated["id"]).update(invoice_date=None)
        assert [v.get("REMOTEID") for v in vouchers(export(auth_client))] == [dated["id"]]


class TestFilters:
    @pytest.fixture
    def book(self, auth_client, client_party, supplier):
        a = create(auth_client, client_party, invoice_number="A", invoice_date="2026-04-01")
        b = create(auth_client, client_party, invoice_number="B", invoice_date="2026-06-15")
        c = create(
            auth_client,
            supplier,
            invoice_number="C",
            invoice_date="2026-05-01",
            direction="outgoing",
        )
        response = auth_client.post(
            f"/api/invoices/{b['id']}/payments/",
            {"amount": b["total"], "payment_date": "2026-06-20", "method": "upi"},
            format="json",
        )
        assert response.status_code == 201
        return a, b, c

    def numbers(self, client, query):
        return [v.findtext("VOUCHERNUMBER") for v in vouchers(export(client, query))]

    def test_all_in_date_order(self, auth_client, book):
        assert self.numbers(auth_client, "") == ["A", "C", "B"]

    def test_status(self, auth_client, book):
        assert self.numbers(auth_client, "&status=paid") == ["B"]
        assert self.numbers(auth_client, "&status=unpaid") == ["A", "C"]

    def test_date_range(self, auth_client, book):
        assert self.numbers(auth_client, "&from=2026-04-15&to=2026-06-30") == ["C", "B"]

    def test_party_and_direction(self, auth_client, book, supplier):
        assert self.numbers(auth_client, f"&party_id={supplier.id}") == ["C"]
        assert self.numbers(auth_client, "&direction=incoming") == ["A", "B"]

    def test_archived_and_pending_are_left_out(self, auth_client, book, upload):
        auth_client.post(f"/api/invoices/{book[0]['id']}/archive/")
        upload()
        assert self.numbers(auth_client, "") == ["C", "B"]


class TestAccess:
    def test_unauthenticated(self, api_client):
        assert api_client.get(f"{EXPORT}?format=tally").status_code == 401

    def test_other_workspace_sees_nothing(self, auth_client, other_client, client_party):
        create(auth_client, client_party)
        assert vouchers(export(other_client)) == []

    def test_other_workspaces_party_is_unknown(self, other_client, client_party):
        response = other_client.get(f"{EXPORT}?format=tally&party_id={client_party.id}")
        assert response.status_code == 422

    def test_audit_entry(self, auth_client, client_party):
        create(auth_client, client_party)
        export(auth_client, "&status=all")
        entry = AuditLog.objects.get(entity_type="export")
        assert entry.action == "tally_export"
        assert entry.changes == {
            "dataset": "invoices",
            "filters": {"format": "tally", "status": "all"},
            "row_count": 1,
        }
