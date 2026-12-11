"""python manage.py generate_alerts: raise today's business alerts for every workspace.

Run daily (e.g. 06:00 IST from cron). Reruns are safe: each alert occurrence is created once
(services/alert_engine.py). A failure in one workspace is reported and the others still
run; the command exits non-zero if any failed.
"""

from django.core.management.base import BaseCommand, CommandError

from services.alert_engine import generate_all_alerts


class Command(BaseCommand):
    help = "Generate business alerts for every workspace."

    def handle(self, *args, **options):
        result = generate_all_alerts()
        self.stdout.write(
            f"Generated {result['created']} new alerts across {result['workspaces']} workspaces"
        )
        if result["failed"]:
            raise CommandError(
                f"Failed for {len(result['failed'])} workspace(s): {', '.join(result['failed'])}"
            )
