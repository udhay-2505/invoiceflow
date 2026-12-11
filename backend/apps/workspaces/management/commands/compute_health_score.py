"""python manage.py compute_health_score: save this week's business health score.

Run weekly (e.g. Sunday 00:00 IST from cron). For every workspace it computes the score
(services/health_score.py) and upserts that day's BusinessHealthSnapshot, so reruns on the
same day overwrite rather than duplicate. A failure in one workspace is reported and the
others still run; the command exits non-zero if any failed.
"""

from __future__ import annotations

import logging

from django.core.management.base import BaseCommand, CommandError

from apps.workspaces.models import Workspace
from services.health_score import save_health_snapshot

logger = logging.getLogger(__name__)


class Command(BaseCommand):
    help = "Compute and save the business health score for every workspace."

    def handle(self, *args, **options):
        done, failed = 0, []
        for workspace in Workspace.objects.order_by("created_at", "id").iterator():
            try:
                save_health_snapshot(workspace)
            except Exception:  # one workspace's failure must not stop the rest
                logger.exception("Health score failed for workspace %s", workspace.pk)
                failed.append(str(workspace.pk))
                continue
            done += 1
        self.stdout.write(f"Computed health score for {done} workspaces")
        if failed:
            raise CommandError(f"Failed for {len(failed)} workspace(s): {', '.join(failed)}")
