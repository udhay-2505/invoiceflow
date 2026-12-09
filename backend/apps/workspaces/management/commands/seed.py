"""python manage.py seed — load a realistic demo workspace.

Idempotent: if demo@invoiceflow.app already exists it prints a message and does nothing.
Everything is created in one transaction (stored files are removed if it fails).

Creates: the "Demo Company" workspace + demo user (default custom fields come with the
workspace), 5 parties with custom field values, 20 confirmed invoices over the last 90
days (12 incoming / 8 outgoing; 6 fully paid incl. 1 overpaid, 5 partially paid, 9 unpaid;
overdue, due soon, not due and no-due-date), plus 1 archived invoice with no payments.
Each invoice gets a small generated PDF so the document viewer has something to show, and
the actions are written to the audit log.
"""

from __future__ import annotations

import io
import sys
import uuid
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from django.core.management.base import BaseCommand
from django.db import transaction

from apps.auth_ext.models import User
from apps.auth_ext.services import register_user
from apps.documents.models import Document
from apps.invoices.models import Invoice
from apps.invoices.services import workspace_today
from apps.parties.models import CustomFieldDefinition, CustomFieldValue, Party
from apps.parties.validators import clean_gstin, clean_pan, gstin_check_char
from apps.payments.models import Payment
from apps.workspaces.models import AuditLog, Workspace
from services.storage import get_storage_backend

DEMO_EMAIL = "demo@invoiceflow.app"
DEMO_PASSWORD = "Demo@1234"
DEMO_NAME = "Demo User"
GST_RATE_PERCENT = 18


def gstin(state: str, pan: str) -> str:
    """A GSTIN with a valid check character (validated by the app's own rules)."""
    first14 = f"{state}{pan}1Z"
    return clean_gstin(first14 + gstin_check_char(first14))


# --- parties -----------------------------------------------------------------------


@dataclass(frozen=True)
class PartySpec:
    key: str
    display_name: str
    type: str
    pan: str
    state: str | None  # GST state code; None = no GSTIN
    contact: str
    email: str
    phone: str
    address: str
    credit_limit: str | None
    terms: str | None


PARTIES = [
    PartySpec(
        "acme",
        "Acme Supplies Pvt Ltd",
        "supplier",
        "AAKCA4521E",
        "27",
        "Rohit Mehta",
        "accounts@acmesupplies.example",
        "+91 98200 11223",
        "Plot 14, MIDC Andheri East, Mumbai 400093",
        "500000",
        "Net 30",
    ),
    PartySpec(
        "globaltech",
        "GlobalTech Solutions",
        "customer",
        "AABCG7788K",
        "29",
        "Priya Raman",
        "finance@globaltech.example",
        "+91 80 4123 5566",
        "4th Floor, Embassy Tech Square, Bengaluru 560103",
        "1000000",
        "Net 45",
    ),
    PartySpec(
        "meridian",
        "Meridian Workspace Solutions",
        "both",
        "AAFCM3344Q",
        "27",
        "Kavita Joshi",
        "billing@meridianworkspace.example",
        "+91 20 6744 1290",
        "Level 2, Panchshil Business Park, Pune 411014",
        "250000",
        "Net 15",
    ),
    PartySpec(
        "arun",
        "Arun Gandhi Consulting",
        "customer",
        "AGRPG4455H",
        None,
        "Arun Gandhi",
        "arun@gandhiconsulting.example",
        "+91 98450 77881",
        "22 Residency Road, Bengaluru 560025",
        None,
        "Due on receipt",
    ),
    PartySpec(
        "fastship",
        "FastShip Logistics",
        "supplier",
        "AAACF9900L",
        "07",
        "Manoj Verma",
        "ops@fastship.example",
        "+91 11 4567 8800",
        "Unit 9, Okhla Industrial Area Phase II, New Delhi 110020",
        "100000",
        "Net 7",
    ),
]

# --- invoices ----------------------------------------------------------------------
# Each row: number, party, direction, invoice date (days ago), due date (days from today;
# None = no due date), total in rupees, payments. A payment is (days ago, amount, method,
# reference). Payment dates are relative to today, so the dashboard's current week/month
# always shows activity whenever you seed; they never fall before the invoice date.
IN, OUT = "incoming", "outgoing"

