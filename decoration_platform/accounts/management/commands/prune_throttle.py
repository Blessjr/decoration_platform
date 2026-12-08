"""Delete rate-limit counters that have not been touched in a long time.

Every failed sign-in, 2FA attempt, registration and reset request leaves one row
in ``ThrottleCounter`` (keyed by a hashed identifier). Without pruning that table
grows with the lifetime of the site, so schedule this alongside the other
retention jobs.

Rows older than the window cannot be an active lockout: the longest block is one
hour, so the default 30-day window only removes forgotten counters.
"""
from datetime import timedelta

from django.conf import settings
from django.core.management.base import BaseCommand
from django.utils import timezone

from accounts.models import ThrottleCounter


class Command(BaseCommand):
    help = "Delete throttle counters untouched for THROTTLE_RETENTION_DAYS (default 30)."

    def add_arguments(self, parser):
        parser.add_argument(
            "--days",
            type=int,
            default=None,
            help="Retention window in days (defaults to THROTTLE_RETENTION_DAYS).",
        )
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="Report how many counters would be deleted without deleting them.",
        )

    def handle(self, *args, **options):
        days = options["days"]
        if days is None:
            days = getattr(settings, "THROTTLE_RETENTION_DAYS", 30)
        if days < 1:
            self.stderr.write(self.style.ERROR("--days must be at least 1."))
            return

        cutoff = timezone.now() - timedelta(days=days)
        queryset = ThrottleCounter.objects.filter(updated_at__lt=cutoff)
        count = queryset.count()

        if options["dry_run"]:
            self.stdout.write(f"{count} throttle counters older than {days} days (dry run).")
            return

        deleted, _ = queryset.delete()
        self.stdout.write(
            self.style.SUCCESS(f"Deleted {deleted} throttle counters older than {days} days.")
        )
