"""Phase 11: workspace settings, logo, tax rates, branded PDFs."""

import io

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from PIL import Image

from apps.workspaces.models import AuditLog, Workspace, WorkspaceTaxRate

pytestmark = pytest.mark.django_db

SETTINGS = "/api/workspace/settings/"
LOGO = "/api/workspace/logo/"
SERVE = "/api/workspace/logo/serve/"
RATES = "/api/workspace/tax-rates/"


def image_bytes(fmt="JPEG", size=(120, 60)) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", size, (37, 99, 235)).save(buffer, format=fmt)
    return buffer.getvalue()


def upload_logo(client, content=None, name="logo.jpg", content_type="image/jpeg"):
    file = SimpleUploadedFile(name, content or image_bytes(), content_type=content_type)
    return client.post(LOGO, {"logo": file}, format="multipart")


def put(client, **fields):
    return client.put(SETTINGS, fields, format="json")


class TestSettings:
    def test_get_returns_every_field(self, auth_client, user):
        data = auth_client.get(SETTINGS).json()["data"]
        expected = {
            "id", "name", "legal_name", "gstin", "pan", "timezone", "address_line1",
            "address_line2", "city", "state", "pincode", "country", "phone", "email",
            "website", "invoice_prefix", "bill_prefix", "est_prefix", "next_invoice_number",
            "next_bill_number", "next_estimate_number", "default_currency",
            "default_payment_terms_days", "default_tax_rate_bps", "reminder_window_days",
            "logo_url", "email_configured", "razorpay_enabled", "razorpay_key_id_masked",
        }  # fmt: skip
        assert set(data) == expected
        assert data["id"] == str(user.profile.workspace.id)
        assert (data["invoice_prefix"], data["default_tax_rate_bps"], data["logo_url"]) == (
            "INV-",
            1800,
            None,
        )

    def test_put_updates_and_returns(self, auth_client, user):
        response = put(
            auth_client,
            legal_name="Acme Traders Pvt Ltd",
            gstin="27aapfu0939f1zv",
            pan="aapfu0939f",
            address_line1="12 MG Road",
            city="Pune",
            state="Maharashtra",
            pincode="411001",
            phone="+91 98200 11223",
            email="Accounts@Acme.example",
            website="https://acme.example",
            invoice_prefix="ACME-",
            next_invoice_number=10,
            default_currency="usd",
            default_payment_terms_days=30,
            default_tax_rate_bps=1200,
            reminder_window_days=10,
        )
        assert response.status_code == 200, response.json()
        data = response.json()["data"]
        assert (data["gstin"], data["pan"], data["default_currency"]) == (
            "27AAPFU0939F1ZV",
            "AAPFU0939F",
            "USD",
        )
        assert (data["invoice_prefix"], data["next_invoice_number"]) == ("ACME-", 10)
        assert data["default_tax_rate_bps"] == 1200
        ws = Workspace.objects.get(pk=user.profile.workspace.pk)
        assert ws.full_address == "12 MG Road\nPune, Maharashtra 411001\nIndia"
        # The default tax rate moved with it.
        assert WorkspaceTaxRate.objects.get(workspace=ws, is_default=True).rate_bps == 1200

    @pytest.mark.parametrize(
        ("fields", "error_field"),
        [
            ({"gstin": "27AAPFU0939F1Z"}, "gstin"),
            ({"gstin": "27AAPFU0939F1ZX"}, "gstin"),  # wrong check digit
            ({"pan": "AAPF0939F"}, "pan"),
            ({"pan": "12345ABCDE"}, "pan"),
            ({"invoice_prefix": "IN V"}, "invoice_prefix"),
            ({"est_prefix": "TOO-LONG-PREFIX"}, "est_prefix"),
            ({"pincode": "4110"}, "pincode"),
            ({"email": "not-an-email"}, "email"),
            ({"website": "not a site"}, "website"),
            ({"timezone": "Mars/Base"}, "timezone"),
            ({"default_currency": "RUPEE"}, "default_currency"),
            ({"default_tax_rate_bps": 1500}, "default_tax_rate_bps"),  # no such rate
            ({"name": "  "}, "name"),
        ],
    )
    def test_validation(self, auth_client, fields, error_field):
        response = put(auth_client, **fields)
        assert response.status_code == 422, response.json()
        assert error_field in response.json()["error"]["fields"]

    def test_pincode_only_checked_for_india(self, auth_client):
        assert put(auth_client, country="United Kingdom", pincode="SW1A").status_code == 200

    def test_counters_can_increase_but_never_decrease(self, auth_client, user):
        assert put(auth_client, next_invoice_number=5, next_estimate_number=3).status_code == 200
        response = put(auth_client, next_invoice_number=4)
        assert response.status_code == 422
        assert "Cannot decrease" in response.json()["error"]["fields"]["next_invoice_number"][0]
        assert put(auth_client, next_invoice_number=5).status_code == 200  # same is fine
        assert Workspace.objects.get(pk=user.profile.workspace.pk).next_invoice_number == 5

    def test_unchanged_legacy_gstin_does_not_block_saving(self, auth_client, user):
        Workspace.objects.filter(pk=user.profile.workspace.pk).update(gstin="27AADCD1234F1Z5")
        assert put(auth_client, gstin="27AADCD1234F1Z5", city="Pune").status_code == 200

    def test_each_user_only_sees_and_changes_their_own_workspace(
        self, auth_client, other_client, user, other_user
    ):
        put(auth_client, legal_name="Mine Pvt Ltd")
        theirs = other_client.get(SETTINGS).json()["data"]
        assert theirs["id"] == str(other_user.profile.workspace.id)
        assert theirs["legal_name"] == ""
        put(other_client, legal_name="Theirs Ltd")
        assert Workspace.objects.get(pk=user.profile.workspace.pk).legal_name == "Mine Pvt Ltd"

    def test_unauthenticated(self, api_client):
        assert api_client.get(SETTINGS).status_code == 401
        assert api_client.put(SETTINGS, {}, format="json").status_code == 401

    def test_audit_logs_changed_fields_only(self, auth_client, user):
        put(auth_client, city="Pune", gstin="27AAPFU0939F1ZV")
        put(auth_client, city="Pune")  # no change: not logged
        entries = AuditLog.objects.filter(entity_type="workspace", action="updated")
        assert entries.count() == 1
        assert entries[0].changes == {
            "city": {"before": "", "after": "Pune"},
            "gstin": {"before": "", "after": "27AAPFU0939F1ZV"},
        }


