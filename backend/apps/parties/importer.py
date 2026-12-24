"""Excel import of parties: template, preview, confirm.

Preview and confirm both take the uploaded file; confirm parses and validates it again (the
preview is never trusted) and applies the user's per-row choices for duplicates:

    new        no existing party matches              -> created
    duplicate  an existing party matches              -> skipped, or updated if chosen
    error      the row is invalid                     -> never imported

A row matches an existing party (archived ones included) by GSTIN when it has one; failing
that, by name (case-insensitive) unless both have GSTINs and they differ. Two
rows of the file describing the same party are an error on the second.

Update: non-blank cells replace the party's values; blank cells keep them. Address, City,
State and Pincode make up the party's billing address. PAN defaults to the one inside a
valid GSTIN.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from django.db import transaction

from apps.parties import validators
from apps.parties.models import Party
from apps.workspaces.audit import diff, log_action
from apps.workspaces.models import Workspace
from utils.xlsx_import import Column, Row, build_template, read_rows

COLUMNS = [
    Column("name", "Name*", ("party name", "display name"), required=True, width=28,
           note="Required. The party's name as you want it shown."),
    Column("gstin", "GSTIN", text=True, width=18,
           note="Optional. 15 characters, e.g. 27AAPFU0939F1ZV."),
    Column("pan", "PAN", text=True, width=13,
           note="Optional. 10 characters. Taken from the GSTIN when left blank."),
    Column("email", "Email", width=26, note="Optional."),
    Column("phone", "Phone", text=True, width=16, note="Optional. 7-15 digits."),
    Column("address", "Address", ("billing address", "street"), width=32,
           note="Optional. Street address; City, State and Pincode are added after it."),
    Column("city", "City", width=14, note="Optional."),
    Column("state", "State", width=14, note="Optional."),
    Column("pincode", "Pincode", ("pin code", "pin", "zip"), text=True, width=10,
           note="Optional. 6 digits."),
    Column("type", "Party Type", ("type",), choices=("customer", "supplier", "both"), width=13,
           note="customer, supplier or both. Blank means customer."),
]  # fmt: skip

SAMPLE = {
    "name": "Sharma Textiles Pvt Ltd",
    "gstin": "27AAPFU0939F1ZV",
    "pan": "AAPFU0939F",
    "email": "accounts@sharmatextiles.example",
    "phone": "+91 98765 43210",
    "address": "4th Floor, Prestige Tower, 12 MG Road",
    "city": "Pune",
    "state": "Maharashtra",
    "pincode": "411001",
    "type": "customer",
}

INSTRUCTIONS = [
    "One party per row, starting at row 2. Replace the sample row with your own data.",
    "Columns marked * are required. Keep the header row as it is.",
    "Parties already in InvoiceBook (same GSTIN, or same name) are shown as duplicates: "
    "you choose to skip or update each one before anything is imported.",
    "At most 1000 rows per file.",
]

TYPES = {
    "customer": Party.Type.CUSTOMER,
    "supplier": Party.Type.SUPPLIER,
    "vendor": Party.Type.SUPPLIER,
    "both": Party.Type.BOTH,
    "customer & supplier": Party.Type.BOTH,
    "customer and supplier": Party.Type.BOTH,
}
PINCODE_RE = re.compile(r"^\d{6}$")
FIELD_LIMITS = {"name": 255, "email": 255, "address": 800, "city": 100, "state": 100}


def template() -> bytes:
    return build_template(COLUMNS, SAMPLE, "Parties", INSTRUCTIONS)


@dataclass
class PartyRow:
    number: int
    data: dict = field(default_factory=dict)  # cleaned values (only the non-blank ones)
    errors: dict[str, str] = field(default_factory=dict)  # column -> message
    warnings: list[str] = field(default_factory=list)
    match: Party | None = None

    @property
    def status(self) -> str:
        if self.errors:
            return "error"
        return "duplicate" if self.match is not None else "new"


def _key(name: str) -> str:
    return " ".join(name.split()).casefold()


def billing_address(data: dict) -> str:
    """Address, then "City, State Pincode" on the next line."""
    place = ", ".join(part for part in (data.get("city"), data.get("state")) if part)
    place = " ".join(part for part in (place, data.get("pincode")) if part)
    return "\n".join(part for part in (data.get("address"), place) if part)


def _clean(row: Row) -> PartyRow:
    out = PartyRow(number=row.number)

    def text(key: str) -> str:
        value = row.get(key)
        return value if key == "address" else " ".join(value.split())

    for key, limit in FIELD_LIMITS.items():
        value = text(key)
        if len(value) > limit:
            out.errors[key] = f"Keep it to {limit} characters."
        elif value:
            out.data[key] = value
    if not text("name"):
        out.errors["name"] = "Enter the party's name."

    for key, cleaner in (
        ("gstin", validators.clean_gstin),
        ("pan", validators.clean_pan),
        ("email", validators.clean_email),
        ("phone", validators.clean_phone),
    ):
        value = text(key)
        if not value:
            continue
        try:
            out.data[key] = cleaner(value)
        except validators.FieldFormatError as exc:
            out.errors[key] = str(exc)

    gstin, pan = out.data.get("gstin"), out.data.get("pan")
    if gstin and pan and gstin[2:12] != pan:
        out.errors["pan"] = f"Doesn't match the GSTIN, which contains PAN {gstin[2:12]}."
    elif gstin and not pan and "pan" not in out.errors:
        out.data["pan"] = gstin[2:12]

    pincode = text("pincode").replace(" ", "")
    if pincode and not PINCODE_RE.match(pincode):
        out.errors["pincode"] = "A pincode has 6 digits."
    elif pincode:
        out.data["pincode"] = pincode

    party_type = text("type").casefold()
    if party_type and party_type not in TYPES:
        out.errors["type"] = "Use customer, supplier or both."
    elif party_type:
        out.data["type"] = TYPES[party_type]

    if len(billing_address(out.data)) > 1000:
        out.errors["address"] = "The full address is longer than 1000 characters."
    return out


def analyse(workspace: Workspace, upload) -> tuple[list[PartyRow], list[int]]:
    """Parse and validate the file, and find each row's existing party."""
    rows, sample_rows = read_rows(upload, COLUMNS, SAMPLE)
    parties = list(Party.objects.filter(workspace=workspace).order_by("created_at"))
    by_gstin: dict[str, list[Party]] = {}
    by_name: dict[str, list[Party]] = {}
    for party in parties:
        if party.gstin:
            by_gstin.setdefault(party.gstin.upper(), []).append(party)
        by_name.setdefault(_key(party.display_name), []).append(party)

    seen_gstin: dict[str, int] = {}  # GSTIN -> first row number
    seen_name: dict[str, tuple[int, str | None]] = {}  # name -> (first row, its GSTIN)
    results = []
    for row in rows:
        result = _clean(row)
        results.append(result)
        if "name" in result.errors:
            continue
        gstin, name = result.data.get("gstin"), _key(result.data["name"])

        earlier = seen_gstin.get(gstin) if gstin else None
        if earlier is None and name in seen_name:
            first_row, first_gstin = seen_name[name]
            if not gstin or not first_gstin:  # same name, nothing telling them apart
                earlier = first_row
        if earlier is not None:
            result.errors["name"] = f"Same party as row {earlier} of this file."
            continue
        if gstin:
            seen_gstin[gstin] = row.number
        seen_name.setdefault(name, (row.number, gstin))

        if gstin and by_gstin.get(gstin):
            matches = by_gstin[gstin]
        else:
            # Same name is the same party unless both have GSTINs and they differ.
            matches = [
                p for p in by_name.get(name, []) if not gstin or not p.gstin or p.gstin == gstin
            ]
            others = [p for p in by_name.get(name, []) if p not in matches]
            if others and not matches:
                result.warnings.append(
                    "Another party has this name with a different GSTIN; a new one is added."
                )
        if len(matches) > 1:
            result.errors["name"] = (
                f"{len(matches)} parties already match this row; merge them in the app first."
            )
        elif matches:
            result.match = matches[0]
            if result.match.is_archived:
                result.warnings.append("The matching party is archived.")
    return results, sample_rows


