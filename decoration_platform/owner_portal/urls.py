"""URL routes for the owner portal (mounted under the owner's dashboard prefix)."""

from collections.abc import Callable
from typing import cast

from django.http import HttpRequest, HttpResponse
from django.urls import path  # pyright: ignore[reportMissingModuleSource]

from . import views

app_name = "owner_portal"

urlpatterns = [
    # Overview
    path(
        "",
        cast(Callable[[HttpRequest], HttpResponse], getattr(views, "dashboard")),
        name="dashboard",
    ),
    # Bookings
    path(
        "bookings/",
        cast(Callable[[HttpRequest], HttpResponse], getattr(views, "booking_list")),
        name="booking_list",
    ),
    path(
        "bookings/<int:pk>/",
        cast(Callable[[HttpRequest, int], HttpResponse], getattr(views, "booking_detail")),
        name="booking_detail",
    ),
    path(
        "bookings/<int:pk>/decide/",
        cast(Callable[[HttpRequest, int], HttpResponse], getattr(views, "booking_decide")),
        name="booking_decide",
    ),
    path(
        "bookings/<int:pk>/complete/",
        cast(Callable[[HttpRequest, int], HttpResponse], getattr(views, "booking_complete")),
        name="booking_complete",
    ),
    path(
        "bookings/<int:pk>/cancel/",
        cast(Callable[[HttpRequest, int], HttpResponse], getattr(views, "booking_cancel")),
        name="booking_cancel",
    ),
    path(
        "calendar/",
        cast(Callable[[HttpRequest], HttpResponse], getattr(views, "calendar_view")),
        name="calendar",
    ),
    # Services and categories
    path(
        "services/",
        cast(Callable[[HttpRequest], HttpResponse], getattr(views, "service_list")),
        name="service_list",
    ),
    path(
        "services/new/",
        cast(Callable[..., HttpResponse], views.service_form),
        name="service_create",
    ),
    path(
        "services/<int:pk>/edit/",
        cast(Callable[..., HttpResponse], views.service_form),
        name="service_edit",
    ),
    path(
        "services/<int:pk>/delete/",
        cast(Callable[[HttpRequest, int], HttpResponse], views.service_delete),
        name="service_delete",
    ),
    path(
        "categories/new/",
        cast(Callable[[HttpRequest], HttpResponse], getattr(views, "category_create")),
        name="category_create",
    ),
    # Portfolio (photos and videos)
    path(
        "portfolio/",
        cast(Callable[[HttpRequest], HttpResponse], views.portfolio_list),
        name="portfolio_list",
    ),
    path(
        "portfolio/<int:pk>/edit/",
        cast(Callable[[HttpRequest, int], HttpResponse], getattr(views, "portfolio_edit")),
        name="portfolio_edit",
    ),
    path(
        "portfolio/<int:pk>/toggle/",
        cast(Callable[[HttpRequest, int], HttpResponse], getattr(views, "portfolio_toggle")),
        name="portfolio_toggle",
    ),
    path(
        "portfolio/<int:pk>/delete/",
        cast(Callable[[HttpRequest, int], HttpResponse], getattr(views, "portfolio_delete")),
        name="portfolio_delete",
    ),
    # Reviews
    path(
        "reviews/",
        cast(Callable[[HttpRequest], HttpResponse], getattr(views, "reviews")),
        name="reviews",
    ),
    path(
        "reviews/<int:pk>/reply/",
        cast(Callable[[HttpRequest, int], HttpResponse], getattr(views, "review_reply")),
        name="review_reply",
    ),
    path(
        "reviews/<int:pk>/toggle/",
        cast(Callable[[HttpRequest, int], HttpResponse], getattr(views, "review_toggle")),
        name="review_toggle",
    ),
    # Website settings
    path(
        "website/",
        cast(Callable[[HttpRequest], HttpResponse], getattr(views, "branding")),
        name="branding",
    ),
]