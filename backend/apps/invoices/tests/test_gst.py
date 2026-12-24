"""HSN/SAC codes and the derived CGST/SGST/IGST split on invoice lines."""

import io
from decimal import Decimal
from io import StringIO

import pytest
from django.core.management import call_command
from django.db import IntegrityError, transaction
from openpyxl import load_workbook
from pypdf import PdfReader

from apps.invoices.line_items import split_tax
from apps.invoices.models import Invoice, InvoiceLineItem, RecurringInvoice
from apps.invoices.services import workspace_today

pytestmark = pytest.mark.django_db

MANUAL = "/api/invoices/manual/"


def line(**fields) -> dict:
    return {
        "description": "Web design",
        "quantity": "1",
        "unit_price": "1000.00",
        "tax_rate_bps": 1800,
        **fields,
    }


def create(client, party, lines) -> dict:
    response = client.post(
        MANUAL,
        {
            "direction": "incoming",
            "party_id": str(party.id),
            "invoice_date": "2026-12-01",
            "line_items": lines,
        },
        format="json",
    )
    assert response.status_code == 201, response.json()
    return response.json()["data"]


def detail(client, invoice_id) -> dict:
    return client.get(f"/api/invoices/{invoice_id}/").json()["data"]


def pdf_text(client, invoice_id) -> str:
    response = client.get(f"/api/invoices/{invoice_id}/pdf/")
    assert response.status_code == 200
    text = "\n".join(page.extract_text() for page in PdfReader(io.BytesIO(response.content)).pages)
    return " ".join(text.split())  # two-line headers ("CGST\nAmt") read as "CGST Amt"


class TestSplitMaths:
    def test_igst_takes_the_whole_tax(self):
        split = split_tax(18000, 1800, "igst")
        assert (split.cgst_paise, split.sgst_paise, split.igst_paise) == (0, 0, 18000)
        assert (split.cgst_rate, split.sgst_rate, split.igst_rate) == (0, 0, Decimal(18))

    def test_cgst_sgst_halves_the_rate_and_amount(self):
        split = split_tax(18000, 1800, "cgst_sgst")
        assert (split.cgst_paise, split.sgst_paise, split.igst_paise) == (9000, 9000, 0)
        assert (split.cgst_rate, split.sgst_rate) == (Decimal(9), Decimal(9))

    @pytest.mark.parametrize("tax", [0, 1, 101, 999_999, 10**14 + 1])
    def test_split_always_adds_back_to_the_tax(self, tax):
        split = split_tax(tax, 500, "cgst_sgst")
        assert split.cgst_paise + split.sgst_paise == tax
        assert split.cgst_paise - split.sgst_paise in (0, 1)  # odd paisa goes to CGST

    def test_fractional_half_rate(self):
        split = split_tax(25, 25, "cgst_sgst")  # 0.25% -> 0.125% each
        assert split.cgst_rate == Decimal("0.125")


class TestApi:
    def test_defaults_to_igst_without_code(self, auth_client, party):
        invoice = create(auth_client, party, [line()])
        stored = InvoiceLineItem.objects.get(invoice_id=invoice["id"])
        assert (stored.tax_type, stored.hsn_sac_code) == ("igst", "")
        data = detail(auth_client, invoice["id"])["line_items"][0]
        assert data["tax_type"] == "igst"
        assert (data["igst_rate"], data["igst_amount"]) == ("18", "180.00")
        assert (data["cgst_amount"], data["sgst_amount"]) == ("0.00", "0.00")

    def test_code_and_split_saved_and_derived(self, auth_client, party):
        invoice = create(
            auth_client,
            party,
            [
                line(hsn_sac_code=" 9983 14 ", tax_type="cgst_sgst"),
                line(description="Laptop", unit_price="50000.00", hsn_sac_code="84713010"),
            ],
        )
        data = detail(auth_client, invoice["id"])
        first, second = data["line_items"]
        assert (first["hsn_sac_code"], first["tax_type"]) == ("998314", "cgst_sgst")
        assert (first["cgst_rate"], first["sgst_rate"], first["igst_rate"]) == ("9", "9", "0")
        assert (first["cgst_amount"], first["sgst_amount"]) == ("90.00", "90.00")
        assert (second["igst_amount"], second["hsn_sac_code"]) == ("9000.00", "84713010")
        assert data["gst_summary"] == {"cgst": "90.00", "sgst": "90.00", "igst": "9000.00"}
        # Totals unchanged by the split: tax is still the sum of the lines' tax.
        assert data["tax_amount"] == "9180.00"
        assert data["total"] == "60180.00"

    def test_amounts_are_never_stored(self):
        names = {f.name for f in InvoiceLineItem._meta.get_fields()}
        assert not names & {"cgst_paise", "sgst_paise", "igst_paise", "cgst_amount_paise"}

    @pytest.mark.parametrize(
        ("fields", "field"),
        [
            ({"tax_type": "gst"}, "tax_type"),
            ({"hsn_sac_code": "99-83"}, "hsn_sac_code"),
            ({"hsn_sac_code": "1" * 21}, "hsn_sac_code"),
        ],
    )
    def test_validation(self, auth_client, party, fields, field):
        response = auth_client.post(
            MANUAL,
            {
                "direction": "incoming",
                "party_id": str(party.id),
                "invoice_date": "2026-12-01",
                "line_items": [line(**fields)],
            },
            format="json",
        )
        assert response.status_code == 422
        assert f"line_items.0.{field}" in response.json()["error"]["fields"]

    def test_replace_lines_keeps_new_split(self, auth_client, party):
        invoice = create(auth_client, party, [line()])
        response = auth_client.put(
            f"/api/invoices/{invoice['id']}/line-items/",
            {"line_items": [line(tax_type="cgst_sgst", hsn_sac_code="998314")]},
            format="json",
        )
        assert response.status_code == 200, response.json()
        data = detail(auth_client, invoice["id"])
        assert data["gst_summary"] == {"cgst": "90.00", "sgst": "90.00", "igst": "0.00"}

    def test_uploaded_invoice_has_empty_summary(self, auth_client, make_confirmed_invoice):
        invoice = make_confirmed_invoice(total="118.00", tax_amount="18.00")
        data = detail(auth_client, invoice["id"])
        assert data["line_items"] == []
        assert data["gst_summary"] == {"cgst": "0.00", "sgst": "0.00", "igst": "0.00"}

    def test_db_rejects_unknown_tax_type(self, auth_client, party):
        invoice = create(auth_client, party, [line()])
        with pytest.raises(IntegrityError), transaction.atomic():
            InvoiceLineItem.objects.filter(invoice_id=invoice["id"]).update(tax_type="vat")

    def test_estimate_lines_unchanged(self, auth_client, party):
        response = auth_client.post(
            "/api/estimates/",
            {
                "party_id": str(party.id),
                "estimate_date": "2026-12-01",
                "line_items": [line(hsn_sac_code="998314", tax_type="cgst_sgst")],
            },
            format="json",
        )
        assert response.status_code == 201, response.json()
        assert "tax_type" not in response.json()["data"]["line_items"][0]