def _display(data: dict) -> dict:
    return {
        "name": data.get("name", ""),
        "gstin": data.get("gstin", ""),
        "pan": data.get("pan", ""),
        "email": data.get("email", ""),
        "phone": data.get("phone", ""),
        "address": billing_address(data),
        "type": data.get("type", ""),
    }


def preview_payload(results: list[PartyRow], sample_rows: list[int]) -> dict:
    rows = []
    for result in results:
        entry = {
            "row": result.number,
            "status": result.status,
            "values": _display(result.data),
            "errors": result.errors,
            "warnings": result.warnings,
            "match": None,
        }
        if result.match is not None:
            match = result.match
            entry["match"] = {
                "id": str(match.id),
                "name": match.display_name,
                "gstin": match.gstin,
                "is_archived": match.is_archived,
            }
        rows.append(entry)
    counts = {s: sum(r.status == s for r in results) for s in ("new", "duplicate", "error")}
    return {"rows": rows, "counts": counts, "sample_rows": sample_rows}


def _apply_update(party: Party, data: dict) -> None:
    # A name that differs only in case or spacing is the same name: keep the stored spelling.
    if _key(data["name"]) != _key(party.display_name):
        party.display_name = data["name"]
    for key, attr in (
        ("gstin", "gstin"),
        ("pan", "pan"),
        ("email", "email"),
        ("phone", "phone"),
    ):
        if data.get(key):
            setattr(party, attr, data[key])
    if any(data.get(k) for k in ("address", "city", "state", "pincode")):
        party.billing_address = billing_address(data)
    if data.get("type"):
        party.type = data["type"]
        party.custom_type = ""


