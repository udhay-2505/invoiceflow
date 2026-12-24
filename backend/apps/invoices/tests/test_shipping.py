"""Shipping invoices: details, derived fields, round-off, amount in words and the PDF."""

import io
from datetime import date

import pytest
from pypdf import PdfReader

from apps.invoices.models import Invoice, ShippingDetails
from apps.invoices.shipping import financial_year, roundoff_for
from utils.words import amount_in_words, number_in_words

pytestmark = pytest.mark.django_db

MANUAL = "/api/invoices/manual/"
OUR_GSTIN = "24AAACR5055K1Z5"  # Gujarat, valid check digit set by the fixture below


def line(**fields) -> dict:
    return {
        "description": "Container handling",
        "quantity": "1",
        "unit_price": "20262.20",
        "tax_rate_bps": 1800,
        **fields,
    }


SHIPPING = {
    "consignee_name": "Kutch Salt Works",
    "consignee_address": "Plot 12, Sector 8\nGandhidham",
    "consignee_gstin": "",
    "port": "Mundra",
    "vessel_flight": "MSC AURORA V.24E",
    "weight": "154.752 MTS",
    "containers_count": "6 CONT",
    "cargo_description": "Industrial salt",
    "be_number": "BE-7781",
    "bl_number": "MEDU1234567",
    "doc_number": "DOC-55",
    "transport_from": "Mundra Port",
    "transport_to": "Gandhidham",
    "container_numbers": ["eghu8299816", " MSCU 1234567 ", ""],
    "invoice_number_prefix": "IMP/26-27/",
    "signatory_name": "R. Patel",
    "signatory_designation": "Partner",
    "jurisdiction": "Subject to Gandhidham jurisdiction",
    "bank_account_name": "Demo Logistics",
    "bank_account_number": "1234 5678 9012",
    "bank_account_type": "CURRENT A/C",
    "bank_ifsc": "hdfc0001234",
    "bank_address": "HDFC Bank, Gandhidham",
}


@pytest.fixture
def gujarat(user):
    from apps.parties.validators import gstin_check_char

    workspace = user.profile.workspace
    workspace.gstin = OUR_GSTIN[:14] + gstin_check_char(OUR_GSTIN[:14])
    workspace.save(update_fields=["gstin"])
    return workspace


def create(client, party, shipping=SHIPPING, lines=None, **fields):
    body = {
        "direction": "incoming",
        "party_id": str(party.id),
        "invoice_date": "2026-07-24",
        "line_items": lines or [line()],
        **fields,
    }
    if shipping is not None:
        body["shipping_details"] = shipping
    response = client.post(MANUAL, body, format="json")
    assert response.status_code == 201, response.json()
    return response.json()["data"]


def pdf_text(client, invoice_id) -> str:
    response = client.get(f"/api/invoices/{invoice_id}/pdf/")
    assert response.status_code == 200
    reader = PdfReader(io.BytesIO(response.content))
    return " ".join(" ".join(page.extract_text() for page in reader.pages).split())


class TestWords:
    @pytest.mark.parametrize(
        ("rupees", "words"),
        [
            (0, "Zero"),
            (1, "One"),
            (9, "Nine"),
            (19, "Nineteen"),
            (100, "One Hundred"),
            (109, "One Hundred and Nine"),
            (23_909, "Twenty Three Thousand Nine Hundred and Nine"),
            (23_009, "Twenty Three Thousand and Nine"),
            (1_00_000, "One Lakh"),
            (1_00_005, "One Lakh and Five"),
            (1_23_456, "One Lakh Twenty Three Thousand Four Hundred and Fifty Six"),
            (99_99_999, "Ninety Nine Lakh Ninety Nine Thousand Nine Hundred and Ninety Nine"),
            (1_00_00_000, "One Crore"),
            (
                12_34_56_789,
                "Twelve Crore Thirty Four Lakh Fifty Six Thousand Seven Hundred and Eighty Nine",
            ),
            (100_00_00_000, "One Hundred Crore"),
        ],
    )
    def test_indian_system(self, rupees, words):
        assert number_in_words(rupees) == words

    def test_amount_in_words(self):
        assert amount_in_words(1_23_456_00) == (
            "One Lakh Twenty Three Thousand Four Hundred and Fifty Six Rupees Only"
        )
        assert (
            amount_in_words(2_390_900) == "Twenty Three Thousand Nine Hundred and Nine Rupees Only"
        )
        assert amount_in_words(100) == "One Rupee Only"
        assert amount_in_words(2_390_860) == (
            "Twenty Three Thousand Nine Hundred and Eight Rupees and Sixty Paise Only"
        )

    def test_rejects_negative(self):
        with pytest.raises(ValueError):
            amount_in_words(-1)


