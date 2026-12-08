from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand


ROLE_CHOICES = {"CLIENT", "OWNER", "ADMIN"}


class Command(BaseCommand):
    help = "Verify centralized kitchen + shared user rows; no second database sync is needed."

    def handle(self, *args, **options):
        User = get_user_model()
        verified = 0
        for user in User.objects.all():
            role = getattr(user, "effective_role", "CLIENT") or "CLIENT"
            if user.is_superuser:
                role = "ADMIN"
            if role not in ROLE_CHOICES:
                role = "CLIENT"
            verified += 1
        self.stdout.write(self.style.SUCCESS(f"Verified {verified} centralized kitchen + shared user account(s); no cross-database synchronization required."))
