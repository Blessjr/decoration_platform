"""Access gates for privileged accounts and unverified email addresses."""

from __future__ import annotations

from django.conf import settings
from django.contrib import messages
from django.shortcuts import redirect

# Paths an account must still reach before it is fully enrolled.
ACCOUNT_PATHS = ("/accounts/", "/static/", "/media/", "/favicon")


def _is_account_path(path: str) -> bool:
    return path.startswith(ACCOUNT_PATHS)


class StaffTwoFactorMiddleware:
    """When REQUIRE_STAFF_2FA is on, privileged users must enrol before dashboards.

    Account pages stay reachable so the user can set up (or recover) their
    authenticator; the public site stays reachable as well.
    """

    protected_prefixes = ("/client/", "/owner/", "/admin-panel/", "/django-admin/", "/messages/")

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        user = getattr(request, "user", None)
        if (
            getattr(settings, "REQUIRE_STAFF_2FA", False)
            and user is not None
            and user.is_authenticated
            and getattr(user, "is_privileged", False)
            and not user.totp_enabled
            and request.path.startswith(self.protected_prefixes)
        ):
            messages.warning(
                request,
                "Two-factor authentication is required for staff accounts. "
                "Set it up to continue.",
            )
            return redirect("accounts:totp_setup")
        return self.get_response(request)


class EmailVerificationMiddleware:
    """Optional gate: block the site until the account confirms its email."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        user = getattr(request, "user", None)
        if (
            getattr(settings, "REQUIRE_EMAIL_VERIFICATION", False)
            and user is not None
            and user.is_authenticated
            and not user.email_verified
            and not _is_account_path(request.path)
        ):
            return redirect("accounts:email_verification_notice")
        return self.get_response(request)
