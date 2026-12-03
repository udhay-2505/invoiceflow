from decimal import Decimal

import pytest

from utils.money import add_paise, format_inr, from_paise, to_paise


class TestToPaise:
    @pytest.mark.parametrize(
        ("value", "expected"),
        [
            ("0", 0),
            ("1", 100),
            ("1234.50", 123450),
            ("1234.5", 123450),
            ("0.01", 1),
            (" 99.99 ", 9999),
            (Decimal("10.10"), 1010),
            ("-5.25", -525),
            ("1e3", 100000),
        ],
    )
    def test_converts(self, value, expected):
        assert to_paise(value) == expected

    @pytest.mark.parametrize(
        ("value", "expected"),
        [
            ("0.005", 1),  # half rounds up
            ("0.004", 0),
            ("1.015", 102),
            ("1.0149", 101),
            ("2.675", 268),  # would be 2.67 with float rounding
            ("-0.005", -1),  # half-up rounds away from zero
        ],
    )
    def test_rounds_half_up(self, value, expected):
        assert to_paise(value) == expected

    @pytest.mark.parametrize(
        "value", ["", "   ", "abc", "1,234.50", "₹100", "NaN", "Infinity", "1.2.3"]
    )
    def test_rejects_invalid_strings(self, value):
        with pytest.raises(ValueError):
            to_paise(value)

    @pytest.mark.parametrize("value", [1.5, 100, True, None])
    def test_rejects_non_decimal_types(self, value):
        with pytest.raises(ValueError):
            to_paise(value)

    def test_rejects_absurd_magnitude(self):
        with pytest.raises(ValueError):
            to_paise("1e100000")


class TestFromPaise:
    @pytest.mark.parametrize(
        ("paise", "expected"),
        [(0, "0.00"), (1, "0.01"), (123450, "1234.50"), (-525, "-5.25"), (100, "1.00")],
    )
    def test_converts_with_two_places(self, paise, expected):
        result = from_paise(paise)
        assert isinstance(result, Decimal)
        assert str(result) == expected

    @pytest.mark.parametrize("paise", [1.5, "100", True, Decimal("1")])
    def test_rejects_non_int(self, paise):
        with pytest.raises(ValueError):
            from_paise(paise)

    def test_round_trip(self):
        for paise in (0, 1, 99, 100, 123456789):
            assert to_paise(from_paise(paise)) == paise


class TestAddPaise:
    def test_sums(self):
        assert add_paise(100, 250, 1) == 351
        assert add_paise() == 0

    def test_rejects_non_int(self):
        with pytest.raises(ValueError):
            add_paise(100, 1.5)


class TestFormatInr:
    @pytest.mark.parametrize(
        ("paise", "expected"),
        [
            (0, "₹0.00"),
            (5, "₹0.05"),
            (100, "₹1.00"),
            (99999, "₹999.99"),
            (100000, "₹1,000.00"),
            (1234500, "₹12,345.00"),
            (12345600, "₹1,23,456.00"),
            (123456700, "₹12,34,567.00"),
            (1234567800, "₹1,23,45,678.00"),
            (12345678900, "₹12,34,56,789.00"),
            (-12345600, "-₹1,23,456.00"),
        ],
    )
    def test_indian_grouping(self, paise, expected):
        assert format_inr(paise) == expected
