"""The validation pass and party matching (apps.extraction.services)."""

import pytest

from apps.extraction.services import match_party, validate_fields
from apps.parties.models import Party

pytestmark = pytest.mark.django_db


@pytest.fixture
def workspace(user):
    return user.profile.workspace


def fields(**values) -> dict:
    """Extraction fields with high confidence for the given values."""
    return {name: {"value": value, "confidence": "high"} for name, value in values.items()}


def test_valid_input_passes_unchanged(workspace):
    out, validation = validate_fields(
        fields(invoice_date="2026-11-01", due_date="2026-12-01", total="1180.00", currency="INR"),
        workspace,
    )
    assert out["invoice_date"]["confidence"] == "high"
    assert out["total"]["confidence"] == "high"
    assert validation.notes == []
    assert validation.currency_mismatch is False
    assert validation.due_date_before_invoice_date is False


def test_missing_fields_are_filled_as_null_low(workspace):
    out, _ = validate_fields({}, workspace)
    assert out["total"] == {"value": None, "confidence": "low"}
    assert len(out) == 11


@pytest.mark.parametrize("bad", ["01/11/2026", "2026-02-30", "Nov 1 2026", "2026-1-5"])
def test_invalid_invoice_date_lowers_confidence(workspace, bad):
    out, validation = validate_fields(fields(invoice_date=bad), workspace)
    assert out["invoice_date"]["confidence"] == "low"
    assert {"field": "invoice_date", "code": "invalid_date"}.items() <= validation.notes[0].items()


def test_invalid_due_date_lowers_confidence(workspace):
    out, _ = validate_fields(fields(due_date="31-12-2026"), workspace)
    assert out["due_date"]["confidence"] == "low"


def test_due_date_before_invoice_date(workspace):
    out, validation = validate_fields(
        fields(invoice_date="2026-11-10", due_date="2026-11-01"), workspace
    )
    assert validation.due_date_before_invoice_date is True
    assert any(n["code"] == "due_date_before_invoice_date" for n in validation.notes)
    assert out["due_date"]["confidence"] == "low"  # so it isn't auto-applied


def test_currency_mismatch(workspace):
    out, validation = validate_fields(fields(currency="usd"), workspace)
    assert validation.currency_mismatch is True
    assert out["currency"]["value"] == "USD"
    assert out["currency"]["confidence"] == "high"  # a mismatch is a note, not doubt
    note = next(n for n in validation.notes if n["code"] == "currency_mismatch")
    assert note["message"] == "Currency USD differs from workspace currency INR."


def test_same_currency_no_mismatch(workspace):
    _, validation = validate_fields(fields(currency="INR"), workspace)
    assert validation.currency_mismatch is False


def test_invalid_currency_code_lowers_confidence(workspace):
    out, validation = validate_fields(fields(currency="Rupees"), workspace)
    assert out["currency"]["confidence"] == "low"
    assert validation.currency_mismatch is False


@pytest.mark.parametrize("bad", ["abc", "1e5", "$1,180", "-5"])
def test_unparseable_or_negative_total_lowers_confidence(workspace, bad):
    out, _ = validate_fields(fields(total=bad), workspace)
    assert out["total"]["confidence"] == "low"


def test_zero_total_lowers_confidence(workspace):
    out, _ = validate_fields(fields(total="0.00"), workspace)
    assert out["total"]["confidence"] == "low"


def test_grouped_total_is_valid(workspace):
    out, _ = validate_fields(fields(total="1,18,000.00", subtotal="1,00,000"), workspace)
    assert out["total"]["confidence"] == "high"
    assert out["subtotal"]["confidence"] == "high"


class TestPartyMatching:
    @pytest.fixture
    def parties(self, workspace):
        make = lambda **kw: Party.objects.create(workspace=workspace, type="customer", **kw)  # noqa: E731
        return {
            "sharma": make(display_name="Sharma Textiles", company_name="Sharma Textiles Pvt Ltd"),
            "bharat": make(display_name="Bharat Steel", gstin="29AABCU9603R1ZJ"),
            "kumar": make(display_name="Kumar & Sons"),
        }

    def test_exact_match_case_insensitive(self, workspace, parties):
        _, validation = validate_fields(fields(party_name="sharma textiles"), workspace)
        assert validation.matched_party_id == str(parties["sharma"].id)

    def test_matches_company_name(self, workspace, parties):
        assert match_party(workspace, "SHARMA TEXTILES PVT LTD") == parties["sharma"].id

    def test_extracted_name_contains_party_name(self, workspace, parties):
        assert match_party(workspace, "M/s Bharat Steel Industries") == parties["bharat"].id

    def test_party_name_contains_extracted_name(self, workspace, parties):
        assert match_party(workspace, "Kumar &") == parties["kumar"].id

    def test_gstin_match_wins(self, workspace, parties):
        assert match_party(workspace, "Someone Else", "29aabcu9603r1zj") == parties["bharat"].id

    def test_no_match(self, workspace, parties):
        _, validation = validate_fields(fields(party_name="Unknown Traders"), workspace)
        assert validation.matched_party_id is None

    def test_ambiguous_contains_returns_none(self, workspace, parties):
        Party.objects.create(workspace=workspace, type="supplier", display_name="Sharma Paper")
        assert match_party(workspace, "Sharma") is None

    def test_short_names_do_not_fuzzy_match(self, workspace, parties):
        assert match_party(workspace, "Sh") is None
        assert match_party(workspace, None) is None

    def test_prefers_active_over_archived(self, workspace, parties):
        Party.objects.create(
            workspace=workspace, type="customer", display_name="Delta Mills Old", is_archived=True
        )
        active = Party.objects.create(
            workspace=workspace, type="customer", display_name="Delta Mills"
        )
        assert match_party(workspace, "Delta Mill") == active.id

    def test_does_not_match_other_workspace(self, workspace, other_user):
        Party.objects.create(
            workspace=other_user.profile.workspace, type="customer", display_name="Hidden Co"
        )
        assert match_party(workspace, "Hidden Co") is None


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("150000", "150000"),
        ("1,50,000.00", "150000.00"),  # Indian grouping
        ("150,000.00", "150000.00"),  # Western grouping
        ("₹1,50,000.00", "150000.00"),
        ("₹ 1,50,000", "150000"),
        ("Rs. 1,50,000/-", "150000"),
        ("Rs1500", "1500"),
        ("INR 1,180.50", "1180.50"),
        ("1180.50 INR", "1180.50"),
        ("1 50 000", "150000"),
    ],
)
def test_parse_amount_indian_formats(text, expected):
    from decimal import Decimal

    from apps.extraction.services import parse_amount

    assert parse_amount(text) == Decimal(expected)


@pytest.mark.parametrize("text", ["USD 100", "$100", "about 500", "1.2.3", "₹", "12abc"])
def test_parse_amount_rejects_other_text(text):
    from apps.extraction.services import parse_amount

    assert parse_amount(text) is None
