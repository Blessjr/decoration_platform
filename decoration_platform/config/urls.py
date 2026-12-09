import re
from pathlib import Path

from django.conf import settings
from django.contrib import admin
from django.contrib.sitemaps.views import sitemap
from django.core.exceptions import SuspiciousFileOperation
from django.http import Http404
from django.urls import include, path, re_path
from django.utils._os import safe_join
from django.views.static import serve

from core import views
from core.sitemaps import ServiceSitemap, StaticViewSitemap

sitemaps = {
    "static": StaticViewSitemap,
    "services": ServiceSitemap,
}


def serve_media(request, path):
    roots = [
        settings.MEDIA_ROOT,
        Path(settings.BASE_DIR) / "media",
        settings.SEED_MEDIA_ROOT,
    ]
    for configured_root in roots:
        if not configured_root:
            continue
        root = Path(configured_root)
        try:
            candidate = safe_join(str(root), path)
        except SuspiciousFileOperation as exc:
            raise Http404 from exc
        if Path(candidate).is_file():
            return serve(request, path, document_root=root)
    raise Http404


urlpatterns = [
    path("healthz/", views.healthz, name="healthz"),
    path("csp-report/", views.csp_report, name="csp_report"),
    path("sitemap.xml", sitemap, {"sitemaps": sitemaps}, name="sitemap"),
    path("django-admin/", admin.site.urls),          # raw Django database admin (superusers only)
    path("accounts/", include("accounts.urls")),
    path("client/", include("client_portal.urls")),   # CLIENT dashboard
    path("owner/", include("owner_portal.urls")),     # OWNER dashboard
    path("admin-panel/", include("admin_portal.urls")),  # ADMIN dashboard
    path("chatbot/", include("chatbot.urls")),
    path("messages/", include("messaging.urls")),
    path("imma-exotic-kitchen/", include("kitchen.urls")),        # CHATBOT api + management
    path("services/", include("catalog.urls")),       # public services & gallery
    path("", include("core.urls")),                   # public home, about, contact, reviews
]

if settings.DEBUG:
    media_url = settings.MEDIA_URL
    if media_url.startswith("/"):
        prefix = media_url.lstrip("/").rstrip("/") + "/"
        urlpatterns.append(re_path(r"^" + re.escape(prefix) + r"(?P<path>.*)$", serve_media))
