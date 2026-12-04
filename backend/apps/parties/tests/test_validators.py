"""Unit tests for apps.parties.validators (pure functions, no database)."""

import pytest

from apps.parties import validators as v
from apps.parties.validators import FieldFormatError

# Real-world-format GSTINs whose check digits are correct.
VALID_GSTINS = ["27AAPFU0939F1ZV", "29AABCU9603R1ZJ", "33AAACH7409R1Z8"]


class TestGstin:
    @pytest.mark.parametrize("gstin", VALID_GSTINS)
    def test_valid(self, gstin):
        assert v.clean_gstin(gstin) == gstin

    def test_normalises_case_and_whitespace(self):
        assert v.clean_gstin("  27aapfu0939f1zv ") == "27AAPFU0939F1ZV"

    @pytest.mark.parametrize(
        "gstin",
        [
            "27AAPFU0939F1ZW",  # wrong check digit
            "27AAPFU0939F1Z",  # too short
            "27AAPFU0939F1ZVX",  # too long
            "AAAPFU0939F1ZV7",  # state code not numeric
            "27AADFU0939F1ZV",  # PAN holder-type letter 'D' is invalid
            "27AAPFU0939F0ZV",  # entity number can't be 0
            "27AAPFU0939F1YV",  # 14th char must be Z
            "",
        ],
    )
    def test_invalid(self, gstin):
        with pytest.raises(FieldFormatError):
            v.clean_gstin(gstin)

    def test_check_char_algorithm(self):
        assert v.gstin_check_char("27AAPFU0939F1Z") == "V"


class TestPan:
    @pytest.mark.parametrize("pan", ["ABCPE1234F", "AAPFU0939F", "IOIPL5431L", "aaacr5055k"])
    def test_valid(self, pan):
        assert v.clean_pan(pan) == pan.upper()

    @pytest.mark.parametrize(
        "pan", ["ABCDE1234F", "ABCP1234F", "ABCPE12345", "1BCPE1234F", "ABCPE1234", ""]
    )
    def test_invalid(self, pan):
        with pytest.raises(FieldFormatError):
            v.clean_pan(pan)


class TestEmail:
    def test_valid_is_lowercased(self):
        assert v.clean_email("  Accounts@Sharma.Example ") == "accounts@sharma.example"

    @pytest.mark.parametrize("email", ["plain", "a@", "@b.com", "a b@c.com", "a@b"])
    def test_invalid(self, email):
        with pytest.raises(FieldFormatError):
            v.clean_email(email)


class TestPhone:
    @pytest.mark.parametrize(
        ("raw", "stored"),
        [
            ("+91 98765 43210", "+91 98765 43210"),
            ("9876543210", "9876543210"),
            ("(020) 2612-3456", "(020) 2612-3456"),
            ("  +44   20 7946 0958 ", "+44 20 7946 0958"),
            ("1234567", "1234567"),
        ],
    )
    def test_valid(self, raw, stored):
        assert v.clean_phone(raw) == stored

    @pytest.mark.parametrize(
        "phone",
        [
            "123456",  # too few digits
            "1234567890123456",  # 16 digits
            "98765abc10",  # letters
            "98+76543210",  # + not at the start
            "+91 98765 43210 ext",
            "+1 (555) 123-4567 0000",  # > 20 chars
        ],
    )
    def test_invalid(self, phone):
        with pytest.raises(FieldFormatError):
            v.clean_phone(phone)


class TestBankAccount:
    @pytest.mark.parametrize(
        ("raw", "stored"),
        [
            ("000123456789", "000123456789"),
            ("1234 5678 9012", "123456789012"),
            ("1234-5678-9", "123456789"),
            ("123456789012345678", "123456789012345678"),
        ],
    )
    def test_valid(self, raw, stored):
        assert v.clean_bank_account(raw) == stored

    @pytest.mark.parametrize(
        "account", ["12345678", "1234567890123456789", "12345678AB", "GB29NWBK60161331926819"]
    )
    def test_invalid(self, account):
        with pytest.raises(FieldFormatError):
            v.clean_bank_account(account)


class TestNumbers:
    @pytest.mark.parametrize(
        ("raw", "stored"),
        [("1,50,000", "150000"), ("12.50", "12.5"), ("0.00", "0"), ("100.05", "100.05")],
    )
    def test_amount_valid(self, raw, stored):
        assert v.clean_amount(raw) == stored

    @pytest.mark.parametrize(
        "amount", ["-1", "12.345", "abc", "NaN", "Infinity", "1e13", "10000000000000"]
    )
    def test_amount_invalid(self, amount):
        with pytest.raises(FieldFormatError):
            v.clean_amount(amount)

    def test_amount_allows_trailing_zero_beyond_two_places(self):
        assert v.clean_amount("12.500") == "12.5"

    @pytest.mark.parametrize(("raw", "stored"), [("42", "42"), ("-7", "-7"), ("10.0", "10")])
    def test_integer_valid(self, raw, stored):
        assert v.clean_integer(raw) == stored

    @pytest.mark.parametrize("value", ["1.5", "abc", "1e16"])
    def test_integer_invalid(self, value):
        with pytest.raises(FieldFormatError):
            v.clean_integer(value)

    @pytest.mark.parametrize("value", ["1e5", "1E5", "1_000", ".5", "+5", "5.", " ", "1.2.3"])
    def test_only_plain_decimals_accepted(self, value):
        for cleaner in (v.clean_number, v.clean_amount, v.clean_integer):
            with pytest.raises(FieldFormatError):
                cleaner(value)

    def test_number_rejects_huge(self):
        with pytest.raises(FieldFormatError):
            v.clean_number("1e15")
        assert v.clean_number("-0") == "0"