INVOICES = [
    # 12 incoming (receivables)
    (
        "INV-2026-001",
        "globaltech",
        IN,
        88,
        -58,
        450000,
        [
            (68, 250000, "bank_transfer", "UTR418823001"),
            (48, 200000, "bank_transfer", "UTR418823417"),
        ],
    ),  # paid in two instalments
    ("INV-2026-002", "arun", IN, 80, -50, 18500, [(68, 18500, "upi", "UPI/402211857733")]),  # paid
    (
        "INV-2026-003",
        "meridian",
        IN,
        75,
        -45,
        125000,
        [(45, 50000, "cheque", "CHQ 004512")],
    ),  # partial
    (
        "INV-2026-004",
        "globaltech",
        IN,
        66,
        -36,
        780000,
        [
            (41, 200000, "bank_transfer", "UTR419101145"),
            (6, 100000, "bank_transfer", "UTR419377002"),
        ],
    ),  # partial, overdue
    ("INV-2026-005", "arun", IN, 60, -30, 9500, []),  # unpaid, overdue
    (
        "INV-2026-006",
        "meridian",
        IN,
        52,
        -22,
        65000,
        [(4, 66000, "bank_transfer", "UTR420015560")],
    ),  # overpaid by 1,000 (confirmed)
    ("INV-2026-007", "globaltech", IN, 45, -15, 185000, []),  # unpaid, overdue
    ("INV-2026-008", "arun", IN, 38, None, 22000, []),  # unpaid, no due date
    (
        "INV-2026-009",
        "globaltech",
        IN,
        30,
        3,
        340000,
        [(2, 100000, "upi", "UPI/402987110254")],
    ),  # partial
    ("INV-2026-010", "meridian", IN, 21, 6, 54000, []),  # unpaid, due soon
    ("INV-2026-011", "arun", IN, 12, 18, 15000, []),  # unpaid, not due
    ("INV-2026-012", "globaltech", IN, 5, 25, 950000, []),  # unpaid, not due
    # 8 outgoing (payables)
    (
        "AS/26/0141",
        "acme",
        OUT,
        85,
        -55,
        320000,
        [(57, 320000, "bank_transfer", "UTR417700981")],
    ),  # paid
    ("FSL-7712", "fastship", OUT, 70, -40, 12500, [(65, 12500, "cash", "")]),  # paid
    ("AS/26/0158", "acme", OUT, 58, -28, 96000, [(38, 40000, "cheque", "CHQ 118803")]),  # partial
    ("MWS-B-221", "meridian", OUT, 47, -17, 6800, []),  # unpaid, overdue
    (
        "FSL-7790",
        "fastship",
        OUT,
        33,
        None,
        24000,
        [(25, 24000, "upi", "UPI/403310045672")],
    ),  # paid
    ("AS/26/0173", "acme", OUT, 26, 4, 160000, []),  # unpaid, due soon
    ("FSL-7815", "fastship", OUT, 14, 16, 18000, [(1, 6000, "upi", "UPI/403677120098")]),  # partial
    ("MWS-B-236", "meridian", OUT, 7, 23, 410000, []),  # unpaid, not due
]
ARCHIVED = ("INV-2025-118", "globaltech", IN, 89, -59, 15000)  # archived, no payments

DESCRIPTIONS = {
    "globaltech": "Annual software support and implementation services",
    "arun": "Advisory retainer: process review",
    "meridian": "Managed office space and facilities services",
    "acme": "Office furniture and fit-out supplies",
    "fastship": "Freight and courier charges",
}


def split_gst(total_paise: int) -> tuple[int, int]:
    """Subtotal and tax for a GST-inclusive total (subtotal + tax == total exactly)."""
    subtotal = round(total_paise * 100 / (100 + GST_RATE_PERCENT))
    return subtotal, total_paise - subtotal


