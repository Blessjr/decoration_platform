from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.contrib.sitemaps.views import sitemap
from django.urls import include, path

from core import views
from core.sitemaps import ServiceSitemap, StaticViewSitemap

sitemaps = {
    "static": StaticViewSitemap,
    "services": ServiceSitemap,
}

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
    path("imma-exortic-kitchen/", include("kitchen.urls")),        # CHATBOT api + management
    path("services/", include("catalog.urls")),       # public services & gallery
    path("", include("core.urls")),                   # public home, about, contact, reviews
]

if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