class TestDerived:
    @pytest.mark.parametrize(
        ("day", "fy"),
        [
            (date(2026, 7, 24), "2026-27"),
            (date(2027, 3, 31), "2026-27"),
            (date(2027, 4, 1), "2027-28"),
            (date(2099, 12, 1), "2099-00"),
            (None, ""),
        ],
    )
    def test_financial_year(self, day, fy):
        assert financial_year(day) == fy

    @pytest.mark.parametrize(
        ("total", "roundoff"),
        [(2390860, 40), (2390850, 50), (2390849, -49), (2390800, 0), (1, -1), (99, 1)],
    )
    def test_roundoff_to_nearest_rupee(self, total, roundoff):
        assert roundoff_for(total) == roundoff
        assert (total + roundoff) % 100 == 0


class TestApi:
    def test_create_shipping_invoice(self, auth_client, party, gujarat):
        data = create(auth_client, party)
        assert data["invoice_type"] == "shipping"
        details = data["shipping_details"]
        assert details["financial_year"] == "2026-27"
        assert (details["state_code"], details["state"]) == ("24", "Gujarat")
        assert details["container_numbers"] == ["EGHU8299816", "MSCU1234567"]
        assert details["bank_ifsc"] == "HDFC0001234"
        assert details["bank_account_number"] == "123456789012"
        # 20262.20 + 18% = 23909.396 -> line total 23909.40; rounded to 23909.00
        assert details["roundoff_amount"] == "-0.40"
        assert data["total"] == "23909.00"
        assert data["tax_amount"] == "3647.20"  # tax itself unchanged
        stored = ShippingDetails.objects.get(invoice_id=data["id"])
        assert stored.roundoff_amount == -40  # integer paise

    def test_standard_invoice_unchanged(self, auth_client, party, gujarat):
        data = create(auth_client, party, shipping=None)
        assert (data["invoice_type"], data["shipping_details"]) == ("standard", None)
        assert data["total"] == "23909.40"  # no rounding

    def test_list_shows_type_without_extra_queries(self, auth_client, party, gujarat):
        from django.db import connection
        from django.test.utils import CaptureQueriesContext

        create(auth_client, party)
        create(auth_client, party, shipping=None)
        with CaptureQueriesContext(connection) as one:
            auth_client.get("/api/invoices/")
        for _ in range(3):
            create(auth_client, party)
        with CaptureQueriesContext(connection) as many:
            rows = auth_client.get("/api/invoices/").json()["data"]
        assert sorted(row["invoice_type"] for row in rows) == ["shipping"] * 4 + ["standard"]
        assert len(many) == len(one)

    def test_consignee_state_from_gstin(self, auth_client, party, gujarat):
        data = create(auth_client, party, shipping={"consignee_gstin": "27aapfu0939f1zv"})
        details = data["shipping_details"]
        assert details["consignee_gstin"] == "27AAPFU0939F1ZV"
        assert (details["consignee_state_code"], details["consignee_state"]) == (
            "27",
            "Maharashtra",
        )

    def test_changing_the_consignee_gstin_moves_its_state(self, auth_client, party, gujarat):
        data = create(auth_client, party, shipping={"consignee_gstin": "27AAPFU0939F1ZV"})
        response = auth_client.put(
            f"/api/invoices/{data['id']}/shipping/",
            {"consignee_gstin": "29AABCG7788K1ZT", "state": "Typed", "state_code": "07"},
            format="json",
        )
        details = response.json()["data"]["shipping_details"]
        assert (details["consignee_state_code"], details["consignee_state"]) == ("29", "Karnataka")
        # The workspace GSTIN (Gujarat) wins over typed values.
        assert (details["state_code"], details["state"]) == ("24", "Gujarat")

    def test_without_workspace_gstin_state_code_is_as_entered(self, auth_client, party):
        data = create(auth_client, party, shipping={"state_code": "24"})
        assert (data["shipping_details"]["state_code"], data["shipping_details"]["state"]) == (
            "24",
            "Gujarat",
        )

    @pytest.mark.parametrize(
        ("field", "value"),
        [
            ("consignee_gstin", "27AAPFU0939F1ZX"),
            ("bank_ifsc", "HDFC123"),
            ("container_numbers", ["OK123", "BAD/ONE"]),
            ("port", "x" * 201),
        ],
    )
    def test_validation(self, auth_client, party, field, value):
        response = auth_client.post(
            MANUAL,
            {
                "direction": "incoming",
                "party_id": str(party.id),
                "invoice_date": "2026-07-24",
                "line_items": [line()],
                "shipping_details": {field: value},
            },
            format="json",
        )
        assert response.status_code == 422
        assert f"shipping_details.{field}" in response.json()["error"]["fields"]
        assert not Invoice.objects.exists()

    def test_put_creates_updates_and_delete_removes(self, auth_client, party, gujarat):
        invoice = create(auth_client, party, shipping=None)
        url = f"/api/invoices/{invoice['id']}/shipping/"
        response = auth_client.put(url, {"port": "Kandla"}, format="json")
        assert response.status_code == 200, response.json()
        data = response.json()["data"]
        assert (data["invoice_type"], data["total"]) == ("shipping", "23909.00")
        assert data["shipping_details"]["port"] == "Kandla"

        response = auth_client.put(url, {"vessel_flight": "MV Sea"}, format="json")
        details = response.json()["data"]["shipping_details"]
        assert (details["port"], details["vessel_flight"]) == ("Kandla", "MV Sea")  # partial

        response = auth_client.delete(url)
        assert response.status_code == 200
        data = response.json()["data"]
        assert (data["invoice_type"], data["total"]) == ("standard", "23909.40")
        assert auth_client.delete(url).status_code == 404

    def test_derived_fields_are_not_accepted(self, auth_client, party):
        invoice = create(auth_client, party, shipping=None)
        response = auth_client.put(
            f"/api/invoices/{invoice['id']}/shipping/",
            {"roundoff_amount": "5.00", "financial_year": "1999-00"},
            format="json",
        )
        assert response.status_code == 422
        assert set(response.json()["error"]["fields"]) == {"roundoff_amount", "financial_year"}

    def test_line_edits_recompute_roundoff(self, auth_client, party, gujarat):
        invoice = create(auth_client, party)
        response = auth_client.put(
            f"/api/invoices/{invoice['id']}/line-items/",
            {"line_items": [line(unit_price="100.00")]},  # 118.00 exactly
            format="json",
        )
        assert response.status_code == 200, response.json()
        data = auth_client.get(f"/api/invoices/{invoice['id']}/").json()["data"]
        assert (data["total"], data["shipping_details"]["roundoff_amount"]) == ("118.00", "0.00")

    def test_paying_the_rounded_total_settles_it(self, auth_client, party, gujarat):
        invoice = create(auth_client, party)
        response = auth_client.post(
            f"/api/invoices/{invoice['id']}/payments/",
            {"amount": "23909.00", "payment_date": "2026-07-30", "method": "upi"},
            format="json",
        )
        assert response.status_code == 201, response.json()
        data = auth_client.get(f"/api/invoices/{invoice['id']}/").json()["data"]
        assert data["payment_status"] == "paid"

    def test_changing_the_date_moves_the_financial_year(self, auth_client, party):
        invoice = create(auth_client, party)
        response = auth_client.put(
            f"/api/invoices/{invoice['id']}/", {"invoice_date": "2027-04-02"}, format="json"
        )
        assert response.status_code == 200, response.json()
        assert response.json()["data"]["shipping_details"]["financial_year"] == "2027-28"

    def test_workspace_scoping(self, auth_client, other_client, party):
        invoice = create(auth_client, party)
        url = f"/api/invoices/{invoice['id']}/shipping/"
        assert other_client.put(url, {"port": "X"}, format="json").status_code == 403
        assert other_client.delete(url).status_code == 403
        assert ShippingDetails.objects.get().port == "Mundra"

    def test_changes_are_audited(self, auth_client, party):
        from apps.workspaces.models import AuditLog

        invoice = create(auth_client, party, shipping=None)
        auth_client.put(
            f"/api/invoices/{invoice['id']}/shipping/", {"port": "Kandla"}, format="json"
        )
        entry = AuditLog.objects.filter(entity_id=invoice["id"], action="updated").get()
        assert entry.changes["invoice_type"] == {"before": "standard", "after": "shipping"}
        assert entry.changes["port"] == {"before": None, "after": "Kandla"}


