"""Application configuration for the owner portal."""

from django.apps import AppConfig


class OwnerPortalConfig(AppConfig):
    """Owner-facing dashboard: bookings, services, portfolio, reviews and branding."""

    default_auto_field = "django.db.models.BigAutoField"
    name = "owner_portal"
    verbose_name = "Owner portal"