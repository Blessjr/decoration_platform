"""One-time recovery codes for TOTP two-factor authentication.

A user who loses their authenticator app would otherwise be locked out of an
account protected by ``REQUIRE_STAFF_2FA``. Enrolling (or regenerating) issues a
set of single-use codes; each is stored only as a SHA-256 digest, and a code can
sign in once, after which it is marked used.

The alphabet omits 0/O/1/I/L so a printed code can be retyped without guessing.
"""
from __future__ import annotations

import hashlib
import secrets

from django.db import transaction
from django.utils import timezone

from .models import RecoveryCode

ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"
CODE_LENGTH = 10
GROUP_SIZE = 5
CODE_COUNT = 8


def normalize(raw: str) -> str:
    """Upper-case a typed code and drop spaces, dashes and stray punctuation."""
    return "".join(ch for ch in (raw or "").upper() if ch.isalnum())


def hash_code(raw: str) -> str:
    return hashlib.sha256(normalize(raw).encode("utf-8")).hexdigest()


def _new_code() -> str:
    chars = "".join(secrets.choice(ALPHABET) for _ in range(CODE_LENGTH))
    return f"{chars[:GROUP_SIZE]}-{chars[GROUP_SIZE:]}"


def generate(count: int = CODE_COUNT) -> list[str]:
    """Return ``count`` fresh plaintext codes (never stored in this form)."""
    return [_new_code() for _ in range(count)]


def store(user, codes: list[str]) -> None:
    """Replace any existing codes for ``user`` with hashes of ``codes``."""
    with transaction.atomic():
        RecoveryCode.objects.filter(user=user).delete()
        RecoveryCode.objects.bulk_create(
            [RecoveryCode(user=user, code_hash=hash_code(code)) for code in codes]
        )


def regenerate(user) -> list[str]:
    """Issue a new set of codes, invalidating every previous one."""
    codes = generate()
    store(user, codes)
    return codes


def remaining(user) -> int:
    return RecoveryCode.objects.filter(user=user, used_at__isnull=True).count()


def clear(user) -> None:
    """Delete every code, e.g. when two-factor authentication is turned off."""
    RecoveryCode.objects.filter(user=user).delete()


def consume(user, raw: str) -> bool:
    """Mark one unused code as used. False when it is unknown or already used."""
    digest = hash_code(raw)
    with transaction.atomic():
        row = (
            RecoveryCode.objects.select_for_update()
            .filter(user=user, code_hash=digest, used_at__isnull=True)
            .first()
        )
        if row is None:
            return False
        row.used_at = timezone.now()
        row.save(update_fields=["used_at"])
    return True
