"""Amounts in words, Indian numbering (thousand, lakh, crore; never million/billion).

    amount_in_words(2390900)   -> "Twenty Three Thousand Nine Hundred and Nine Rupees Only"
    amount_in_words(12345600)  -> "One Lakh Twenty Three Thousand Four Hundred and Fifty Six
                                   Rupees Only"
    amount_in_words(2390860)   -> "Twenty Three Thousand Nine Hundred and Eight Rupees and
                                   Sixty Paise Only"

Input is integer paise (never a float). Crores larger than 99 are spelled recursively
("One Hundred Crore", "One Lakh Crore").
"""

from __future__ import annotations

ONES = [
    "Zero",
    "One",
    "Two",
    "Three",
    "Four",
    "Five",
    "Six",
    "Seven",
    "Eight",
    "Nine",
    "Ten",
    "Eleven",
    "Twelve",
    "Thirteen",
    "Fourteen",
    "Fifteen",
    "Sixteen",
    "Seventeen",
    "Eighteen",
    "Nineteen",
]
TENS = ["", "", "Twenty", "Thirty", "Forty", "Fifty", "Sixty", "Seventy", "Eighty", "Ninety"]


def _below_hundred(n: int) -> str:
    if n < 20:
        return ONES[n]
    tens, ones = divmod(n, 10)
    return TENS[tens] + (f" {ONES[ones]}" if ones else "")


def number_in_words(n: int) -> str:
    """A non-negative integer in Indian-system words, e.g. 100005 -> "One Lakh and Five"."""
    if n < 0:
        raise ValueError("n must not be negative.")
    if n == 0:
        return "Zero"
    crore, rest = divmod(n, 10_000_000)
    lakh, rest = divmod(rest, 100_000)
    thousand, rest = divmod(rest, 1000)
    hundred, last = divmod(rest, 100)

    parts = []
    if crore:
        parts.append(f"{number_in_words(crore)} Crore")
    if lakh:
        parts.append(f"{_below_hundred(lakh)} Lakh")
    if thousand:
        parts.append(f"{_below_hundred(thousand)} Thousand")
    if hundred:
        parts.append(f"{ONES[hundred]} Hundred")
    if last:
        # British/Indian usage: "... Hundred and Nine", "... Thousand and Nine".
        parts.append(f"and {_below_hundred(last)}" if parts else _below_hundred(last))
    return " ".join(parts)


def amount_in_words(paise: int) -> str:
    """Rupees (and paise, if any) in words, ending with "Only"."""
    if paise < 0:
        raise ValueError("paise must not be negative.")
    rupees, fraction = divmod(paise, 100)
    words = f"{number_in_words(rupees)} {'Rupee' if rupees == 1 else 'Rupees'}"
    if fraction:
        words += f" and {_below_hundred(fraction)} Paise"
    return f"{words} Only"
