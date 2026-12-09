"""python manage.py cleanup_pending — delete abandoned uploads.

Removes invoices still in pending_review more than 24 hours after they were created,
together with their documents (rows and stored files) and extraction records. Confirmed
invoices are never touched. Safe to run from cron: each invoice is re-checked under a row
lock, so one that is confirmed while the command runs is left alone, and running it twice
deletes nothing the second time.
"""

from __future__ import annotations

from datetime import timedelta

from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone

from apps.documents.models import Document
from apps.invoices.models import Invoice
from apps.invoices.services import delete_stored_files

MAX_AGE = timedelta(hours=24)


class Command(BaseCommand):
    help = "Delete invoices left in pending_review for more than 24 hours, with their documents."

    def handle(self, *args, **options):
        cutoff = timezone.now() - MAX_AGE
        stale = Invoice.objects.filter(
            review_status=Invoice.ReviewStatus.PENDING_REVIEW, created_at__lt=cutoff
        )
        invoices = documents = 0
        for invoice_id in list(stale.values_list("pk", flat=True)):
            with transaction.atomic():
                invoice = stale.select_for_update().filter(pk=invoice_id).first()
                if invoice is None:  # confirmed or deleted since the query above
                    continue
                docs = Document.objects.filter(invoice=invoice)
                keys = list(docs.values_list("storage_key", flat=True))
                docs.delete()
                invoice.delete()  # cascades to its extraction record
            delete_stored_files(keys)  # only once the rows are really gone
            invoices += 1
            documents += len(keys)
        self.stdout.write(
            f"Deleted {invoices} pending invoice(s) and {documents} document(s) "
            f"older than 24 hours."
        )
