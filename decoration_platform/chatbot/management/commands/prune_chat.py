"""Delete chatbot sessions (and their messages) older than the retention window."""

from datetime import timedelta

from django.conf import settings
from django.core.management.base import BaseCommand
from django.utils import timezone

from chatbot.models import ChatSession


class Command(BaseCommand):
    help = "Delete chatbot sessions older than CHAT_RETENTION_DAYS (default 180)."

    def add_arguments(self, parser):
        parser.add_argument(
            "--days",
            type=int,
            default=None,
            help="Retention window in days (defaults to CHAT_RETENTION_DAYS).",
        )
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="Report how many sessions would be deleted without deleting them.",
        )

    def handle(self, *args, **options):
        days = options["days"]
        if days is None:
            days = getattr(settings, "CHAT_RETENTION_DAYS", 180)
        if days < 1:
            self.stderr.write(self.style.ERROR("--days must be at least 1."))
            return

        cutoff = timezone.now() - timedelta(days=days)
        queryset = ChatSession.objects.filter(created_at__lt=cutoff)
        count = queryset.count()

        if options["dry_run"]:
            self.stdout.write(f"{count} chat sessions older than {days} days (dry run).")
            return

        queryset.delete()
        self.stdout.write(
            self.style.SUCCESS(
                f"Deleted {count} chat sessions (and their messages) older than {days} days."
            )
        )
