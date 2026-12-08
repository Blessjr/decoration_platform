"""Authentication audit trail (sign-in, sign-out, failed sign-in)."""

from __future__ import annotations

from django.conf import settings
from django.contrib.auth.signals import user_logged_in, user_logged_out, user_login_failed
from django.dispatch import receiver

from .utils import audit, client_ip


def _login_throttle_config(limit):
    return {
        "limit": limit,
        "window_seconds": settings.LOGIN_ATTEMPT_WINDOW_SECONDS,
        "block_seconds": settings.LOGIN_LOCKOUT_SECONDS,
    }


@receiver(user_logged_in)
def _audit_login(sender, request, user, **kwargs):
    audit(
        user,
        "auth.login",
        f"Signed in as {user.username}",
        target=user,
        request=request,
    )
    # A successful sign-in clears both counters for this client.
    from accounts import throttle

    throttle.reset("login-user", user.username.lower())
    throttle.reset("login-ip", client_ip(request))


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
    from accounts import throttle

    blocked = 0
    if username:
        blocked = max(
            blocked,
            throttle.record(
                "login-user", username.lower(), **_login_throttle_config(settings.LOGIN_MAX_ATTEMPTS)
            ),
        )
    ip = client_ip(request)
    if ip:
        blocked = max(
            blocked,
            throttle.record("login-ip", ip, **_login_throttle_config(settings.LOGIN_IP_MAX_ATTEMPTS)),
        )
    if blocked:
        audit(
            None,
            "auth.login_locked",
            f"Sign-in locked for {username or 'unknown user'} after repeated failures",
            target_type="User",
            target_id=username,
            request=request,
            metadata={"username": username, "blocked_seconds": blocked},
        )
    audit(
        None,
        "auth.login_failed",
        f"Failed sign-in for {username or 'unknown user'}",
        target_type="User",
        target_id=username,
        request=request,
        metadata={"username": username},
    )
