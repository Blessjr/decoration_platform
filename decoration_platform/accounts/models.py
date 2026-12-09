from django.contrib.auth.models import AbstractUser
from django.db import models
from django.db.models import Q
from django.db.models.functions import Lower
from django.utils import timezone

from core.uploads import avatar_path


class User(AbstractUser):
    class Role(models.TextChoices):
        CLIENT = "CLIENT", "Client"
        OWNER = "OWNER", "Owner"
        ADMIN = "ADMIN", "Admin"

    role = models.CharField(max_length=10, choices=Role.choices, default=Role.CLIENT)
    # Overridden from AbstractUser only to add the case-insensitive uniqueness
    # constraint below; the column itself is unchanged.
    email = models.EmailField(blank=True)
    phone = models.CharField(max_length=30, blank=True)
    avatar = models.ImageField(upload_to=avatar_path, blank=True, null=True)

    # ---- Account security ----
    email_verified = models.BooleanField(default=False)
    totp_secret = models.CharField(max_length=64, blank=True)
    totp_enabled = models.BooleanField(default=False)
    totp_confirmed_at = models.DateTimeField(null=True, blank=True)
    # Set when the account was anonymised, so support can recognise a tombstone
    # and so nobody can register or sign in with it again.
    deleted_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            # One account per address, ignoring case, but blank emails stay
            # allowed (admin-created accounts and anonymised tombstones).
            models.UniqueConstraint(
                Lower("email"),
                condition=~Q(email=""),
                name="uniq_user_email_ci",
            )
        ]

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


class PolicyConsent(models.Model):
    """A record of which policy text a user accepted, and when.

    Rows are never edited: a new policy version means a new row, which is what
    makes the acceptance history meaningful if the wording is ever disputed.
    """

    class Kind(models.TextChoices):
        TERMS = "terms", "Terms of Service"
        PRIVACY = "privacy", "Privacy Policy"

    user = models.ForeignKey("accounts.User", on_delete=models.CASCADE, related_name="consents")
    kind = models.CharField(max_length=20, choices=Kind.choices)
    version = models.CharField(max_length=20)
    accepted_at = models.DateTimeField(auto_now_add=True)
    ip_address = models.CharField(max_length=45, blank=True)

    class Meta:
        ordering = ("-accepted_at",)
        verbose_name = "policy acceptance"
        verbose_name_plural = "policy acceptances"
        constraints = [
            models.UniqueConstraint(fields=["user", "kind", "version"], name="uniq_consent_per_version")
        ]

    def __str__(self):
        return f"{self.user_id} accepted {self.kind} {self.version}"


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


class PasswordResetOTP(models.Model):
    """One-time password (OTP) for email-based password recovery."""

    user = models.ForeignKey("User", on_delete=models.CASCADE, related_name="password_reset_otps")
    email = models.EmailField()
    code_hash = models.CharField(max_length=128)
    expires_at = models.DateTimeField()
    attempts = models.PositiveIntegerField(default=0)
    used = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ("-created_at",)
        indexes = [models.Index(fields=["user", "used"], name="otp_user_used_idx")]

    MAX_ATTEMPTS = 5

    def is_expired(self):
        return timezone.now() >= self.expires_at