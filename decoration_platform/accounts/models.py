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


class RecoveryCode(models.Model):
    """One-time TOTP recovery code, stored as a SHA-256 digest.

    Codes are random 10-character secrets (~50 bits), so a fast digest is enough:
    unlike a password there is nothing to guess from a dictionary, and skipping
    the slow Argon2 hasher keeps checking the whole set cheap. Each code can be
    used once; ``used_at`` records when.
    """

    user = models.ForeignKey("accounts.User", on_delete=models.CASCADE, related_name="recovery_codes")
    code_hash = models.CharField(max_length=64)
    used_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "recovery code"
        verbose_name_plural = "recovery codes"
        indexes = [models.Index(fields=["user", "used_at"])]

    def __str__(self):
        state = "used" if self.used_at else "unused"
        return f"recovery code for user {self.user_id} ({state})"