AUDIT_FIELDS = ("display_name", "gstin", "pan", "email", "phone", "billing_address", "type")


@transaction.atomic
def confirm(request, workspace: Workspace, upload, decisions: dict[str, str]) -> dict:
    """Import the file. `decisions` maps a duplicate row's number to "update" (else skip)."""
    results, _ = analyse(workspace, upload)
    created = updated = skipped = failed = 0
    outcomes = []
    for result in results:
        outcome = "skipped"
        if result.status == "error":
            failed += 1
            outcome = "error"
        elif result.status == "new":
            data = result.data
            party = Party.objects.create(
                workspace=workspace,
                type=data.get("type", Party.Type.CUSTOMER),
                display_name=data["name"],
                email=data.get("email", ""),
                phone=data.get("phone", ""),
                gstin=data.get("gstin", ""),
                pan=data.get("pan", ""),
                billing_address=billing_address(data),
            )
            log_action(
                request,
                party,
                "created",
                {"display_name": party.display_name, "type": party.type, "source": "excel_import"},
            )
            created += 1
            outcome = "created"
        elif decisions.get(str(result.number)) == "update":
            party = Party.objects.select_for_update().get(pk=result.match.pk, workspace=workspace)
            before = {f: getattr(party, f) for f in AUDIT_FIELDS}
            _apply_update(party, result.data)
            changes = diff(before, {f: getattr(party, f) for f in AUDIT_FIELDS})
            if changes:
                party.save()
                log_action(request, party, "updated", {**changes, "source": "excel_import"})
            updated += 1
            outcome = "updated"
        else:
            skipped += 1
        outcomes.append({"row": result.number, "outcome": outcome})
    return {
        "created": created,
        "updated": updated,
        "skipped": skipped,
        "errors": failed,
        "rows": outcomes,
    }