def demo_pdf(lines: list[str]) -> bytes:
    """A small, valid one-page PDF showing the invoice's key details."""
    escaped = [line.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)") for line in lines]
    body = "BT /F1 12 Tf 56 780 Td 18 TL " + " ".join(f"({t}) '" for t in escaped) + " ET"
    objects = [
        "<< /Type /Catalog /Pages 2 0 R >>",
        "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Contents 4 0 R "
        "/Resources << /Font << /F1 5 0 R >> >> >>",
        f"<< /Length {len(body)} >>\nstream\n{body}\nendstream",
        "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    out = b"%PDF-1.4\n"
    offsets = []
    for number, obj in enumerate(objects, 1):
        offsets.append(len(out))
        out += f"{number} 0 obj\n{obj}\nendobj\n".encode("latin-1")
    xref = len(out)
    out += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode()
    out += b"".join(f"{o:010d} 00000 n \n".encode() for o in offsets)
    out += (
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n"
    ).encode()
    return out


def rupees(paise: int) -> str:
    whole, frac = divmod(paise, 100)
    return f"INR {whole:,}.{frac:02d}"


class Command(BaseCommand):
    help = "Load demo data (idempotent). Login: demo@invoiceflow.app / Demo@1234"

    def ok(self, message: str) -> None:
        # "✓" where the console can print it (Windows pipes may be cp1252).
        mark = "✓"
        try:
            mark.encode(sys.stdout.encoding or "utf-8")
        except (LookupError, UnicodeEncodeError):
            mark = "[ok]"
        self.stdout.write(self.style.SUCCESS(f"{mark} {message}"))

    def handle(self, *args, **options):
        if User.objects.filter(email__iexact=DEMO_EMAIL).exists():
            self.stdout.write("Demo workspace already exists. Skipping.")
            return

        storage = get_storage_backend()
        saved_keys: list[str] = []
        try:
            with transaction.atomic():
                self._seed(storage, saved_keys)
        except Exception:
            for key in saved_keys:  # the rows rolled back; don't leave their files behind
                storage.delete(key)
            raise
        self.ok(f"Seed complete. Login: {DEMO_EMAIL} / {DEMO_PASSWORD}")

    # --------------------------------------------------------------------------------

    def _seed(self, storage, saved_keys: list[str]) -> None:
        user = register_user(
            name=DEMO_NAME, email=DEMO_EMAIL, password=DEMO_PASSWORD, workspace_name="Demo Company"
        )
        workspace: Workspace = user.profile.workspace
        workspace.legal_name = "Demo Company Pvt Ltd"
        workspace.gstin = gstin("27", "AADCD1234F")  # valid check digit
        workspace.address_line1 = "301, Business Bay, Baner Road"
        workspace.city = "Pune"
        workspace.state = "Maharashtra"
        workspace.pincode = "411045"
        workspace.country = "IN"
        workspace.pan = "AADCD1234F"
        workspace.phone = "+91 20 4000 1234"
        workspace.email = "accounts@democompany.example"
        workspace.website = "https://democompany.example"
        workspace.default_payment_terms_days = 30
        workspace.timezone = "Asia/Kolkata"
        workspace.reminder_window_days = 7
        workspace.save()
        self.ok(f"Workspace created: {workspace.name}")
        self.ok(f"User created: {user.email}")
        # Default tax rates come with the workspace (apps/workspaces/services.py).
        self.ok(f"{workspace.tax_rates.count()} tax rates seeded (default GST 18%)")

        tz = ZoneInfo(workspace.timezone)
        today = workspace_today(workspace)

        def at(day: date, hour: int = 10) -> datetime:
            return datetime.combine(day, time(hour), tzinfo=tz)

        def audit(entity_type: str, entity_id, action: str, when: datetime, changes=None):
            AuditLog.objects.create(
                workspace=workspace,
                actor=user,
                entity_type=entity_type,
                entity_id=entity_id,
                action=action,
                changes=changes,
            )
            AuditLog.objects.filter(entity_id=entity_id, action=action).update(created_at=when)

        # Custom fields come with the workspace (PAN Number, Credit Limit, Payment Terms).
        definitions = {
            d.label: d for d in CustomFieldDefinition.objects.filter(workspace=workspace)
        }

        parties: dict[str, Party] = {}
        for spec in PARTIES:
            party = Party.objects.create(
                workspace=workspace,
                type=spec.type,
                display_name=spec.display_name,
                company_name=spec.display_name,
                contact_person=spec.contact,
                email=spec.email,
                phone=spec.phone,
                billing_address=spec.address,
                gstin=gstin(spec.state, spec.pan) if spec.state else "",
                notes="",
            )
            values = {
                "PAN Number": clean_pan(spec.pan),
                "Credit Limit": spec.credit_limit,
                "Payment Terms": spec.terms,
            }
            for label, value in values.items():
                if value and label in definitions:
                    CustomFieldValue.objects.create(
                        workspace=workspace,
                        party=party,
                        definition=definitions[label],
                        value_text=value,
                    )
            audit("party", party.id, "created", at(today - timedelta(days=95)))
            parties[spec.key] = party
        self.ok(f"{len(parties)} parties created")

        def make_invoice(number, party_key, direction, days_ago, due_in, total_rupees):
            invoice_date = today - timedelta(days=days_ago)
            total = total_rupees * 100
            subtotal, tax = split_gst(total)
            party = parties[party_key]
            invoice = Invoice.objects.create(
                workspace=workspace,
                party=party,
                direction=direction,
                invoice_number=number,
                invoice_date=invoice_date,
                due_date=None if due_in is None else today + timedelta(days=due_in),
                currency="INR",
                description=DESCRIPTIONS[party_key],
                subtotal_paise=subtotal,
                discount_paise=0,
                tax_amount_paise=tax,
                total_paise=total,
                review_status=Invoice.ReviewStatus.CONFIRMED,
                created_by=user,
            )
            Invoice.objects.filter(pk=invoice.pk).update(created_at=at(invoice_date))

            seller, buyer = (
                (workspace.legal_name, party.display_name)
                if direction == IN
                else (party.display_name, workspace.legal_name)
            )
            pdf = demo_pdf(
                [
                    "TAX INVOICE",
                    seller,
                    f"Invoice No: {number}",
                    f"Invoice Date: {invoice_date.isoformat()}",
                    f"Due Date: {invoice.due_date.isoformat() if invoice.due_date else '-'}",
                    f"Bill To: {buyer}",
                    DESCRIPTIONS[party_key],
                    f"Subtotal: {rupees(subtotal)}",
                    f"GST {GST_RATE_PERCENT}%: {rupees(tax)}",
                    f"Total: {rupees(total)}",
                    "(Demo document generated by manage.py seed)",
                ]
            )
            key = storage.save(
                io.BytesIO(pdf), f"{number}.pdf", "application/pdf", workspace_id=str(workspace.id)
            )
            saved_keys.append(key)
            Document.objects.create(
                workspace=workspace,
                invoice=invoice,
                original_filename=f"{number.replace('/', '-')}.pdf",
                storage_key=key,
                mime_type="application/pdf",
                size_bytes=len(pdf),
                uploaded_by=user,
            )
            audit("invoice", invoice.id, "created", at(invoice_date, 10))
            audit("invoice", invoice.id, "confirmed", at(invoice_date, 11), {"total": total_rupees})
            return invoice

        payment_count = 0
        for number, party_key, direction, days_ago, due_in, total, payments in INVOICES:
            invoice = make_invoice(number, party_key, direction, days_ago, due_in, total)
            paid_so_far = 0
            for paid_days_ago, amount, method, reference in payments:
                # Never before the invoice date, never in the future.
                paid_on = max(today - timedelta(days=paid_days_ago), invoice.invoice_date)
                paid_so_far += amount * 100
                overpays = paid_so_far > invoice.total_paise
                payment = Payment.objects.create(
                    workspace=workspace,
                    invoice=invoice,
                    amount_paise=amount * 100,
                    payment_date=paid_on,
                    method=method,
                    reference=reference,
                    idempotency_key=uuid.uuid4(),
                    is_overpayment_confirmed=overpays,
                    created_by=user,
                )
                Payment.objects.filter(pk=payment.pk).update(created_at=at(paid_on, 15))
                audit(
                    "payment",
                    payment.id,
                    "payment_added",
                    at(paid_on, 15),
                    {
                        "amount": f"{amount}.00",
                        "payment_date": paid_on.isoformat(),
                        "method": method,
                    },
                )
                if overpays:
                    audit("payment", payment.id, "overpayment_confirmed", at(paid_on, 15))
                payment_count += 1

        archived = make_invoice(*ARCHIVED)
        Invoice.objects.filter(pk=archived.pk).update(is_archived=True)
        audit("invoice", archived.id, "archived", at(today - timedelta(days=3)))
        self.ok(f"{len(INVOICES)} invoices created (+1 archived)")
        self.ok(f"Payments recorded ({payment_count})")
