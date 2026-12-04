"""Authentication audit trail (sign-in, sign-out, failed sign-in)."""

from __future__ import annotations

from django.contrib.auth.signals import user_logged_in, user_logged_out, user_login_failed
from django.dispatch import receiver

from .utils import audit


@receiver(user_logged_in)
def _audit_login(sender, request, user, **kwargs):
    audit(
        user,
        "auth.login",
        f"Signed in as {user.username}",
        target=user,
        request=request,
    )


@receiver(user_logged_out)
def _audit_logout(sender, request, user, **kwargs):
    if user is not None:
        audit(
            user,
            "auth.logout",
            f"Signed out: {user.username}",
            target=user,
            request=request,
        )


@receiver(user_login_failed)
def _audit_login_failed(sender, credentials, request=None, **kwargs):
    username = ""
    if isinstance(credentials, dict):
        username = str(credentials.get("username") or "")[:150]
    audit(
        None,
        "auth.login_failed",
        f"Failed sign-in for {username or 'unknown user'}",
        target_type="User",
        target_id=username,
        request=request,
        metadata={"username": username},
    )
