"""Field-format rules for party data, shared by standard fields and custom-field formats.

Each `clean_*` function takes user input and returns the normalised value to store,
or raises FieldFormatError with a user-facing message. frontend/src/utils/validators.ts
mirrors these rules for inline feedback; the backend is the one that's enforced.
"""

from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation

from django.core.exceptions import ValidationError as DjangoValidationError
from django.core.validators import validate_email

_GSTIN_CHARS = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"
# PAN: 3 letters, holder-type letter, initial of name, 4 digits, check letter.
PAN_RE = re.compile(r"^[A-Z]{3}[ABCFGHLJPT][A-Z]\d{4}[A-Z]$")
# GSTIN: state code, PAN, entity number, 'Z' (default), check character.
GSTIN_RE = re.compile(r"^\d{2}[A-Z]{3}[ABCFGHLJPT][A-Z]\d{4}[A-Z][1-9A-Z]Z[0-9A-Z]$")
PHONE_CHARS_RE = re.compile(r"^\+?[0-9 ()\-.]+$")
BANK_ACCOUNT_RE = re.compile(r"^\d{9,18}$")
# Plain decimal only: no exponents ("1e5"), underscores or bare ".5".
DECIMAL_RE = re.compile(r"^-?\d+(\.\d+)?$")

PHONE_MIN_DIGITS = 7
PHONE_MAX_DIGITS = 15  # E.164 maximum
AMOUNT_MAX_INTEGER_DIGITS = 13  # fits in paise as a BIGINT with plenty of headroom
NUMBER_MAX_ABS = Decimal("1e15")


class FieldFormatError(ValueError):
    """The value doesn't match the expected format. The message is user-facing."""


def gstin_check_char(first14: str) -> str:
    """Mod-36 check character over the first 14 characters of a GSTIN."""
    total = 0
    for index, char in enumerate(first14):
        product = _GSTIN_CHARS.index(char) * (1 if index % 2 == 0 else 2)
        total += product // 36 + product % 36
    return _GSTIN_CHARS[(36 - total % 36) % 36]


def clean_gstin(value: str) -> str:
    gstin = value.strip().upper()
    if not GSTIN_RE.match(gstin):
        raise FieldFormatError("Enter a valid 15-character GSTIN, e.g. 27AAPFU0939F1ZV.")
    if gstin_check_char(gstin[:14]) != gstin[14]:
        raise FieldFormatError("This GSTIN's check digit is wrong. Please re-check it.")
    return gstin


def clean_pan(value: str) -> str:
    pan = value.strip().upper()
    if not PAN_RE.match(pan):
        raise FieldFormatError("Enter a valid 10-character PAN, e.g. ABCPE1234F.")
    return pan


def clean_email(value: str) -> str:
    email = value.strip().lower()
    try:
        validate_email(email)
    except DjangoValidationError as exc:
        raise FieldFormatError("Enter a valid email address.") from exc
    return email


def clean_phone(value: str) -> str:
    phone = " ".join(value.split())
    if not PHONE_CHARS_RE.match(phone):
        raise FieldFormatError("Use digits, spaces, +, -, ( ) only.")
    digits = sum(ch.isdigit() for ch in phone)
    if not PHONE_MIN_DIGITS <= digits <= PHONE_MAX_DIGITS:
        raise FieldFormatError(
            f"Enter a phone number with {PHONE_MIN_DIGITS}–{PHONE_MAX_DIGITS} digits."
        )
    if len(phone) > 20:
        raise FieldFormatError("Phone number is too long (20 characters max).")
    return phone


def clean_bank_account(value: str) -> str:
    account = re.sub(r"[\s-]", "", value)
    if not BANK_ACCOUNT_RE.match(account):
        raise FieldFormatError("Enter a bank account number of 9–18 digits.")
    return account


def _parse_decimal(value: str) -> Decimal:
    """Parse a plain decimal, allowing digit grouping commas ("1,50,000.50")."""
    text = value.strip().replace(",", "")
    if not DECIMAL_RE.match(text):
        raise FieldFormatError("Enter a valid number.")
    try:
        number = Decimal(text)
    except InvalidOperation as exc:
        raise FieldFormatError("Enter a valid number.") from exc
    if not number.is_finite():
        raise FieldFormatError("Enter a valid number.")
    return number


def _format_decimal(number: Decimal) -> str:
    """Plain notation (never '5E+4'), trailing fractional zeros dropped."""
    text = format(number, "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return "0" if text in ("-0", "") else text


def clean_number(value: str) -> str:
    number = _parse_decimal(value)
    if abs(number) >= NUMBER_MAX_ABS:
        raise FieldFormatError("This number is too large.")
    return _format_decimal(number)


def clean_integer(value: str) -> str:
    number = _parse_decimal(value)
    if number != number.to_integral_value():
        raise FieldFormatError("Enter a whole number.")
    if abs(number) >= NUMBER_MAX_ABS:
        raise FieldFormatError("This number is too large.")
    return _format_decimal(number.to_integral_value())


def clean_amount(value: str) -> str:
    """A money amount: not negative, at most 2 decimal places (exact in paise)."""
    number = _parse_decimal(value)
    if number < 0:
        raise FieldFormatError("Amount can't be negative.")
    if number.as_tuple().exponent < -2 and number != number.quantize(Decimal("0.01")):
        raise FieldFormatError("Use at most 2 decimal places.")
    if number >= Decimal(10) ** AMOUNT_MAX_INTEGER_DIGITS:
        raise FieldFormatError("This amount is too large.")
    return _format_decimal(number)
