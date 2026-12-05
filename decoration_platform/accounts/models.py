from django.contrib.auth.models import AbstractUser
from django.db import models
from django.utils import timezone

from core.uploads import avatar_path


class User(AbstractUser):
    class Role(models.TextChoices):
        CLIENT = "CLIENT", "Client"
        OWNER = "OWNER", "Owner"
        ADMIN = "ADMIN", "Admin"

    role = models.CharField(max_length=10, choices=Role.choices, default=Role.CLIENT)
    phone = models.CharField(max_length=30, blank=True)
    avatar = models.ImageField(upload_to=avatar_path, blank=True, null=True)

    # ---- Account security ----
    email_verified = models.BooleanField(default=False)
    totp_secret = models.CharField(max_length=64, blank=True)
    totp_enabled = models.BooleanField(default=False)
    totp_confirmed_at = models.DateTimeField(null=True, blank=True)

    def save(self, *args, **kwargs):
        if self.is_superuser:
            self.role = self.Role.ADMIN
        super().save(*args, **kwargs)

    @property
    def effective_role(self):
        return self.Role.ADMIN if self.is_superuser else self.role

    @property
    def is_privileged(self):
        """Staff or an owner/admin role: accounts that can change business data."""
        return bool(self.is_superuser or self.is_staff or self.role in (self.Role.OWNER, self.Role.ADMIN))

    @property
    def display_name(self):
        return self.get_full_name() or self.username

    @property
    def initial(self):
        return (self.display_name[:1] or "?").upper()

    @property
    def dashboard_url_name(self):
        return {"ADMIN": "admin_portal:dashboard", "OWNER": "owner_portal:dashboard"}.get(
            self.effective_role, "client_portal:dashboard")


class ThrottleCounter(models.Model):
    """Database-backed rate-limit counter, shared by every worker process.

    ``key`` is a scope plus a SHA-256 digest of the identifier, so usernames and
    IP addresses are not stored verbatim.
    """

    key = models.CharField(max_length=128, unique=True)
    count = models.PositiveIntegerField(default=0)
    window_started = models.DateTimeField(default=timezone.now)
    blocked_until = models.DateTimeField(null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "throttle counter"
        verbose_name_plural = "throttle counters"

    def __str__(self):
        return self.key
