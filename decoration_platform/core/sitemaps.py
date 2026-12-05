"""Public sitemaps for search engines."""
from django.contrib.sitemaps import Sitemap
from django.urls import reverse

from catalog.models import Service


class StaticViewSitemap(Sitemap):
    """Indexable public pages that need no database lookup."""

    changefreq = "weekly"
    priority = 0.7

    def items(self):
        return [
            "core:home",
            "core:about",
            "core:reviews",
            "catalog:services",
            "catalog:gallery",
            "core:contact",
            "core:terms",
            "core:privacy",
            "core:cookies",
            "core:retention",
        ]

    def location(self, item):
        return reverse(item)


class ServiceSitemap(Sitemap):
    """Active service detail pages."""

    changefreq = "weekly"
    priority = 0.8

    def items(self):
        return Service.objects.filter(is_active=True).order_by("pk")

    def location(self, obj):
        return reverse("catalog:detail", args=[obj.pk])
