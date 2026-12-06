import hashlib
import json

from django.conf import settings
from django.core.cache import cache
from django.db import models, transaction
from django.utils import timezone

from .color import best_text_color, contrast_ratio


class SiteSettings(models.Model):
    """Singleton: everything the owner can rebrand without touching code."""

    site_name = models.CharField(max_length=80, default="Elegance Decor")
    tagline = models.CharField(max_length=160, blank=True, default="Beautiful spaces for unforgettable moments")
    logo = models.ImageField(upload_to="branding/", blank=True, null=True)
    favicon = models.ImageField(upload_to="branding/", blank=True, null=True)
    hero_image = models.ImageField(upload_to="branding/", blank=True, null=True)
    brand_color = models.CharField(max_length=7, default="#b5835a", help_text="Main accent color, e.g. #b5835a")
    about_text = models.TextField(blank=True, default="We design and decorate all types of spaces — events, weddings, homes, offices, rentals, and seasonal displays.")
    contact_email = models.EmailField(blank=True)
    contact_phone = models.CharField(max_length=40, blank=True)
    whatsapp = models.CharField(max_length=40, blank=True, help_text="Number with country code, e.g. +1 555 123 4567")
    address = models.CharField(max_length=200, blank=True)
    facebook_url = models.URLField(blank=True)
    instagram_url = models.URLField(blank=True)
    tiktok_url = models.URLField(blank=True)
    chatbot_enabled = models.BooleanField(default=True)
    chatbot_welcome = models.CharField(
        max_length=240, default="Hello! I'm the virtual assistant. Ask me about our services, prices or how to book."
    )
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Site settings"
        verbose_name_plural = "Site settings"

    def __str__(self):
        return self.site_name

    # ---- accessibility helpers (WCAG 2.2) -------------------------------
    @property
    def brand_color_safe(self) -> str:
        """A valid #rrggbb brand color, falling back to the default."""
        color = (self.brand_color or "").strip()
        try:
            contrast_ratio(color, "#ffffff")
        except ValueError:
            return "#b5835a"
        return color.lower() if color.startswith("#") else "#" + color.lower()

    @property
    def brand_contrast(self) -> str:
        """Readable text color (#ffffff or #1e2a3a) for use on top of the brand color."""
        return best_text_color(self.brand_color_safe)

    @property
    def brand_meets_aa(self) -> bool:
        """Whether white text on the brand color reaches WCAG AA (4.5:1)."""
        return contrast_ratio(self.brand_color_safe, "#ffffff") >= 4.5

    CACHE_KEY = "core.sitesettings.v1"

    def save(self, *args, **kwargs):
        self.pk = 1  # enforce singleton
        super().save(*args, **kwargs)
        cache.delete(self.CACHE_KEY)

    def delete(self, *args, **kwargs):
        result = super().delete(*args, **kwargs)
        cache.delete(self.CACHE_KEY)
        return result

    @classmethod
    def load(cls):
        """Singleton, cached because every rendered page reads it.

        Writes clear the key in ``save``/``delete``, so branding changes appear
        immediately; the timeout is only a backstop after a direct SQL edit.
        """
        obj = cache.get(cls.CACHE_KEY)
        if obj is None:
            obj, _ = cls.objects.get_or_create(pk=1)
            cache.set(cls.CACHE_KEY, obj, settings.SITE_CACHE_SECONDS)
        return obj


class Notification(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="notifications", db_index=True)
    message = models.CharField(max_length=240)
    link = models.CharField(max_length=200, blank=True)
    is_read = models.BooleanField(default=False, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ("-created_at",)
        indexes = [models.Index(fields=["user", "is_read", "-created_at"], name="notif_user_read_idx")]

    def __str__(self):
        return f"{self.user} — {self.message[:40]}"


class AuditLogQuerySet(models.QuerySet):
    """Reject bulk edits; deletion stays available for the retention command."""

    def update(self, **kwargs):
        raise ValueError("Audit log entries are append-only and cannot be modified.")


class AuditLog(models.Model):
    """Append-only record of sensitive actions (WCAG-irrelevant, security/audit)."""

    objects = AuditLogQuerySet.as_manager()

    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="audit_entries", db_index=True)
    actor_label = models.CharField(max_length=150, blank=True)
    action = models.CharField(max_length=120, db_index=True)
    target_type = models.CharField(max_length=80, blank=True)
    target_id = models.CharField(max_length=80, blank=True)
    summary = models.CharField(max_length=255)
    ip_address = models.CharField(max_length=45, blank=True)
    metadata = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(default=timezone.now, db_index=True, editable=False)
    # Tamper evidence: each entry hashes its own fields plus the previous
    # entry's digest, so editing or removing a row breaks every later link.
    prev_hash = models.CharField(max_length=64, blank=True, editable=False)
    entry_hash = models.CharField(max_length=64, blank=True, editable=False)

    class Meta:
        ordering = ("-created_at", "-id")
        verbose_name = "audit log entry"
        verbose_name_plural = "audit log"
        indexes = [models.Index(fields=["action", "-created_at"], name="audit_action_idx")]

    def __str__(self):
        return f"{self.actor_label or self.actor} · {self.action} · {self.summary[:50]}"

    def payload(self) -> str:
        """Canonical bytes hashed for this entry (stable across processes)."""
        return json.dumps(
            {
                "actor": self.actor_id,
                "actor_label": self.actor_label,
                "action": self.action,
                "target_type": self.target_type,
                "target_id": self.target_id,
                "summary": self.summary,
                "ip_address": self.ip_address,
                "metadata": self.metadata or {},
                "created_at": self.created_at.isoformat(),
            },
            sort_keys=True,
            separators=(",", ":"),
            default=str,
        )

    def compute_hash(self, prev_hash: str) -> str:
        return hashlib.sha256(f"{prev_hash}{self.payload()}".encode("utf-8")).hexdigest()

    def save(self, *args, **kwargs):
        """Block in-place edits, and chain each new entry to the last one.

        The row lock serialises concurrent appends on PostgreSQL; on SQLite the
        whole database is locked per write, so the chain stays consistent there
        too. Retention deletes old rows only — see ``verify_audit_chain``.
        """
        if not self._state.adding and not kwargs.get("force_insert"):
            raise ValueError("Audit log entries are append-only and cannot be modified.")
        if self._state.adding and self.created_at is None:
            self.created_at = timezone.now()
        if self._state.adding and not self.entry_hash:
            with transaction.atomic():
                last = (
                    AuditLog.objects.select_for_update()
                    .order_by("-id")
                    .only("entry_hash")
                    .first()
                )
                self.prev_hash = last.entry_hash if last else ""
                self.entry_hash = self.compute_hash(self.prev_hash)
                super().save(*args, **kwargs)
            return
        super().save(*args, **kwargs)
