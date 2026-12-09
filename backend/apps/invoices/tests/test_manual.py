"""Phase 9: manual invoice creation, line-item editing and invoice numbering."""

import threading
from decimal import Decimal

import pytest
from django.db import connection

from apps.invoices.line_items import compute_line
from apps.invoices.models import Invoice, InvoiceLineItem
from apps.invoices.numbering import generate_invoice_number
from apps.items.models import Item
from apps.parties.models import Party
from apps.workspaces.models import AuditLog, Workspace

pytestmark = pytest.mark.django_db

URL = "/api/invoices/manual/"


def line(**fields) -> dict:
    return {
        "description": "Web design",
        "quantity": "2.000",
        "unit_price": "50000.00",
        "tax_rate_bps": 1800,
        "discount_bps": 0,
        **fields,
    }


def payload(party, **fields) -> dict:
    return {
        "direction": "incoming",
        "party_id": str(party.id),
        "invoice_date": "2026-12-01",
        "due_date": "2026-12-31",
        "line_items": [line()],
        **fields,
    }


def create(client, party, **fields) -> dict:
    response = client.post(URL, payload(party, **fields), format="json")
    assert response.status_code == 201, response.json()
    return response.json()["data"]


def pay(client, invoice_id, amount):
    response = client.post(
        f"/api/invoices/{invoice_id}/payments/",
        {"amount": amount, "payment_date": "2026-12-05", "method": "upi"},
        format="json",
    )
    assert response.status_code == 201, response.json()


def replace_lines(client, invoice_id, lines, **extra):
    return client.put(
        f"/api/invoices/{invoice_id}/line-items/", {"line_items": lines, **extra}, format="json"
    )


class TestLineMaths:
    def test_single_line(self):
        amounts = compute_line(5000000, Decimal("2"), 1800, 0)
        assert (amounts.subtotal_paise, amounts.tax_amount_paise, amounts.line_total_paise) == (
            10000000,
            1800000,
            11800000,
        )

    def test_discount_then_tax_with_half_up_rounding(self):
        # 3 x 33.33 = 99.99; 10% discount = 10.00 (999.9 paise -> 1000); tax 5% of 89.99 = 4.50
        amounts = compute_line(3333, Decimal("3"), 500, 1000)
        assert amounts.subtotal_paise == 9999
        assert amounts.discount_paise == 1000
        assert amounts.tax_amount_paise == 450  # 8999 x 0.05 = 449.95 -> 450
        assert amounts.line_total_paise == 9999 - 1000 + 450

    def test_fractional_quantity(self):
        assert compute_line(10000, Decimal("1.255"), 0, 0).subtotal_paise == 12550


