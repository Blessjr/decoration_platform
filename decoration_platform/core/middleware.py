"""Cross-cutting request/response policies (security headers, staff sessions)."""

from __future__ import annotations

import json

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import logout
from django.contrib.auth.views import redirect_to_login
from django.http import HttpRequest, HttpResponse
from django.urls import reverse
from django.utils import timezone


class StaffSessionTimeoutMiddleware:
    """Expire staff/superuser sessions after a period of inactivity.

    Client sessions keep the normal ``SESSION_COOKIE_AGE``; privileged sessions
    are additionally bounded by ``STAFF_SESSION_IDLE_SECONDS`` so a forgotten
    admin browser cannot stay authenticated indefinitely.
    """

    SESSION_KEY = "_staff_last_seen"

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request: HttpRequest) -> HttpResponse:
        user = getattr(request, "user", None)
        if user is not None and user.is_authenticated and (user.is_staff or user.is_superuser):
            now = timezone.now().timestamp()
            last_seen = request.session.get(self.SESSION_KEY)
            idle_limit = settings.STAFF_SESSION_IDLE_SECONDS
            if last_seen is not None and idle_limit > 0 and now - float(last_seen) > idle_limit:
                logout(request)
                messages.info(request, "Your admin session expired. Please sign in again.")
                return redirect_to_login(
                    request.get_full_path(), reverse(settings.LOGIN_URL)
                )
            request.session[self.SESSION_KEY] = now
        return self.get_response(request)


class SecurityHeadersMiddleware:
    """Send a strict Content-Security-Policy plus companion headers.

    The public site ships no inline scripts and loads no third-party scripts, so
    ``script-src 'self'`` is enforced. Inline styles remain allowed because the
    templates use ``style`` attributes for layout. Django's own admin uses
    inline scripts, so that one path gets a relaxed ``script-src``.
    """

    def __init__(self, get_response):
        self.get_response = get_response
        try:
            self.admin_prefix = reverse("admin:index")
        except Exception:  # pragma: no cover - admin is always installed here
            self.admin_prefix = "/django-admin/"

    def _content_security_policy(self, request: HttpRequest) -> str:
        directives = [
            "default-src 'self'",
            "base-uri 'self'",
            "object-src 'none'",
            "frame-ancestors 'none'",
            "img-src 'self' data: blob:",
            "media-src 'self' blob:",
            "font-src 'self'",
            "style-src 'self' 'unsafe-inline'",
            "connect-src 'self'",
            "form-action 'self'",
            "frame-src https://www.youtube.com https://www.youtube-nocookie.com https://player.vimeo.com",
        ]
        if request.path.startswith(self.admin_prefix):
            directives.append("script-src 'self' 'unsafe-inline'")
        else:
            directives.append("script-src 'self'")
        report_uri = getattr(settings, "CSP_REPORT_URI", "")
        if report_uri:
            directives.append(f"report-uri {report_uri}")
            directives.append("report-to csp-endpoint")
        if not settings.DEBUG:
            directives.append("upgrade-insecure-requests")
        return "; ".join(directives)

    def __call__(self, request: HttpRequest) -> HttpResponse:
        response = self.get_response(request)
        if getattr(settings, "CSP_ENABLED", True):
            response.headers.setdefault(
                "Content-Security-Policy", self._content_security_policy(request)
            )
            report_uri = getattr(settings, "CSP_REPORT_URI", "")
            if report_uri:
                # Reporting-Endpoints/report-to for modern browsers, Report-To
                # as the legacy fallback for report-uri alone.
                response.headers.setdefault(
                    "Reporting-Endpoints", f'csp-endpoint="{report_uri}"'
                )
                response.headers.setdefault(
                    "Report-To",
                    json.dumps(
                        {
                            "group": "csp-endpoint",
                            "max_age": 2592000,
                            "endpoints": [{"url": report_uri}],
                        }
                    ),
                )
        response.headers.setdefault(
            "Permissions-Policy",
            "camera=(), microphone=(), geolocation=(), payment=(), usb=()",
        )
        response.headers.setdefault("Cross-Origin-Resource-Policy", "same-origin")
        return response
