"""Recording and checking acceptance of the Terms and Privacy Policy.

The accepted version comes from ``POLICY_VERSION`` in settings, a date string
bumped whenever the legal text changes. Registration stores both consents; the
profile page shows the full history and asks again when the version moves on.
"""
from __future__ import annotations

from django.conf import settings

from core.utils import client_ip

from .models import PolicyConsent

CURRENT_KINDS = (PolicyConsent.Kind.TERMS, PolicyConsent.Kind.PRIVACY)


def current_version() -> str:
    return getattr(settings, "POLICY_VERSION", "2026-12-05")


def record(user, request=None, kinds=CURRENT_KINDS, version: str | None = None) -> None:
    """Store one row per policy kind, idempotent for a given version."""
    version = version or current_version()
    ip = client_ip(request) if request is not None else ""
    for kind in kinds:
        PolicyConsent.objects.get_or_create(
            user=user, kind=kind, version=version, defaults={"ip_address": ip}
        )


def outstanding(user) -> list[str]:
    """Kinds not yet accepted at the current version (empty when up to date)."""
    accepted = set(
        PolicyConsent.objects.filter(user=user, version=current_version()).values_list(
            "kind", flat=True
        )
    )
    return [kind for kind in CURRENT_KINDS if kind not in accepted]


def history(user):
    return PolicyConsent.objects.filter(user=user)