class TestWorkspaceDefaults:
    BANK = {
        "bank_account_name": "Acme Traders",
        "bank_account_number": "50200012345678",
        "bank_account_type": "Current",
        "bank_ifsc": "HDFC0004321",
        "bank_address": "HDFC Bank, Ahmedabad",
    }

    @pytest.fixture
    def banked(self, user):
        workspace = user.profile.workspace
        for field, value in self.BANK.items():
            setattr(workspace, field, value)
        workspace.save()
        return workspace

    def test_new_shipping_invoice_copies_the_workspace_bank(self, auth_client, party, banked):
        data = create(auth_client, party, shipping={"port": "Mundra"})
        details = data["shipping_details"]
        assert {field: details[field] for field in self.BANK} == self.BANK

    def test_invoice_values_override_and_are_kept(self, auth_client, party, banked):
        data = create(auth_client, party, shipping={"bank_ifsc": "SBIN0000001"})
        details = data["shipping_details"]
        assert details["bank_ifsc"] == "SBIN0000001"
        assert details["bank_account_name"] == ""  # any bank field sent: used exactly as sent

        banked.bank_ifsc = "ICIC0000002"  # later workspace changes don't touch it
        banked.save()
        response = auth_client.put(
            f"/api/invoices/{data['id']}/shipping/", {"port": "Kandla"}, format="json"
        )
        assert response.json()["data"]["shipping_details"]["bank_ifsc"] == "SBIN0000001"

    def test_put_on_a_standard_invoice_copies_the_bank(self, auth_client, party, banked):
        invoice = create(auth_client, party, shipping=None)
        response = auth_client.put(
            f"/api/invoices/{invoice['id']}/shipping/", {"port": "Kandla"}, format="json"
        )
        assert response.json()["data"]["shipping_details"]["bank_ifsc"] == "HDFC0004321"

    def test_pdf_prints_the_workspace_terms(self, auth_client, party, user):
        workspace = user.profile.workspace
        workspace.terms_and_conditions = "1. Net 15.\n2. Interest at 18% p.a. after the due date."
        workspace.save()
        invoice = create(auth_client, party)
        text = pdf_text(auth_client, invoice["id"])
        assert "1. Net 15." in text and "2. Interest at 18% p.a. after the due date." in text
        assert "30 days from bill date" not in text

    def test_pdf_prints_the_default_terms(self, auth_client, party):
        text = pdf_text(auth_client, create(auth_client, party)["id"])
        assert "1. Payment terms: 30 days from bill date." in text
        assert (
            "2. Please make the payment specified to the bank account mentioned in the bill."
            in text
        )

    def test_pdf_without_terms(self, auth_client, party, user):
        workspace = user.profile.workspace
        workspace.terms_and_conditions = ""
        workspace.save()
        text = pdf_text(auth_client, create(auth_client, party)["id"])
        assert "TERMS & CONDITIONS" not in text and "R. Patel" in text