class TestManualCreate:
    def test_one_line_total_computed_server_side(self, auth_client, party, user):
        data = create(auth_client, party)
        assert data["review_status"] == "confirmed"
        assert (data["subtotal"], data["discount"], data["tax_amount"], data["total"]) == (
            "100000.00",
            "0.00",
            "18000.00",
            "118000.00",
        )
        assert data["payment_status"] == "unpaid"
        assert data["invoice_number"] == "INV-0001"
        [stored] = data["line_items"]
        assert stored["line_total"] == "118000.00" and stored["quantity"] == "2.000"
        invoice = Invoice.objects.get(pk=data["id"])
        assert invoice.created_by == user and invoice.documents.count() == 0

    def test_multiple_lines_sum(self, auth_client, party):
        lines = [
            line(),
            line(description="Hosting", quantity="12", unit_price="999.99", tax_rate_bps=1800),
            line(
                description="Support",
                quantity="1.5",
                unit_price="2000",
                tax_rate_bps=0,
                discount_bps=1000,
            ),
        ]
        data = create(auth_client, party, line_items=lines)
        expected = sum(Decimal(row["line_total"]) for row in data["line_items"])
        assert Decimal(data["total"]) == expected
        assert [row["description"] for row in data["line_items"]] == [
            "Web design",
            "Hosting",
            "Support",
        ]
        assert Decimal(data["subtotal"]) - Decimal(data["discount"]) + Decimal(
            data["tax_amount"]
        ) == Decimal(data["total"])

    def test_client_totals_ignored(self, auth_client, party):
        data = create(
            auth_client,
            party,
            total="1.00",
            subtotal="1.00",
            line_items=[line(line_total="5.00", subtotal="5.00")],
        )
        assert data["total"] == "118000.00"
        assert data["line_items"][0]["line_total"] == "118000.00"

    def test_notes_and_defaults(self, auth_client, party):
        data = create(auth_client, party, notes="  Thanks!  ")
        assert (data["description"], data["currency"]) == ("Thanks!", "INR")

    def test_catalog_item_fills_blanks(self, auth_client, party, user):
        item = Item.objects.create(
            workspace=user.profile.workspace,
            name="Logo design",
            unit_price_paise=1500000,
            gst_rate_bps=1800,
        )
        data = create(auth_client, party, line_items=[{"item_id": str(item.id), "quantity": "1"}])
        [stored] = data["line_items"]
        assert (stored["description"], stored["unit_price"], stored["tax_rate_bps"]) == (
            "Logo design",
            "15000.00",
            1800,
        )
        assert stored["item_id"] == str(item.id)
        # The line keeps its own copy: editing the catalog later changes nothing.
        Item.objects.filter(pk=item.pk).update(unit_price_paise=1)
        line_row = InvoiceLineItem.objects.get(invoice_id=data["id"])
        assert line_row.unit_price_paise == 1500000

    def test_other_workspace_party_is_403(self, auth_client, other_user):
        theirs = Party.objects.create(
            workspace=other_user.profile.workspace, type="customer", display_name="Theirs"
        )
        response = auth_client.post(URL, payload(theirs), format="json")
        assert response.status_code == 403
        assert not Invoice.objects.exists()

    def test_other_workspace_item_is_403(self, auth_client, party, other_user):
        theirs = Item.objects.create(
            workspace=other_user.profile.workspace, name="Theirs", unit_price_paise=100
        )
        response = auth_client.post(
            URL, payload(party, line_items=[line(item_id=str(theirs.id))]), format="json"
        )
        assert response.status_code == 403

    @pytest.mark.parametrize(
        ("fields", "error_field"),
        [
            ({"line_items": []}, "line_items"),
            ({"line_items": [line(quantity="0")]}, "line_items.0.quantity"),
            ({"line_items": [line(unit_price="-5")]}, "line_items.0.unit_price"),
            ({"line_items": [line(tax_rate_bps=10001)]}, "line_items.0.tax_rate_bps"),
            ({"line_items": [line(description="", unit_price="10")]}, "line_items.0.description"),
            ({"line_items": [line(unit_price="0")]}, "line_items"),  # total must be > 0
            ({"due_date": "2026-11-01"}, "due_date"),
            ({"invoice_date": None}, "invoice_date"),
            ({"direction": "sideways"}, "direction"),
        ],
    )
    def test_validation_is_422(self, auth_client, party, fields, error_field):
        response = auth_client.post(URL, payload(party, **fields), format="json")
        assert response.status_code == 422, response.json()
        assert error_field in response.json()["error"]["fields"]
        assert not Invoice.objects.exists()

    def test_missing_line_items_key_is_422(self, auth_client, party):
        body = payload(party)
        del body["line_items"]
        assert auth_client.post(URL, body, format="json").status_code == 422

    def test_appears_in_list_and_audit(self, auth_client, party):
        data = create(auth_client, party)
        listed = [row["id"] for row in auth_client.get("/api/invoices/").json()["data"]]
        assert listed == [data["id"]]
        entry = AuditLog.objects.get(entity_id=data["id"], action="created")
        assert entry.changes["source"] == "manual" and entry.changes["line_count"] == 1


class TestNumbering:
    def test_incoming_and_outgoing_sequences(self, auth_client, party, user):
        assert create(auth_client, party)["invoice_number"] == "INV-0001"
        assert create(auth_client, party)["invoice_number"] == "INV-0002"
        assert create(auth_client, party, direction="outgoing")["invoice_number"] == "BILL-0001"
        ws = Workspace.objects.get(pk=user.profile.workspace.pk)
        assert (ws.next_invoice_number, ws.next_bill_number) == (3, 2)

    def test_custom_prefix(self, auth_client, party, user):
        Workspace.objects.filter(pk=user.profile.workspace.pk).update(
            invoice_prefix="ACME/", next_invoice_number=42
        )
        assert create(auth_client, party)["invoice_number"] == "ACME/0042"

    def test_explicit_number_kept_and_counter_untouched(self, auth_client, party, user):
        assert create(auth_client, party, invoice_number=" X-9 ")["invoice_number"] == "X-9"
        assert Workspace.objects.get(pk=user.profile.workspace.pk).next_invoice_number == 1

    def test_numbers_already_used_are_skipped(self, auth_client, party):
        create(auth_client, party, invoice_number="INV-0001")
        assert create(auth_client, party)["invoice_number"] == "INV-0002"

    def test_preview_does_not_reserve(self, auth_client, party):
        url = "/api/invoices/next-number/?direction="
        assert auth_client.get(url + "incoming").json()["data"] == {"invoice_number": "INV-0001"}
        assert auth_client.get(url + "incoming").json()["data"] == {"invoice_number": "INV-0001"}
        assert auth_client.get(url + "outgoing").json()["data"] == {"invoice_number": "BILL-0001"}
        assert auth_client.get(url + "nope").status_code == 422
        assert create(auth_client, party)["invoice_number"] == "INV-0001"


