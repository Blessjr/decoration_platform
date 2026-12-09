from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.core.cache import cache
from django.db.models import Avg, Count
from django.http import HttpResponse, JsonResponse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_GET
from django.shortcuts import redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST

import json
import logging

from bookings.models import Review
from catalog.models import PortfolioItem, Service

from . import health
from .models import Notification

logger = logging.getLogger("csp")

CSP_REPORT_MAX_BYTES = 32 * 1024
CSP_REPORT_MAX_PER_MINUTE = 30


def home(request):
    stats = Review.objects.filter(is_visible=True).aggregate(avg=Avg("rating"), n=Count("id"))
    hero_images = PortfolioItem.objects.filter(
        is_published=True,
        media_type__in=(PortfolioItem.MediaType.IMAGE, PortfolioItem.MediaType.SNAPSHOT),
    ).exclude(media_file="")
    # Featured work leads the hero; fall back to the newest image so a new
    # site never shows an empty hero panel.
    hero_portfolio = (
        hero_images.filter(is_featured=True).order_by("-created_at").first()
        or hero_images.order_by("-created_at").first()
    )
    return render(request, "core/home.html", {
        "services": Service.objects.filter(is_active=True).select_related("category")[:6],
        "portfolio": PortfolioItem.objects.filter(is_published=True)[:8],
        "hero_portfolio": hero_portfolio,
        "reviews": Review.objects.filter(is_visible=True).select_related("client", "service")[:3],
        "review_stats": stats,
    })


def about(request):
    return render(request, "core/about.html")


@require_GET
def healthz(request):
    """Readiness probe: 200 when the database and cache answer, 503 otherwise."""
    ok, checks = health.run_checks()
    response = JsonResponse(
        {"status": "ok" if ok else "unavailable", "checks": checks},
        status=200 if ok else 503,
    )
    response["Cache-Control"] = "no-store"
    return response


@csrf_exempt
@require_POST
def csp_report(request):
    """Record browser CSP violations in the log (see CSP_REPORT_URI).

    Browsers post these without a CSRF token, hence csrf_exempt. The body is
    size-capped, per-IP throttled and truncated before logging so a hostile
    client cannot turn the endpoint into a log-filling or memory abuse vector.
    """
    if _csp_report_throttled(request):
        return HttpResponse(status=429)
    if len(request.body) > CSP_REPORT_MAX_BYTES:
        return HttpResponse(status=413)
    try:
        payload = json.loads(request.body or b"{}")
    except ValueError:
        return HttpResponse(status=400)
    if not isinstance(payload, dict):
        return HttpResponse(status=400)
    report = payload.get("csp-report") or payload.get("csp-violation") or payload
    logger.warning("CSP violation: %s", json.dumps(report)[:2000])
    return HttpResponse(status=204)


def _csp_report_throttled(request):
    """Fixed one-minute window per client IP; fails open on cache errors."""
    key = f"csp-report:{request.META.get('REMOTE_ADDR', '-')}"
    try:
        if cache.add(key, 1, timeout=60):
            return False
        return cache.incr(key) > CSP_REPORT_MAX_PER_MINUTE
    except Exception:  # cache down must not swallow browser reports
        return False


def terms(request):
    return render(request, "core/terms.html", {"policy_version": settings.POLICY_VERSION})


def privacy(request):
    return render(request, "core/privacy.html", {"policy_version": settings.POLICY_VERSION})


def cookies(request):
    return render(request, "core/cookies.html", {"policy_version": settings.POLICY_VERSION})


def retention(request):
    return render(
        request,
        "core/retention.html",
        {
            "policy_version": settings.POLICY_VERSION,
            "chat_retention_days": settings.CHAT_RETENTION_DAYS,
            "audit_retention_days": settings.AUDIT_LOG_RETENTION_DAYS,
            "throttle_retention_days": settings.THROTTLE_RETENTION_DAYS,
        },
    )


def contact(request):
    return render(request, "core/contact.html")


def robots(request):
    """Crawl rules for public pages; private dashboards stay out of search."""
    sitemap_url = request.build_absolute_uri(reverse("sitemap"))
    rules = [
        "User-agent: *",
        "Allow: /",
        "Disallow: /django-admin/",
        "Disallow: /admin-panel/",
        "Disallow: /owner/",
        "Disallow: /client/",
        "Disallow: /accounts/",
        "Disallow: /messages/",
        "Disallow: /chatbot/",
        "Disallow: /notifications/",
        "",
        f"Sitemap: {sitemap_url}",
        "",
    ]
    return HttpResponse("\n".join(rules), content_type="text/plain")


def reviews(request):
    qs = Review.objects.filter(is_visible=True).select_related("client", "service")
    stats = qs.aggregate(avg=Avg("rating"), n=Count("id"))
    from core.pagination import paginate
    page, querystring_prefix = paginate(request, qs, per_page=24)
    return render(request, "core/reviews.html", {"reviews": page, "stats": stats, "querystring_prefix": querystring_prefix})


def _base_for(user):
    return {"CLIENT": "client_portal/base.html", "OWNER": "owner_portal/base.html",
            "ADMIN": "admin_portal/base.html"}[user.effective_role]


@login_required
def notifications(request):
    from core.pagination import paginate
    qs = Notification.objects.filter(user=request.user)
    page, querystring_prefix = paginate(request, qs, per_page=30)
    items = list(page.object_list)
    unread_ids = [n.pk for n in items if not n.is_read]
    response = render(request, "core/notifications.html", {
        "items": page, "base_template": _base_for(request.user), "active": "notifications",
        "querystring_prefix": querystring_prefix})
    if unread_ids:  # mark as read after rendering so the page still shows what was new
        Notification.objects.filter(pk__in=unread_ids).update(is_read=True)
    return response


@login_required
@require_POST
def notifications_clear(request):
    Notification.objects.filter(user=request.user).delete()
    return redirect("core:notifications")
