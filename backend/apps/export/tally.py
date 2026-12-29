"""Tally XML voucher export (TallyPrime: Gateway of Tally > Import > Data > Vouchers).

GET /api/invoices/export/?format=tally&from=&to=&status=&party_id=&company=

Same invoice set and filters as the Excel export (apps/export/xlsx.py). Receivables
(direction "incoming": invoices you send) become Sales vouchers; payables ("outgoing":
bills from suppliers) become Purchase vouchers.

Each voucher is an accounting voucher with these ledger entries:
  party            the invoice total (after the shipping round-off), bill-wise "New Ref"
  Service Income   one entry per line item, its taxable value (after discount);
  / Purchase       for an uploaded invoice (no lines): total - tax
  CGST/SGST/IGST   the tax, summed per type from the lines' split
  Round Off        whatever is left (shipping round-off), only when not zero

Signs follow Tally's own XML convention: a debit is ISDEEMEDPOSITIVE=Yes with a
negative AMOUNT, a credit is ISDEEMEDPOSITIVE=No with a positive AMOUNT. So in a Sales
voucher the party is negative (debit) and income/tax are positive (credits); a Purchase
voucher is the mirror image. The entries of every voucher add up to exactly zero.

The ledger names must exist in the Tally company exactly as written (the party ledger
is the party's display name). Money stays integer paise until it is formatted as rupees
with two decimals for the XML. Invoices without a date are left out (Tally needs one;
confirmed invoices always have a party).
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from datetime import date

from django.db.models import QuerySet
from rest_framework.exceptions import ValidationError

from apps.invoices import line_items as line_math
from apps.invoices import shipping
from apps.invoices.gst import suggested_tax_type
from apps.invoices.models import GstTaxType, Invoice
from apps.workspaces.models import Workspace

XML_CONTENT_TYPE = "application/xml; charset=utf-8"

INCOME_LEDGER = "Service Income"
PURCHASE_LEDGER = "Purchase"
CGST_LEDGER = "CGST"
SGST_LEDGER = "SGST"
IGST_LEDGER = "IGST"
ROUND_OFF_LEDGER = "Round Off"

MAX_COMPANY = 100
MAX_NARRATION = 500

# Characters XML 1.0 can't hold (control characters other than tab/newline/CR).
_ILLEGAL_XML = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff]")


def clean(value) -> str:
    return _ILLEGAL_XML.sub("", "" if value is None else str(value)).strip()


def parse_company(params, workspace: Workspace) -> str:
    """The Tally company the vouchers go into (SVCURRENTCOMPANY): ?company=, else the
    workspace's legal name, else its name. "-" means leave it out (current company)."""
    raw = params.get("company")
    company = clean(" ".join(raw.split())) if raw is not None else ""
    if raw is None or company == "":
        company = clean(workspace.legal_name or workspace.name)
    if len(company) > MAX_COMPANY:
        raise ValidationError({"company": [f"At most {MAX_COMPANY} characters."]})
    return "" if company == "-" else company


def rupees(paise: int) -> str:
    """Integer paise as rupees with two decimals, without float: 2026172 -> "20261.72"."""
    sign = "-" if paise < 0 else ""
    whole, fraction = divmod(abs(int(paise)), 100)
    return f"{sign}{whole}.{fraction:02d}"


def export_filename(today: date) -> str:
    return f"tally_export_{today:%Y%m%d}.xml"


@dataclass
class Entry:
    ledger: str
    paise: int  # > 0
    debit: bool
    party: bool = False


def _sub(parent: ET.Element, tag: str, text: str | None = None) -> ET.Element:
    element = ET.SubElement(parent, tag)
    if text is not None:
        element.text = text
    return element


def _signed(entry: Entry) -> int:
    """Tally's sign: debits are negative."""
    return -entry.paise if entry.debit else entry.paise


def voucher_entries(invoice: Invoice) -> list[Entry]:
    """The ledger entries of `invoice`, party first. They balance to zero."""
    sales = invoice.direction == Invoice.Direction.INCOMING
    # Sales: party Dr, income/tax Cr. Purchase: expense/tax Dr, party Cr.
    party_debit = sales
    other_debit = not sales
    ledger = INCOME_LEDGER if sales else PURCHASE_LEDGER
    total = invoice.total_paise or 0

    lines = list(invoice.line_items.all())  # prefetched, in position order
    entries = [Entry(clean(invoice.party.display_name), total, party_debit, party=True)]
    cgst = sgst = igst = 0
    if lines:
        for line in lines:
            taxable = line.subtotal_paise - line.discount_paise
            if taxable:
                entries.append(Entry(ledger, taxable, other_debit))
            split = line_math.line_split(line)
            cgst, sgst, igst = (
                cgst + split.cgst_paise,
                sgst + split.sgst_paise,
                igst + split.igst_paise,
            )
    else:
        # An uploaded invoice: no lines, so the split follows the GSTINs.
        tax = invoice.tax_amount_paise or 0
        split = line_math.split_tax(
            tax, 0, suggested_tax_type(invoice.workspace, invoice.party) or GstTaxType.IGST
        )
        cgst, sgst, igst = split.cgst_paise, split.sgst_paise, split.igst_paise
        if total - tax:
            entries.append(Entry(ledger, total - tax, other_debit))
    for name, paise in ((CGST_LEDGER, cgst), (SGST_LEDGER, sgst), (IGST_LEDGER, igst)):
        if paise:
            entries.append(Entry(name, paise, other_debit))

    # Whatever doesn't balance yet is the round-off (a shipping invoice's, normally).
    balance = sum(_signed(e) for e in entries)
    if balance:
        # A positive balance is a net credit, so the round-off is a debit (and vice versa).
        entries.append(Entry(ROUND_OFF_LEDGER, abs(balance), debit=balance > 0))
    # Entries with a negative amount (e.g. a negative line) flip side instead.
    for entry in entries:
        if entry.paise < 0:
            entry.paise, entry.debit = -entry.paise, not entry.debit
    return entries