class TestLogo:
    def test_upload_serve_replace_delete(self, auth_client, user, upload_dir):
        response = upload_logo(auth_client)
        assert response.status_code == 201, response.json()
        assert response.json()["data"]["logo_url"].startswith(SERVE)
        ws = Workspace.objects.get(pk=user.profile.workspace.pk)
        assert ws.logo.startswith(f"logos/{ws.id}/") and ws.logo.endswith(".jpg")
        first_file = upload_dir / ws.logo
        assert first_file.is_file()

        served = auth_client.get(SERVE)
        assert served.status_code == 200 and served["Content-Type"] == "image/jpeg"
        assert b"".join(served.streaming_content) == first_file.read_bytes()

        # Replacing deletes the previous file.
        assert (
            upload_logo(auth_client, image_bytes("PNG"), "logo.png", "image/png").status_code == 201
        )
        ws.refresh_from_db()
        assert ws.logo.endswith(".png") and not first_file.exists()
        assert auth_client.get(SETTINGS).json()["data"]["logo_url"].startswith(SERVE)

        assert auth_client.delete(LOGO).status_code == 204
        ws.refresh_from_db()
        assert ws.logo == "" and list((upload_dir / "logos").rglob("*.*")) == []
        assert auth_client.get(SETTINGS).json()["data"]["logo_url"] is None
        assert auth_client.get(SERVE).status_code == 404

    def test_webp_accepted(self, auth_client):
        assert (
            upload_logo(auth_client, image_bytes("WEBP"), "l.webp", "image/webp").status_code == 201
        )

    def test_too_large_is_rejected(self, auth_client, user):
        big = image_bytes("PNG") + b"\0" * (2 * 1024 * 1024)
        response = upload_logo(auth_client, big, "big.png", "image/png")
        assert response.status_code == 422
        assert "2 MB" in response.json()["error"]["fields"]["logo"][0]
        assert Workspace.objects.get(pk=user.profile.workspace.pk).logo == ""

    def test_non_image_is_rejected_even_if_named_like_one(self, auth_client):
        pdf = b"%PDF-1.4\n%%EOF\n"
        response = upload_logo(auth_client, pdf, "logo.jpg", "image/jpeg")
        assert response.status_code == 422
        assert "JPG, PNG or WebP" in response.json()["error"]["fields"]["logo"][0]

    def test_corrupt_image_is_rejected(self, auth_client):
        broken = image_bytes()[:200]  # valid JPEG header, truncated body
        assert upload_logo(auth_client, broken).status_code == 422

    def test_misnamed_image_is_stored_as_its_real_type(self, auth_client, user):
        assert upload_logo(auth_client, image_bytes("PNG"), "logo.jpg").status_code == 201
        assert Workspace.objects.get(pk=user.profile.workspace.pk).logo.endswith(".png")

    def test_serve_without_logo_is_404_and_requires_login(self, auth_client, api_client):
        assert auth_client.get(SERVE).status_code == 404
        assert api_client.get(SERVE).status_code == 401

    def test_logo_is_per_workspace(self, auth_client, other_client):
        upload_logo(auth_client)
        assert other_client.get(SERVE).status_code == 404

    def test_logo_changes_are_audited(self, auth_client):
        upload_logo(auth_client)
        auth_client.delete(LOGO)
        changes = list(
            AuditLog.objects.filter(entity_type="workspace").values_list("changes", flat=True)
        )
        assert {"logo": "uploaded"} in changes and {"logo": "removed"} in changes


