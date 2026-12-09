"""Time-based one-time passwords (RFC 6238) for staff and owner accounts."""

from __future__ import annotations

import pyotp
from django.conf import settings


def new_secret() -> str:
    return pyotp.random_base32()


def provisioning_uri(secret: str, username: str, issuer: str = "") -> str:
    issuer = (issuer or getattr(settings, "SITE_NAME", "") or "Decoration Platform")[:60]
    return pyotp.TOTP(secret).provisioning_uri(name=username, issuer_name=issuer)


def verify(secret: str, code: str) -> bool:
    """Accept the current 30-second code plus one step of clock drift."""
    if not secret or not code:
        return False
    candidate = str(code).strip().replace(" ", "").replace("-", "")
    if not candidate.isdigit() or len(candidate) != 6:
        return False
    return bool(pyotp.TOTP(secret).verify(candidate, valid_window=1))
