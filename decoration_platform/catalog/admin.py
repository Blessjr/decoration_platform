from django.contrib import admin

from .models import PortfolioItem, Service, ServiceCategory

admin.site.register(ServiceCategory)


@admin.register(Service)
class ServiceAdmin(admin.ModelAdmin):
    list_display = ("name", "category", "starting_price", "is_active", "is_featured")
    list_filter = ("is_active", "category")


@admin.register(PortfolioItem)
class PortfolioItemAdmin(admin.ModelAdmin):
    list_display = ("title", "media_type", "is_published", "created_at")
    list_filter = ("media_type", "is_published")