class TestTaxRates:
    def test_new_workspace_gets_five_defaults(self, auth_client, user):
        rates = auth_client.get(RATES).json()["data"]
        assert [(r["rate_bps"], r["is_default"]) for r in rates] == [
            (0, False),
            (500, False),
            (1200, False),
            (1800, True),
            (2800, False),
        ]

    def test_create_update_and_make_default(self, auth_client, user):
        created = auth_client.post(RATES, {"name": "IGST 3%", "rate_bps": 300}, format="json")
        assert created.status_code == 201, created.json()
        rate = created.json()["data"]
        response = auth_client.put(f"{RATES}{rate['id']}/", {"is_default": True}, format="json")
        assert response.status_code == 200
        assert Workspace.objects.get(pk=user.profile.workspace.pk).default_tax_rate_bps == 300
        defaults = [r for r in auth_client.get(RATES).json()["data"] if r["is_default"]]
        assert [r["id"] for r in defaults] == [rate["id"]]
        # Editing the default's rate keeps the workspace mirror in sync.
        auth_client.put(f"{RATES}{rate['id']}/", {"rate_bps": 350}, format="json")
        assert Workspace.objects.get(pk=user.profile.workspace.pk).default_tax_rate_bps == 350

    def test_default_rate_cannot_be_deleted_or_deactivated(self, auth_client):
        default = next(r for r in auth_client.get(RATES).json()["data"] if r["is_default"])
        response = auth_client.delete(f"{RATES}{default['id']}/")
        assert response.status_code == 409
        assert "default" in response.json()["error"]["message"]
        response = auth_client.put(f"{RATES}{default['id']}/", {"is_active": False}, format="json")
        assert response.status_code == 409
        response = auth_client.put(f"{RATES}{default['id']}/", {"is_default": False}, format="json")
        assert response.status_code == 422

    def test_soft_delete_hides_from_list(self, auth_client):
        five = next(r for r in auth_client.get(RATES).json()["data"] if r["rate_bps"] == 500)
        assert auth_client.delete(f"{RATES}{five['id']}/").status_code == 204
        assert 500 not in [r["rate_bps"] for r in auth_client.get(RATES).json()["data"]]
        everything = auth_client.get(RATES + "?include_inactive=true").json()["data"]
        assert any(r["rate_bps"] == 500 and not r["is_active"] for r in everything)
        assert WorkspaceTaxRate.objects.filter(pk=five["id"]).exists()

    def test_validation_and_scoping(self, auth_client, other_client):
        assert (
            auth_client.post(RATES, {"name": "", "rate_bps": 100}, format="json").status_code == 422
        )
        response = auth_client.post(RATES, {"name": "Too high", "rate_bps": 10001}, format="json")
        assert response.status_code == 422
        mine = auth_client.get(RATES).json()["data"][0]
        assert other_client.get(f"{RATES}{mine['id']}/").status_code == 403
        assert other_client.delete(f"{RATES}{mine['id']}/").status_code == 403

    def test_audit(self, auth_client):
        rate = auth_client.post(RATES, {"name": "Cess 1%", "rate_bps": 100}, format="json").json()
        rate_id = rate["data"]["id"]
        auth_client.put(f"{RATES}{rate_id}/", {"name": "Cess 1% (KL)"}, format="json")
        auth_client.delete(f"{RATES}{rate_id}/")
        actions = list(
            AuditLog.objects.filter(entity_id=rate_id)
            .order_by("created_at")
            .values_list("action", flat=True)
        )
        assert actions == ["created", "updated", "deleted"]