class TestDisplayNumber:
    def test_list_and_detail_show_the_prefixed_number(self, auth_client, party):
        shipped = create(auth_client, party, invoice_number="045")
        plain = create(auth_client, party, shipping=None, invoice_number="046")
        no_prefix = create(auth_client, party, shipping={"port": "Mundra"}, invoice_number="047")
        already = create(
            auth_client,
            party,
            shipping={"invoice_number_prefix": "IMP/"},
            invoice_number="IMP/048",
        )
        assert shipped["display_number"] == "IMP/26-27/045"
        assert shipped["invoice_number"] == "045"  # stored number unchanged
        rows = {row["id"]: row for row in auth_client.get("/api/invoices/").json()["data"]}
        assert rows[shipped["id"]]["display_number"] == "IMP/26-27/045"
        assert rows[plain["id"]]["display_number"] == "046"
        assert rows[no_prefix["id"]]["display_number"] == "047"
        assert rows[already["id"]]["display_number"] == "IMP/048"

    def test_replaces_the_workspace_numbering_prefix(self, auth_client, party, user):
        auto = create(auth_client, party)  # auto-numbered INV-0001
        assert auto["invoice_number"] == "INV-0001"
        assert auto["display_number"] == "IMP/26-27/0001"
        bill = create(auth_client, party, direction="outgoing", invoice_number="BILL-0007")
        assert bill["display_number"] == "IMP/26-27/0007"
        odd = create(auth_client, party, invoice_number="INV-")  # nothing after the prefix
        assert odd["display_number"] == "IMP/26-27/INV-"

    def test_excel_export_uses_it(self, auth_client, party):
        from openpyxl import load_workbook

        create(auth_client, party, invoice_number="045")
        create(auth_client, party, shipping=None, invoice_number="046")
        response = auth_client.get("/api/invoices/export/?format=xlsx")
        assert response.status_code == 200
        sheet = load_workbook(io.BytesIO(response.content)).active
        numbers = sorted(row[0] for row in sheet.iter_rows(min_row=2, values_only=True))
        assert numbers == ["046", "IMP/26-27/045"]


