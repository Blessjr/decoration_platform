"""Database-backed throttling shared across processes.

Counters live in the database (not LocMem) so a lockout applies to every worker.
Identifiers are hashed before storage: the table holds no usernames or IPs.
"""

from __future__ import annotations

from datetime import timedelta
from hashlib import sha256

from django.db import IntegrityError, transaction
from django.utils import timezone

from .models import ThrottleCounter


def _key(scope: str, value) -> str:
    digest = sha256(str(value).encode("utf-8")).hexdigest()[:40]
    return f"{scope}:{digest}"


def blocked_seconds(scope: str, value) -> int:
    """Seconds left on an active block for this scope/identifier (0 if none)."""
    if value in (None, ""):
        return 0
    now = timezone.now()
    row = ThrottleCounter.objects.filter(key=_key(scope, value)).first()
    if row and row.blocked_until and row.blocked_until > now:
        return max(1, int((row.blocked_until - now).total_seconds()))
    return 0


def record(scope: str, value, *, limit: int, window_seconds: int, block_seconds: int) -> int:
    """Count one event; return the block length once the limit is reached."""
    if value in (None, ""):
        return 0
    now = timezone.now()
    key = _key(scope, value)
    for _ in range(2):
        try:
            with transaction.atomic():
                row = ThrottleCounter.objects.select_for_update().filter(key=key).first()
                if row is None:
                    row = ThrottleCounter.objects.create(key=key, window_started=now)
                if row.blocked_until and row.blocked_until > now:
                    return max(1, int((row.blocked_until - now).total_seconds()))
                if row.blocked_until and row.blocked_until <= now:
                    row.blocked_until = None
                    row.count = 0
                    row.window_started = now
                elif now - row.window_started > timedelta(seconds=window_seconds):
                    row.count = 0
                    row.window_started = now
                row.count += 1
                blocked = 0
                if row.count >= limit:
                    row.blocked_until = now + timedelta(seconds=block_seconds)
                    blocked = block_seconds
                row.updated_at = now
                row.save(update_fields=["count", "window_started", "blocked_until", "updated_at"])
                return blocked
        except IntegrityError:  # concurrent first insert: retry against the existing row
            continue
    return 0


def reset(scope: str, value) -> None:
    """Clear the counter after a successful action (login, correct 2FA code)."""
    if value in (None, ""):
        return
    ThrottleCounter.objects.filter(key=_key(scope, value)).delete()


def humanize(seconds: int) -> str:
    """Short, non-technical wait description for form errors."""
    seconds = max(1, int(seconds))
    if seconds < 60:
        return f"{seconds} second{'s' if seconds != 1 else ''}"
    minutes = (seconds + 59) // 60
    if minutes < 60:
        return f"{minutes} minute{'s' if minutes != 1 else ''}"
    hours = (minutes + 59) // 60
    return f"{hours} hour{'s' if hours != 1 else ''}"