class TestBrandedPdfs:
    def _pdf_text(self, content: bytes) -> str:
        from pypdf import PdfReader

        return PdfReader(io.BytesIO(content)).pages[0].extract_text()

    def test_invoice_pdf_shows_branding(self, auth_client, make_confirmed_invoice, user):
        put(
            auth_client,
            legal_name="Acme Traders Pvt Ltd",
            address_line1="12 MG Road",
            city="Pune",
            pincode="411001",
            gstin="27AAPFU0939F1ZV",
            pan="AAPFU0939F",
            phone="+91 98200 11223",
        )
        invoice = make_confirmed_invoice(invoice_number="INV-77")
        response = auth_client.get(f"/api/invoices/{invoice['id']}/pdf/")
        assert response.status_code == 200 and response["Content-Type"] == "application/pdf"
        assert 'filename="invoice-INV-77.pdf"' in response["Content-Disposition"]
        text = self._pdf_text(response.content)
        for expected in (
            "TAX INVOICE",
            "Acme Traders Pvt Ltd",
            "12 MG Road",
            "Pune 411001",
            "GSTIN: 27AAPFU0939F1ZV",
            "PAN: AAPFU0939F",
            "INV-77",
            "INR 1,000.00",
        ):
            assert expected in text, expected

    def test_outgoing_invoice_is_a_bill(self, auth_client, make_confirmed_invoice):
        invoice = make_confirmed_invoice(direction="outgoing")
        text = self._pdf_text(auth_client.get(f"/api/invoices/{invoice['id']}/pdf/").content)
        assert "BILL" in text and "TAX INVOICE" not in text

    def test_pending_invoice_pdf_is_409(self, auth_client, upload):
        pending = upload("pdf").json()["data"]["invoice_id"]
        assert auth_client.get(f"/api/invoices/{pending}/pdf/").status_code == 409

    def test_logo_is_embedded(self, auth_client, make_confirmed_invoice):
        invoice = make_confirmed_invoice()
        without = auth_client.get(f"/api/invoices/{invoice['id']}/pdf/").content
        assert b"/Subtype /Image" not in without
        upload_logo(auth_client)
        with_logo = auth_client.get(f"/api/invoices/{invoice['id']}/pdf/").content
        assert b"/Subtype /Image" in with_logo

    def test_estimate_pdf_branded_with_logo(self, auth_client, party):
        put(auth_client, legal_name="Acme Traders Pvt Ltd", city="Pune")
        upload_logo(auth_client)
        estimate = auth_client.post(
            "/api/estimates/",
            {
                "party_id": str(party.id),
                "estimate_date": "2026-12-01",
                "line_items": [{"description": "Design", "quantity": "1", "unit_price": "100"}],
            },
            format="json",
        ).json()["data"]
        content = auth_client.get(f"/api/estimates/{estimate['id']}/pdf/").content
        assert b"/Subtype /Image" in content
        text = self._pdf_text(content)
        assert "ESTIMATE" in text and "Acme Traders Pvt Ltd" in text

    def test_portal_logo_through_share_token(self, auth_client, api_client, party):
        upload_logo(auth_client)
        estimate = auth_client.post(
            "/api/estimates/",
            {
                "party_id": str(party.id),
                "estimate_date": "2026-12-01",
                "line_items": [{"description": "Design", "quantity": "1", "unit_price": "100"}],
            },
            format="json",
        ).json()["data"]
        share = auth_client.post(f"/api/estimates/{estimate['id']}/mark-sent/").json()["data"]
        token = share["share_url"].rsplit("/", 1)[1]
        portal = api_client.get(f"/api/estimate-portal/{token}/").json()["data"]
        assert portal["business"]["logo_url"].startswith(f"/api/estimate-portal/{token}/logo/")
        logo = api_client.get(f"/api/estimate-portal/{token}/logo/")
        assert logo.status_code == 200 and logo["Content-Type"] == "image/jpeg"
        assert api_client.get("/api/estimate-portal/bad-token/logo/").status_code == 410