class TestPdf:
    def test_shipping_layout(self, auth_client, party, gujarat):
        invoice = create(
            auth_client,
            party,
            lines=[line(hsn_sac_code="996719", tax_type="cgst_sgst")],
            invoice_number="045",
        )
        text = pdf_text(auth_client, invoice["id"])
        for expected in (
            "IMP/26-27/045",
            "RECEIVER / BILLED TO",
            "CONSIGNEE / SHIPPED TO",
            "Kutch Salt Works",
            "SHIPMENT DETAILS",
            "MSC AURORA V.24E",
            "154.752 MTS",
            "TRANSPORTATION DETAILS",
            "INVOICE PARTICULARS",
            "996719",
            "CGST",
            "Round off",
            "- INR 0.40",
            "INR 23,909.00",
            "Twenty Three Thousand Nine Hundred and Nine Rupees Only",
            "BANK DETAILS",
            "HDFC0001234",
            "CONTAINER NUMBERS (2)",
            "1. EGHU8299816",
            "2. MSCU1234567",
            "TERMS & CONDITIONS",
            "R. Patel",
            "SUBJECT TO GANDHIDHAM JURISDICTION",
            "2026-27",
            "Gujarat",
        ):
            assert expected in text, expected

    def test_standard_pdf_unchanged(self, auth_client, party):
        invoice = create(auth_client, party, shipping=None)
        text = pdf_text(auth_client, invoice["id"])
        assert "CONSIGNEE" not in text and "Rupees Only" not in text

    def test_many_containers_flow_onto_more_pages(self, auth_client, party):
        shipping = {**SHIPPING, "container_numbers": [f"MSCU{n:07d}" for n in range(300)]}
        invoice = create(auth_client, party, shipping=shipping)
        response = auth_client.get(f"/api/invoices/{invoice['id']}/pdf/")
        assert len(PdfReader(io.BytesIO(response.content)).pages) >= 2
        assert "300. MSCU0000299" in pdf_text(auth_client, invoice["id"])

    def test_uses_the_invoice_settings_letterhead(self, auth_client, party, user):
        workspace = user.profile.workspace
        workspace.letterhead_tagline = "Freight forwarding & customs clearance"
        workspace.letterhead_phone = "+91 98250 12345"
        workspace.letterhead_website = "https://acme.example"
        workspace.letterhead_footer = "Registered office: Plot 4, Gandhidham"
        workspace.save()
        shipping = {**SHIPPING, "container_numbers": [f"MSCU{n:07d}" for n in range(300)]}
        invoice = create(auth_client, party, shipping=shipping)
        response = auth_client.get(f"/api/invoices/{invoice['id']}/pdf/")
        pages = [
            " ".join(page.extract_text().split())
            for page in PdfReader(io.BytesIO(response.content)).pages
        ]
        assert len(pages) >= 2
        assert "Freight forwarding & customs clearance" in pages[0]
        assert "+91 98250 12345" in pages[0] and "https://acme.example" in pages[0]
        assert all("Registered office: Plot 4, Gandhidham" in page for page in pages)