@pytest.mark.django_db(transaction=True)
def test_concurrent_numbering_never_collides(make_user):
    """Threads racing for numbers each get a distinct one (row lock on the workspace)."""
    workspace = make_user().profile.workspace
    numbers: list[str] = []
    errors: list[BaseException] = []
    barrier = threading.Barrier(4)

    def worker():
        try:
            barrier.wait()
            for _ in range(5):
                numbers.append(generate_invoice_number(workspace, "incoming"))
        except BaseException as exc:  # noqa: BLE001 — reported below
            errors.append(exc)
        finally:
            connection.close()

    threads = [threading.Thread(target=worker) for _ in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert errors == []
    assert len(numbers) == 20 and len(set(numbers)) == 20
    assert sorted(numbers) == [f"INV-{n:04d}" for n in range(1, 21)]
    assert Workspace.objects.get(pk=workspace.pk).next_invoice_number == 21


class TestReplaceLineItems:
    def test_replaces_and_recomputes(self, auth_client, party):
        invoice = create(auth_client, party)
        response = replace_lines(
            auth_client,
            invoice["id"],
            [line(description="Design v2", quantity="1"), line(description="Extra", quantity="1")],
        )
        assert response.status_code == 200, response.json()
        data = response.json()["data"]
        assert [row["description"] for row in data["line_items"]] == ["Design v2", "Extra"]
        assert data["total"] == "118000.00"
        assert InvoiceLineItem.objects.filter(invoice_id=invoice["id"]).count() == 2
        entry = AuditLog.objects.get(entity_id=invoice["id"], action="updated")
        assert entry.changes["total"] == {"before": "118000.00", "after": "118000.00"}
        assert len(entry.changes["line_items"]["after"]) == 2

    def test_archived_is_405(self, auth_client, party):
        invoice = create(auth_client, party)
        auth_client.post(f"/api/invoices/{invoice['id']}/archive/")
        response = replace_lines(auth_client, invoice["id"], [line(quantity="1")])
        assert response.status_code == 405
        assert response.json()["error"]["code"] == "invoice_is_archived"
        assert Invoice.objects.get(pk=invoice["id"]).total_paise == 11800000

    def test_total_below_paid_is_409_then_200_with_confirmation(self, auth_client, party):
        invoice = create(auth_client, party)  # 1,18,000.00
        pay(auth_client, invoice["id"], "100000.00")
        smaller = [line(quantity="1", tax_rate_bps=0)]  # 50,000.00

        response = replace_lines(auth_client, invoice["id"], smaller)
        assert response.status_code == 409
        body = response.json()
        assert body["error"]["code"] == "overpayment_would_result"
        assert (body["total_paid_paise"], body["new_total_paise"]) == (10000000, 5000000)
        assert Invoice.objects.get(pk=invoice["id"]).total_paise == 11800000

        response = replace_lines(auth_client, invoice["id"], smaller, is_overpayment_confirmed=True)
        assert response.status_code == 200
        data = response.json()["data"]
        assert (data["total"], data["overpaid"], data["payment_status"]) == (
            "50000.00",
            "50000.00",
            "paid",
        )

    def test_other_workspace_is_403(self, auth_client, other_client, party):
        invoice = create(auth_client, party)
        assert replace_lines(other_client, invoice["id"], [line()]).status_code == 403

    def test_empty_lines_is_422(self, auth_client, party):
        invoice = create(auth_client, party)
        assert replace_lines(auth_client, invoice["id"], []).status_code == 422

    def test_pending_invoice_is_409(self, auth_client, upload):
        pending = upload("pdf").json()["data"]["invoice_id"]
        assert replace_lines(auth_client, pending, [line()]).status_code == 409

    def test_amounts_locked_on_plain_edit(self, auth_client, party):
        invoice = create(auth_client, party)
        url = f"/api/invoices/{invoice['id']}/"
        response = auth_client.put(url, {"total": "5.00"}, format="json")
        assert response.status_code == 422
        assert "total" in response.json()["error"]["fields"]
        # Unchanged amounts (as the edit form sends them) and other fields are fine.
        response = auth_client.put(
            url,
            {"total": "118000.00", "discount": "", "invoice_number": "INV-9"},
            format="json",
        )
        assert response.status_code == 200, response.json()
