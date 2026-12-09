"""python manage.py send_reminders [--dry-run] — daily automated payment reminders.

Run once a day (cron / Task Scheduler). For every workspace it emails the party of each
confirmed, non-archived RECEIVABLE (incoming) invoice that is unpaid or partially paid
(status engine), has a due date and a party email, and is:
    due_soon   0 < days until due <= the workspace's reminder window
    due_today  due today
    overdue    past due
Payables (outgoing invoices) are never reminded: those are bills you owe.

Idempotent: an invoice gets at most one reminder per day (the workspace's day), checked
against ReminderLog under the invoice's row lock, so a second run, even overlapping, sends
nothing new. A failed send isn't logged, so the next run retries it.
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
from apps.workspaces.audit import log_action
from apps.workspaces.models import Workspace


def reminder_type_for(days_until_due: int) -> str:
    if days_until_due < 0:
        return ReminderLog.ReminderType.OVERDUE
    if days_until_due == 0:
        return ReminderLog.ReminderType.DUE_TODAY
    return ReminderLog.ReminderType.DUE_SOON


class Command(BaseCommand):
    help = "Email payment reminders for due-soon, due-today and overdue receivables (daily)."

    def add_arguments(self, parser):
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="Print what would be sent; send nothing and change nothing.",
        )

    def mark(self, ok: bool) -> str:
        symbol = "✓" if ok else "-"
        try:
            symbol.encode(sys.stdout.encoding or "utf-8")
        except (LookupError, UnicodeEncodeError):
            symbol = "[ok]" if ok else "-"
        return symbol

    def handle(self, *args, dry_run: bool = False, **options):
        workspaces = list(Workspace.objects.order_by("name"))
        self.stdout.write(f"Checking reminders for {len(workspaces)} workspaces...")
        if dry_run:
            self.stdout.write("(dry run: nothing will be sent or recorded)")
        totals = {"sent": 0, "skipped": 0, "failed": 0}
        for workspace in workspaces:
            self._workspace(workspace, dry_run, totals)
        verb = "Would send" if dry_run else "Total sent"
        self.stdout.write(
            f"{verb}: {totals['sent']}, skipped: {totals['skipped']}, failed: {totals['failed']}"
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

    def _workspace(self, workspace: Workspace, dry_run: bool, totals: dict) -> None:
        today = workspace_today(workspace)
        tz = ZoneInfo(workspace.timezone)
        day_start = datetime.combine(today, time.min, tzinfo=tz)
        day_end = day_start + timedelta(days=1)
        invoices = self._candidates(workspace, today)
        if not invoices:
            return
        self.stdout.write(f'Workspace "{workspace.name}": {len(invoices)} invoices need reminders')

        for candidate in invoices:
            number = candidate.invoice_number or "(no number)"
            days = (candidate.due_date - today).days
            kind = reminder_type_for(days)
            to = candidate.party.email.strip()
            with transaction.atomic():
                invoice = (
                    Invoice.objects.select_for_update(of=("self",))
                    .select_related("party", "workspace")
                    .get(pk=candidate.pk)
                )
                already = ReminderLog.objects.filter(
                    invoice=invoice, sent_at__gte=day_start, sent_at__lt=day_end
                ).exists()
                if already:
                    totals["skipped"] += 1
                    self.stdout.write(f"  - Skipped {number}: already reminded today")
                    continue
                if dry_run:
                    totals["sent"] += 1
                    self.stdout.write(
                        f"  {self.mark(True)} Would send {kind} reminder for {number} to {to}"
                    )
                    continue
                portal.ensure_share_token(invoice)
                ok = send_reminder_email(invoice, to, kind, abs(days))
                if not ok:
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
                self.style.SUCCESS(f"  {self.mark(True)} Sent {kind} reminder for {number} to {to}")
            )