def narration(invoice: Invoice, number: str) -> str:
    party = clean(invoice.party.display_name)
    if invoice.direction == Invoice.Direction.INCOMING:
        text = f"Invoice {number} for {party}"
    else:
        text = f"Bill {number} from {party}"
    descriptions = [clean(line.description) for line in invoice.line_items.all()]
    descriptions = [d for d in dict.fromkeys(descriptions) if d]
    if descriptions:
        text += ": " + "; ".join(descriptions)
    return text if len(text) <= MAX_NARRATION else text[: MAX_NARRATION - 1] + "…"


def add_voucher(parent: ET.Element, invoice: Invoice) -> None:
    sales = invoice.direction == Invoice.Direction.INCOMING
    vch_type = "Sales" if sales else "Purchase"
    number = clean(shipping.display_number(invoice))
    message = _sub(parent, "TALLYMESSAGE", None)
    message.set("xmlns:UDF", "TallyUDF")
    voucher = _sub(message, "VOUCHER")
    # REMOTEID identifies the voucher to Tally; the invoice id is unique across exports.
    voucher.set("REMOTEID", str(invoice.id))
    voucher.set("VCHTYPE", vch_type)
    voucher.set("ACTION", "Create")
    voucher.set("OBJVIEW", "Accounting Voucher View")
    _sub(voucher, "DATE", f"{invoice.invoice_date:%Y%m%d}")
    _sub(voucher, "NARRATION", narration(invoice, number))
    _sub(voucher, "VOUCHERTYPENAME", vch_type)
    _sub(voucher, "VOUCHERNUMBER", number)
    if not sales:
        _sub(voucher, "REFERENCE", number)  # the supplier's bill number
        _sub(voucher, "REFERENCEDATE", f"{invoice.invoice_date:%Y%m%d}")
    party = clean(invoice.party.display_name)
    _sub(voucher, "PARTYLEDGERNAME", party)
    if invoice.party.gstin:
        _sub(voucher, "PARTYGSTIN", clean(invoice.party.gstin))
    _sub(voucher, "CSTFORMISSUETYPE")
    _sub(voucher, "CSTFORMRECVTYPE")
    _sub(voucher, "PERSISTEDVIEW", "Accounting Voucher View")
    _sub(voucher, "ISINVOICE", "No")

    for entry in voucher_entries(invoice):
        element = _sub(voucher, "ALLLEDGERENTRIES.LIST")
        _sub(element, "LEDGERNAME", entry.ledger)
        _sub(element, "ISDEEMEDPOSITIVE", "Yes" if entry.debit else "No")
        if entry.party:
            _sub(element, "ISPARTYLEDGER", "Yes")
        amount = rupees(_signed(entry))
        _sub(element, "AMOUNT", amount)
        if entry.party:
            bill = _sub(element, "BILLALLOCATIONS.LIST")
            _sub(bill, "NAME", number)
            _sub(bill, "BILLTYPE", "New Ref")
            _sub(bill, "AMOUNT", amount)


def exportable(qs: QuerySet[Invoice]) -> QuerySet[Invoice]:
    """Tally needs a party ledger and a date."""
    return qs.filter(party__isnull=False, invoice_date__isnull=False)


def build_xml(qs: QuerySet[Invoice], company: str) -> tuple[bytes, int]:
    """The XML bytes and the number of vouchers written."""
    envelope = ET.Element("ENVELOPE")
    header = _sub(envelope, "HEADER")
    _sub(header, "TALLYREQUEST", "Import Data")
    import_data = _sub(_sub(envelope, "BODY"), "IMPORTDATA")
    request_desc = _sub(import_data, "REQUESTDESC")
    _sub(request_desc, "REPORTNAME", "Vouchers")
    static = _sub(request_desc, "STATICVARIABLES")
    if company:
        _sub(static, "SVCURRENTCOMPANY", company)
    request_data = _sub(import_data, "REQUESTDATA")
    count = 0
    for invoice in exportable(qs):
        add_voucher(request_data, invoice)
        count += 1
    ET.indent(envelope, space="  ")
    body = ET.tostring(envelope, encoding="unicode")
    return ('<?xml version="1.0" encoding="UTF-8"?>\n' + body + "\n").encode("utf-8"), count
