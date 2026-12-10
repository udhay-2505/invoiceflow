"""python manage.py send_reminders [--dry-run] — daily automated payment reminders.

Run once a day (cron / Task Scheduler). For every workspace it looks at each confirmed,
non-archived RECEIVABLE (incoming) invoice that is unpaid or partially paid (status engine),
has a due date and a party with an email address. Payables are never reminded.

Cadence (Phase 13): each step is sent at most once per invoice.
    due_soon     within the workspace's reminder window before the due date
    due_today    on the due date
    overdue_1 / overdue_3 / overdue_7 / overdue_14 / overdue_30   days past due
If the job missed a day, only the latest step reached is sent (no backlog burst); earlier
missed steps are skipped. Nothing is sent after overdue_30.

Also skipped: parties that unsubscribed (reminder_opt_out), and invoices already reminded
today. Checks run under the invoice's row lock against ReminderLog, so reruns, even
overlapping ones, send nothing new. A failed send isn't logged, so the next run retries it.
"""

from __future__ import annotations

import sys
from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

from django.core.management.base import BaseCommand
from django.db import transaction

from apps.invoices import portal
from apps.invoices.emails import send_reminder_email
from apps.invoices.models import Invoice, ReminderLog
from apps.invoices.services import annotate_status, workspace_today
from apps.parties.links import unsubscribe_url
from apps.workspaces.audit import log_action
from apps.workspaces.models import Workspace

OVERDUE_STEPS = (1, 3, 7, 14, 30)


def reminder_type_for(days_until_due: int, window: int) -> str | None:
    """The cadence step for an invoice due in `days_until_due` days (negative = overdue)."""
    if days_until_due > window:
        return None
    if days_until_due > 0:
        return ReminderLog.ReminderType.DUE_SOON
    if days_until_due == 0:
        return ReminderLog.ReminderType.DUE_TODAY
    reached = [step for step in OVERDUE_STEPS if step <= -days_until_due]
    return f"overdue_{reached[-1]}" if reached else None


class Command(BaseCommand):
    help = "Email payment reminders for receivables on a due-soon / due / overdue cadence."

    def add_arguments(self, parser):
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="Print what would be sent; send nothing and change nothing.",
        )

    def tick(self) -> str:
        try:
            "✓".encode(sys.stdout.encoding or "utf-8")
            return "✓"
        except (LookupError, UnicodeEncodeError):
            return "[ok]"

    def handle(self, *args, dry_run: bool = False, **options):
        workspaces = list(Workspace.objects.order_by("name"))
        self.stdout.write(f"Checking reminders for {len(workspaces)} workspaces...")
        if dry_run:
            self.stdout.write("(dry run: nothing will be sent or recorded)")
        totals = {"sent": 0, "skipped": 0, "failed": 0, "not_configured": 0}
        for workspace in workspaces:
            self._workspace(workspace, dry_run, totals)
        verb = "Would send" if dry_run else "Total sent"
        self.stdout.write(
            f"{verb}: {totals['sent']}, skipped: {totals['skipped']}, failed: {totals['failed']}"
        )
        if totals["not_configured"]:
            self.stdout.write(
                f"Not sent: {totals['not_configured']} (no email server configured: set "
                "EMAIL_HOST_USER and EMAIL_HOST_PASSWORD in .env)"
            )

    def _candidates(self, workspace: Workspace, today):
        cutoff = today + timedelta(days=workspace.reminder_window_days)
        qs = (
            Invoice.objects.filter(
                workspace=workspace,
                review_status=Invoice.ReviewStatus.CONFIRMED,
                is_archived=False,
                direction=Invoice.Direction.INCOMING,
                due_date__isnull=False,
                due_date__lte=cutoff,
                party__isnull=False,
            )
            .exclude(party__email="")
            .select_related("party", "workspace")
        )
        return list(
            annotate_status(qs, workspace)
            .filter(payment_status__in=["unpaid", "partially_paid"])
            .order_by("due_date", "invoice_number")
        )

    def _skip(self, totals: dict, number: str, reason: str) -> None:
        totals["skipped"] += 1
        self.stdout.write(f"  - Skipped {number}: {reason}")

    def _workspace(self, workspace: Workspace, dry_run: bool, totals: dict) -> None:
        today = workspace_today(workspace)
        tz = ZoneInfo(workspace.timezone)
        day_start = datetime.combine(today, time.min, tzinfo=tz)
        day_end = day_start + timedelta(days=1)
        invoices = [
            invoice
            for invoice in self._candidates(workspace, today)
            if reminder_type_for((invoice.due_date - today).days, workspace.reminder_window_days)
        ]
        if not invoices:
            return
        self.stdout.write(f'Workspace "{workspace.name}": {len(invoices)} invoices need reminders')

        for candidate in invoices:
            number = candidate.invoice_number or "(no number)"
            days = (candidate.due_date - today).days
            kind = reminder_type_for(days, workspace.reminder_window_days)
            to = candidate.party.email.strip()
            if candidate.party.reminder_opt_out:
                self._skip(totals, number, "party opted out of reminders")
                continue
            with transaction.atomic():
                invoice = (
                    Invoice.objects.select_for_update(of=("self",))
                    .select_related("party", "workspace")
                    .get(pk=candidate.pk)
                )
                logs = ReminderLog.objects.filter(invoice=invoice)
                if logs.filter(reminder_type=kind).exists():
                    self._skip(totals, number, f"{kind} already sent")
                    continue
                if logs.filter(sent_at__gte=day_start, sent_at__lt=day_end).exists():
                    self._skip(totals, number, "already reminded today")
                    continue
                if dry_run:
                    totals["sent"] += 1
                    self.stdout.write(
                        f"  {self.tick()} Would send {kind} reminder for {number} to {to}"
                    )
                    continue
                portal.ensure_share_token(invoice)
                result = send_reminder_email(
                    invoice, to, kind, abs(days), unsubscribe_url(invoice.party)
                )
                if result["method"] == "console":
                    # Printed to the terminal only: not recorded, so it goes out for real
                    # once email is configured.
                    totals["not_configured"] += 1
                    self.stdout.write(
                        f"  - Not sent {kind} reminder for {number}: no email server "
                        "configured (printed to the console only)"
                    )
                    continue
                if not result["sent"]:
                    totals["failed"] += 1
                    self.stdout.write(
                        self.style.ERROR(f"  x Failed {kind} reminder for {number} to {to}")
                    )
                    continue
                ReminderLog.objects.create(
                    workspace=workspace, invoice=invoice, sent_to=to, reminder_type=kind
                )
            log_action(
                None,
                invoice,
                "reminder_sent",
                {"to": to, "reminder_type": kind},
                workspace=workspace,
            )
            totals["sent"] += 1
            self.stdout.write(
                self.style.SUCCESS(f"  {self.tick()} Sent {kind} reminder for {number} to {to}")
            )
