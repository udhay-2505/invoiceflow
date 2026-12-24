"""Place of supply: IGST or CGST + SGST from the two parties' GSTINs.

A GSTIN's first two digits are the state code. Same state on both sides -> intra-state
supply -> CGST + SGST; different states -> inter-state -> IGST. If either GSTIN is missing
or invalid (format, check character or state code), the answer is IGST, the default.

This only suggests a tax type: lines store their own tax_type and the user can override it.
frontend/src/utils/gst.ts mirrors these rules.
"""

from __future__ import annotations

from apps.invoices.models import GstTaxType
from apps.parties.validators import FieldFormatError, clean_gstin

# 01-38 are states and union territories; 97 = Other Territory, 99 = Centre Jurisdiction.
STATE_CODES = frozenset({f"{code:02d}" for code in range(1, 39)} | {"97", "99"})


def gstin_state_code(gstin: str | None) -> str | None:
    """The state code of a valid GSTIN, or None if it's missing or invalid."""
    if not gstin or not gstin.strip():
        return None
    try:
        code = clean_gstin(gstin)[:2]
    except FieldFormatError:
        return None
    return code if code in STATE_CODES else None


def tax_type_detected(workspace_gstin: str | None, party_gstin: str | None) -> bool:
    """True when both GSTINs are valid, so the tax type really comes from them."""
    return gstin_state_code(workspace_gstin) is not None and (
        gstin_state_code(party_gstin) is not None
    )


def get_tax_type_from_gstins(workspace_gstin: str | None, party_gstin: str | None) -> str:
    """'cgst_sgst' for an intra-state supply, otherwise 'igst' (also the fallback)."""
    ours, theirs = gstin_state_code(workspace_gstin), gstin_state_code(party_gstin)
    if ours is not None and ours == theirs:
        return GstTaxType.CGST_SGST.value
    return GstTaxType.IGST.value


def suggested_tax_type(workspace, party) -> str:
    """The tax type for `party`'s lines in `workspace` (IGST without a party)."""
    if party is None:
        return GstTaxType.IGST.value
    return get_tax_type_from_gstins(workspace.gstin, party.gstin)
