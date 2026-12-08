from __future__ import annotations

"""Compatibility hooks for centralized kitchen + shared accounts."""

ROLE_CHOICES = {"CLIENT", "OWNER", "ADMIN"}


def _role(value: str) -> str:
    return value if value in ROLE_CHOICES else "CLIENT"


def sync_to_kitchen(account, *, source="decoration") -> bool:
    """Compatibility hook; kitchen uses centralized accounts.User already."""
    return account is not None


def sync_to_decoration(user, *, source="kitchen") -> bool:
    """Compatibility hook; shared profile + password fields are already saved."""
    return user is not None


def sync_bidirectional(user, *, source="decoration", other=None) -> bool:
    return user is not None
