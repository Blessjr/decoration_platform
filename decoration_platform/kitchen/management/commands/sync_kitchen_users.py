from django.core.management.base import BaseCommand

from accounts.models import User as DecorationUser
from kitchen.models import KitchenUser
from kitchen.sync import sync_to_decoration, sync_to_kitchen


class Command(BaseCommand):
    help = "Backfill + reconcile existing Imma's Decor <-> kitchen credentials/profile (both directions; no raw passwords)."

    def add_arguments(self, parser):
        parser.add_argument("--direction", choices=["both","decoration-to-kitchen","kitchen-to-decoration"], default="both")

    def handle(self, *args, **options):
        direction=options["direction"]; synced=0
        if direction in ("both","decoration-to-kitchen"):
            for u in DecorationUser.objects.using("default").all():
                if sync_to_kitchen(u, source="decoration"): synced += 1
        if direction in ("both","kitchen-to-decoration"):
            for k in KitchenUser.objects.using("kitchen").all():
                if sync_to_decoration(k, source="kitchen"): synced += 1
        self.stdout.write(self.style.SUCCESS(f"Synced {synced} account provisioning operation(s); conflicts logged."))