def test_country_alone_is_not_an_address(user):
    ws = Workspace.objects.get(pk=user.profile.workspace.pk)
    assert ws.country == "IN" and ws.full_address == ""
    ws.city = "Pune"
    assert ws.full_address == "Pune\nIndia"


class TestLogoWithoutLibmagic:
    """Railway has no libmagic: every sniff is application/octet-stream, so the extension
    decides the first check and Pillow confirms the content."""

    @pytest.fixture(autouse=True)
    def _no_libmagic(self, monkeypatch):
        monkeypatch.setattr("apps.documents.services._magic_available", False)

    @pytest.mark.parametrize(
        ("fmt", "name", "suffix"),
        [
            ("JPEG", "logo.jpg", ".jpg"),
            ("JPEG", "LOGO.JPEG", ".jpg"),
            ("PNG", "logo.png", ".png"),
            ("WEBP", "logo.webp", ".webp"),
        ],
    )
    def test_jpg_png_webp_accepted(self, auth_client, user, fmt, name, suffix):
        response = upload_logo(auth_client, image_bytes(fmt), name, "application/octet-stream")
        assert response.status_code == 201, response.json()
        assert Workspace.objects.get(pk=user.profile.workspace.pk).logo.endswith(suffix)

    def test_other_extension_is_rejected(self, auth_client):
        response = upload_logo(auth_client, image_bytes("PNG"), "logo.txt", "text/plain")
        assert response.status_code == 422
        assert "JPG, PNG or WebP" in response.json()["error"]["fields"]["logo"][0]

    def test_other_image_format_named_png_is_rejected(self, auth_client):
        response = upload_logo(auth_client, image_bytes("GIF"), "logo.png", "image/png")
        assert response.status_code == 422
        assert "JPG, PNG or WebP" in response.json()["error"]["fields"]["logo"][0]

    def test_non_image_named_jpg_is_rejected(self, auth_client, user):
        response = upload_logo(auth_client, b"%PDF-1.4\n%%EOF\n", "logo.jpg", "image/jpeg")
        assert response.status_code == 422
        assert Workspace.objects.get(pk=user.profile.workspace.pk).logo == ""
