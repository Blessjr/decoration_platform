from django.contrib.auth.models import AbstractUser
from django.db import models

from core.uploads import avatar_path


class User(AbstractUser):
    class Role(models.TextChoices):
        CLIENT = "CLIENT", "Client"
        OWNER = "OWNER", "Owner"
        ADMIN = "ADMIN", "Admin"

    role = models.CharField(max_length=10, choices=Role.choices, default=Role.CLIENT)
    phone = models.CharField(max_length=30, blank=True)
    avatar = models.ImageField(upload_to=avatar_path, blank=True, null=True)

    def save(self, *args, **kwargs):
        if self.is_superuser:
            self.role = self.Role.ADMIN
        super().save(*args, **kwargs)

    @property
    def effective_role(self):
        return self.Role.ADMIN if self.is_superuser else self.role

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
        from django.utils import timezone
        return timezone.now() >= self.expires_at
