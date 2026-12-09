"""Signed, expiring email-verification links."""

from __future__ import annotations

import logging

from django.conf import settings
from django.core import signing
from django.core.mail import send_mail
from django.urls import reverse

from core.models import SiteSettings

logger = logging.getLogger(__name__)

SALT = "accounts.email-verification"
DELETION_SALT = "accounts.account-deletion"
DELETION_MAX_AGE = 86400  # one day to confirm


def make_token(user) -> str:
    return signing.dumps({"uid": user.pk, "email": user.email}, salt=SALT)


def read_token(token: str, max_age: int | None = None) -> dict | None:
    """Return the signed payload, or None when tampered with or expired."""
    max_age = settings.EMAIL_VERIFICATION_MAX_AGE if max_age is None else max_age
    try:
        payload = signing.loads(token, salt=SALT, max_age=max_age)
    except (signing.BadSignature, signing.SignatureExpired, TypeError, ValueError):
        return None
    if not isinstance(payload, dict) or "uid" not in payload or "email" not in payload:
        return None
    return payload


def send_verification_email(request, user) -> bool:
    """Email a verification link. Best effort: registration must not fail on SMTP."""
    if not user.email or user.email_verified:
        return False
    token = make_token(user)
    path = reverse("accounts:verify_email", args=[token])
    url = request.build_absolute_uri(path) if request is not None else path
    site_name = SiteSettings.load().site_name
    body = (
        f"Hello {user.display_name},\n\n"
        f"Confirm your email address for {site_name} by opening this link:\n\n"
        f"{url}\n\n"
        f"The link expires in {settings.EMAIL_VERIFICATION_MAX_AGE // 86400} days. "
        "If you did not create this account, you can ignore this message.\n"
    )
    try:
        # fail_silently=False so a rejected message is reported to the caller
        # ("resend" shows an error) instead of pretending it was sent; the
        # exception is still contained here so signup can never fail on SMTP.
        sent = send_mail(
            subject=f"Verify your email for {site_name}",
            message=body,
            from_email=None,
            recipient_list=[user.email],
            fail_silently=False,
        )
    except Exception:
        logger.exception("Could not send verification email to user %s", user.pk)
        return False
    return sent == 1


def make_deletion_token(user) -> str:
    """Sign a deletion request, binding it to the current password.

    Including a fragment of the password hash means a link emailed before a
    password change stops working, so an old mailbox cannot delete the account.
    """
    return signing.dumps(
        {"uid": user.pk, "pw": user.password[-12:] if user.password else ""},
        salt=DELETION_SALT,
    )


def read_deletion_token(token: str, user) -> bool:
    try:
        payload = signing.loads(token, salt=DELETION_SALT, max_age=DELETION_MAX_AGE)
    except (signing.BadSignature, signing.SignatureExpired, TypeError, ValueError):
        return False
    return (
        isinstance(payload, dict)
        and payload.get("uid") == user.pk
        and payload.get("pw") == (user.password[-12:] if user.password else "")
    )


def send_deletion_email(request, user, url) -> bool:
    """Mail the final confirmation link; the caller reports failure honestly."""
    site_name = SiteSettings.load().site_name
    body = (
        f"Hello {user.display_name},\n\n"
        f"We received a request to delete your {site_name} account.\n"
        "If this was you, open this link to confirm:\n\n"
        f"{url}\n\n"
        "The link expires in 24 hours. If you did not ask for this, ignore this message; "
        "your account stays as it is.\n"
    )
    try:
        sent = send_mail(
            subject=f"Confirm account deletion for {site_name}",
            message=body,
            from_email=None,
            recipient_list=[user.email],
            fail_silently=False,
        )
    except Exception:
        logger.exception("Could not send deletion email to user %s", user.pk)
        return False
    return sent == 1