class TestRecurring:
    def test_schedule_keeps_code_and_type_on_generated_invoices(self, auth_client, party, user):
        today = workspace_today(user.profile.workspace)
        response = auth_client.post(
            "/api/recurring-invoices/",
            {
                "party_id": str(party.id),
                "direction": "incoming",
                "frequency": "monthly",
                "start_date": today.isoformat(),
                "line_items": [line(hsn_sac_code="998314", tax_type="cgst_sgst")],
            },
            format="json",
        )
        assert response.status_code == 201, response.json()
        data = response.json()["data"]["line_items"][0]
        assert (data["hsn_sac_code"], data["cgst_amount"]) == ("998314", "90.00")

        call_command("generate_recurring_invoices", stdout=StringIO(), stderr=StringIO())
        recurring = RecurringInvoice.objects.get()
        generated = Invoice.objects.get(recurring_invoice=recurring)
        stored = generated.line_items.get()
        assert (stored.hsn_sac_code, stored.tax_type) == ("998314", "cgst_sgst")


class TestPdf:
    def test_intra_state_columns_and_totals(self, auth_client, party):
        invoice = create(auth_client, party, [line(hsn_sac_code="998314", tax_type="cgst_sgst")])
        text = pdf_text(auth_client, invoice["id"])
        for expected in ("HSN/SAC", "998314", "CGST %", "CGST Amt", "SGST %", "SGST Amt"):
            assert expected in text
        assert "IGST" not in text
        assert "Grand total" in text

    def test_inter_state_only_igst(self, auth_client, party):
        invoice = create(auth_client, party, [line()])
        text = pdf_text(auth_client, invoice["id"])
        assert "IGST %" in text and "IGST Amt" in text
        assert "CGST" not in text and "SGST" not in text
        assert "HSN/SAC" not in text  # no line has a code

    def test_mixed_invoice_shows_every_levy(self, auth_client, party):
        lines = [
            line(
                description="A very long description of consulting work " * 3,
                tax_type="cgst_sgst",
                hsn_sac_code="998314",
            ),
            line(description="Imported part", hsn_sac_code="84713010", discount_bps=500),
        ]
        invoice = create(auth_client, party, lines)
        text = pdf_text(auth_client, invoice["id"])
        for expected in ("CGST Amt", "SGST Amt", "IGST Amt", "Disc."):
            assert expected in text

    def test_uploaded_invoice_keeps_classic_layout(self, auth_client, make_confirmed_invoice):
        invoice = make_confirmed_invoice(total="118.00", tax_amount="18.00")
        text = pdf_text(auth_client, invoice["id"])
        assert "IGST" not in text and "CGST" not in text
        assert "Tax" in text


class TestExcel:
    def test_hsn_and_split_columns(self, auth_client, party):
        create(
            auth_client,
            party,
            [
                line(hsn_sac_code="998314", tax_type="cgst_sgst"),
                line(description="Laptop", hsn_sac_code="84713010"),
                line(description="More consulting", hsn_sac_code="998314", tax_type="cgst_sgst"),
            ],
        )
        response = auth_client.get("/api/invoices/export/?format=xlsx")
        sheet = load_workbook(io.BytesIO(response.content)).active
        header, row = list(sheet.iter_rows(values_only=True))
        values = dict(zip(header, row, strict=True))
        assert values["HSN/SAC"] == "998314, 84713010"  # distinct, in line order
        assert (values["CGST (₹)"], values["SGST (₹)"], values["IGST (₹)"]) == (180, 180, 180)
        assert values["Total Tax (₹)"] == 540
