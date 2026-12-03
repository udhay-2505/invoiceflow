"""Money helpers. Amounts are integer paise everywhere except at the API boundary.

Rounding rule: values with more than 2 decimal places are rounded half-up to the
nearest paisa (ROUND_HALF_UP: 0.005 -> 0.01, -0.005 -> -0.01). Floats are rejected
outright so binary rounding errors can never enter the system.
"""

from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

_PAISA = Decimal("0.01")


def to_paise(value: str | Decimal) -> int:
    """Convert a decimal string or Decimal in rupees (e.g. "1234.50") to integer paise.

    Raises ValueError for anything that isn't a finite decimal amount, including floats.
    """
    if isinstance(value, Decimal):
        amount = value
    elif isinstance(value, str):
        text = value.strip()
        if not text:
            raise ValueError("Amount is empty.")
        try:
            amount = Decimal(text)
        except InvalidOperation:
            raise ValueError(f"Invalid amount: {value!r}") from None
    else:
        raise ValueError(f"Amount must be a decimal string or Decimal, got {type(value).__name__}.")

    if not amount.is_finite():
        raise ValueError(f"Invalid amount: {value!r}")
    try:
        rupees = amount.quantize(_PAISA, rounding=ROUND_HALF_UP)
    except InvalidOperation:
        raise ValueError(f"Amount out of range: {value!r}") from None
    return int(rupees.scaleb(2))


def from_paise(paise: int) -> Decimal:
    """Convert integer paise to a Decimal in rupees with exactly 2 decimal places."""
    if isinstance(paise, bool) or not isinstance(paise, int):
        raise ValueError(f"Paise must be an int, got {type(paise).__name__}.")
    return Decimal(paise).scaleb(-2)


def add_paise(*amounts: int) -> int:
    """Sum paise amounts, refusing anything that isn't an int."""
    for amount in amounts:
        if isinstance(amount, bool) or not isinstance(amount, int):
            raise ValueError(f"Paise must be an int, got {type(amount).__name__}.")
    return sum(amounts)


def format_inr(paise: int) -> str:
    """Format paise as Indian rupees with lakh/crore grouping, e.g. 12345600 -> "₹1,23,456.00"."""
    rupees = from_paise(paise)
    sign = "-" if rupees < 0 else ""
    whole, fraction = f"{abs(rupees):.2f}".split(".")
    if len(whole) > 3:
        head, tail = whole[:-3], whole[-3:]
        groups = []
        while len(head) > 2:
            groups.insert(0, head[-2:])
            head = head[:-2]
        groups.insert(0, head)
        whole = ",".join(groups) + "," + tail
    return f"{sign}₹{whole}.{fraction}"
