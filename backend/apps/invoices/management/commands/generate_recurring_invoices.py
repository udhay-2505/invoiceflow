"""python manage.py generate_recurring_invoices [--dry-run] — run once a day.

For every active recurring schedule whose next_date has arrived (in its workspace's
timezone) and isn't past its end_date, creates the invoice for that occurrence:
pending review, numbered like a manual invoice, with the schedule's lines copied and every
amount computed server-side (apps/invoices/line_items.py). Then advances next_date by the
schedule's frequency (weekly +7 days, monthly +1 month, quarterly +3, yearly +12).

If the job missed days, each missed occurrence gets its own invoice (dated on that
occurrence), at most MAX_CATCH_UP per schedule per run. Each occurrence is generated in its
own transaction under the schedule's row lock and re-checked there, so reruns and
overlapping runs never generate an occurrence twice; one failure doesn't stop the others.

Schedule it daily: a cron line such as
    15 0 * * *  cd /app/backend && python manage.py generate_recurring_invoices
or a Railway cron service running the same command (see README, "Scheduled jobs").
"""

from __future__ import annotations

import logging
from datetime import timedelta

from django.core.management.base import BaseCommand
from django.utils import timezone

from apps.invoices import recurring as service
from apps.invoices.models import RecurringInvoice
from apps.invoices.services import workspace_today
from apps.workspaces.audit import log_action
from invoiceflow.utils.fields import paise_to_str

logger = logging.getLogger(__name__)

# The furthest-ahead timezone is UTC+14: no workspace's "today" is later than this.
LATEST_UTC_OFFSET = timedelta(hours=14)


class Command(BaseCommand):
    help = "Generate the invoices of recurring schedules that are due today (run daily)."

    def add_arguments(self, parser):
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="List what would be generated; create nothing and change nothing.",
        )

    def handle(self, *args, dry_run: bool = False, **options):
        horizon = (timezone.now() + LATEST_UTC_OFFSET).date()
        schedule_ids = list(
            service.due_schedules(horizon)
            .order_by("next_date", "created_at")
            .values_list("pk", flat=True)
        )
        self.stdout.write(f"Checking {len(schedule_ids)} recurring schedule(s) that may be due...")
        if dry_run:
            self.stdout.write("(dry run: nothing will be created or changed)")
        generated = failed = 0
        for schedule_id in schedule_ids:
            if dry_run:
                generated += self._preview(schedule_id)
                continue
            for _ in range(service.MAX_CATCH_UP):
                try:
                    result = service.generate_one(schedule_id)
                except Exception:  # noqa: BLE001 — one bad schedule must not stop the run
                    logger.exception("Recurring invoice %s: generation failed", schedule_id)
                    self.stderr.write(f"  ! Failed for schedule {schedule_id} (see server log)")
                    failed += 1
                    break
                if result is None:
                    break
                generated += 1
                self._report(result)
        verb = "Would generate" if dry_run else "Generated"
        self.stdout.write(f"{verb}: {generated} invoice(s), failed: {failed}")

    def _report(self, result: service.Generated) -> None:
        invoice = result.invoice
        total = paise_to_str(invoice.total_paise)
        party = invoice.party.display_name if invoice.party_id else "?"
        message = (
            f"  + {invoice.invoice_number} for {party} dated {result.occurrence.isoformat()}: "
            f"{invoice.currency} {total} (pending review)"
        )
        self.stdout.write(message)
        logger.info(
            "Recurring invoice %s generated invoice %s (%s, %s %s)",
            invoice.recurring_invoice_id,
            invoice.pk,
            result.occurrence.isoformat(),
            invoice.currency,
            total,
        )
        log_action(
            None,
            invoice,
            "created",
            {
                "source": "recurring",
                "recurring_invoice_id": invoice.recurring_invoice_id,
                "invoice_number": invoice.invoice_number,
                "invoice_date": result.occurrence,
                "total": total,
            },
            workspace=invoice.workspace,
        )

    def _preview(self, schedule_id) -> int:
        recurring = (
            RecurringInvoice.objects.select_related("workspace", "party")
            .filter(pk=schedule_id)
            .first()
        )
        if recurring is None:
            return 0
        dates = service.due_occurrences(recurring, workspace_today(recurring.workspace))
        for when in dates:
            self.stdout.write(
                f"  would generate: {recurring.party.display_name}, "
                f"{recurring.get_frequency_display().lower()}, dated {when.isoformat()}"
            )
        return len(dates)
