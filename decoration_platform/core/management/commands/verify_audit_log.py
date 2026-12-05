"""Recompute the audit-log hash chain and fail if any link is broken."""
from django.core.management.base import BaseCommand

from core.audit_chain import verify_audit_chain


class Command(BaseCommand):
    help = "Verify that the audit log hash chain is intact (run after every deploy and on a schedule)."

    def add_arguments(self, parser):
        parser.add_argument(
            "--since-id",
            type=int,
            default=0,
            help="Only walk entries after this id, still checking the link from it.",
        )

    def handle(self, *args, **options):
        since = options["since_id"]
        if since < 0:
            self.stderr.write(self.style.ERROR("--since-id cannot be negative."))
            raise SystemExit(2)
        result = verify_audit_chain(since_id=since)
        if not result.ok:
            self.stderr.write(
                self.style.ERROR(
                    f"Audit chain broken at entry {result.broken_id}: {result.reason}. "
                    "Treat the log as untrusted and preserve a copy before investigating."
                )
            )
            raise SystemExit(1)
        self.stdout.write(
            self.style.SUCCESS(f"Audit chain intact: {result.checked} entries verified.")
        )
