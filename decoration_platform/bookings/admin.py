from django.contrib import admin

from .models import Booking, Review


@admin.register(Booking)
class BookingAdmin(admin.ModelAdmin):
    list_display = ("id", "client", "service", "event_date", "status", "created_at")
    list_filter = ("status", "event_date")
    search_fields = ("client__username", "service__name", "event_location")


@admin.register(Review)
class ReviewAdmin(admin.ModelAdmin):
    list_display = ("service", "client", "rating", "is_verified", "is_visible", "created_at")
    list_filter = ("rating", "is_visible", "is_verified")
