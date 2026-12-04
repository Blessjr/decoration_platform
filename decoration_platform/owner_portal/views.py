"""Owner portal views (single-business dashboard for the OWNER role)."""

from __future__ import annotations

import calendar
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Callable, cast

from django.contrib import messages
from django.core.exceptions import ValidationError
from django.db.models import Avg, Count, Q, Sum
from django.db.models.functions import TruncMonth
from django.http import HttpRequest, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone  # type: ignore[reportMissingModuleSource]
from django.views.decorators.http import require_POST  # type: ignore[reportMissingModuleSource]

from bookings import services as booking_services
from bookings.models import Booking, Review
from catalog.models import PortfolioItem, Service
from core.decorators import role_required  # type: ignore[reportUnknownVariableType]
from core.models import SiteSettings
from core.utils import audit

from .forms import (
    BrandingForm,
    CategoryForm,
    DecisionForm,
    PortfolioForm,
    ReplyForm,
    ServiceForm,
)

owner_only = cast(Callable[..., Callable[..., Any]], role_required)("OWNER")

CHART_MONTHS = 6  # months shown in the dashboard bar chart
DASHBOARD_LIST_SIZE = 6  # rows in the "to answer" and "upcoming" lists
DASHBOARD_REVIEW_COUNT = 4  # reviews shown on the dashboard


# ------------------------------------------------------------------ helpers
def _month_shift(d: date, delta: int) -> date:
    """Return the first day of the month ``delta`` months away from ``d``'s month."""
    m = d.month - 1 + delta
    return date(d.year + m // 12, m % 12 + 1, 1)


def _to_date(value: date | datetime) -> date:
    """Convert the result of ``TruncMonth`` (datetime or date) to a plain date."""
    return value.date() if isinstance(value, datetime) else value


def _bookings():
    """Bookings with client and service preloaded (avoids one query per row)."""
    return Booking.objects.select_related("client", "service")


def _status_counts() -> dict[str, int]:
    """Return ``{status: number of bookings}`` in one query, 0 for unused statuses."""
    # order_by() clears any default Meta ordering, which would otherwise be added
    # to GROUP BY and split the groups.
    rows = Booking.objects.values_list("status").annotate(n=Count("id")).order_by()
    found = dict(rows)
    return {status: found.get(status, 0) for status in Booking.Status.values}


def _monthly_request_counts(today: date, months: int = CHART_MONTHS) -> list[dict[str, str | int]]:
    """Bookings received per month over the last ``months`` months (bar chart)."""
    first = _month_shift(today.replace(day=1), -(months - 1))
    rows = (
        Booking.objects.filter(
            created_at__date__gte=first,
            created_at__date__lt=_month_shift(first, months),
        )
        .annotate(month=TruncMonth("created_at"))
        .values("month")
        .annotate(n=Count("id"))
        .order_by()
    )
    per_month = {_to_date(row["month"]): row["n"] for row in rows}

    chart: list[dict[str, str | int]] = []
    for i in range(months):
        month_start = _month_shift(first, i)
        chart.append(
            {"label": month_start.strftime("%b"), "n": per_month.get(month_start, 0)}
        )
    peak = max([item["n"] for item in chart] + [1])
    for item in chart:
        item["pct"] = round(int(item["n"]) / int(peak) * 100)
    return chart


def _requested_month(request: HttpRequest, today: date) -> date:
    """First day of the month in ``?y=&m=``; the current month if missing or invalid."""
    try:
        first = date(
            int(request.GET.get("y", today.year)),
            int(request.GET.get("m", today.month)),
            1,
        )
    except (ValueError, OverflowError):
        return today.replace(day=1)
    # Keep the previous/next month links inside the range ``date`` can represent.
    if not date.min.year < first.year < date.max.year:
        return today.replace(day=1)
    return first


# ------------------------------------------------------------------ dashboard
@owner_only
def dashboard(request: HttpRequest) -> HttpResponse:
    """Overview: key figures, requests to answer, upcoming events and charts."""
    today = timezone.localdate()
    counts = _status_counts()
    total = sum(counts.values())

    completed_total = cast(
        Decimal | None,
        Booking.objects.filter(status=Booking.Status.COMPLETED)
        .aggregate(total=Sum("quoted_price"))["total"],
    )
    stats: dict[str, int | Decimal] = {
        "pending": counts[Booking.Status.PENDING],
        "accepted": counts[Booking.Status.ACCEPTED],
        "completed": counts[Booking.Status.COMPLETED],
        "total": total,
        "revenue": completed_total or 0,
    }
    rev = Review.objects.filter(is_visible=True).aggregate(
        avg=Avg("rating"), n=Count("id")
    )

    denominator = max(total, 1)
    status_rows: list[dict[str, int | str]] = [
        {
            "value": cast(str, value),
            "label": cast(str, label),
            "n": counts[value],
            "pct": round(counts[value] / denominator * 100),
        }
        for value, label in Booking.Status.choices
    ]

    context: dict[str, Any] = {
        "stats": stats,
        "rev": rev,
        "months": _monthly_request_counts(today),
        "status_rows": status_rows,
        "pending_list": _bookings()
        .filter(status=Booking.Status.PENDING)
        .order_by("event_date")[:DASHBOARD_LIST_SIZE],
        "upcoming": _bookings()
        .filter(status=Booking.Status.ACCEPTED, event_date__gte=today)
        .order_by("event_date")[:DASHBOARD_LIST_SIZE],
        "latest_reviews": Review.objects.select_related("client", "service").order_by(
            "-created_at"
        )[:DASHBOARD_REVIEW_COUNT],
        "portfolio_count": PortfolioItem.objects.count(),
        "service_count": Service.objects.filter(is_active=True).count(),
        "active": "dashboard",
    }
    return render(request, "owner_portal/dashboard.html", context)


# ------------------------------------------------------------------ bookings
@owner_only
def booking_list(request: HttpRequest) -> HttpResponse:
    """All bookings, filterable by status and searchable by client, service or place."""
    bookings = _bookings()
    status = request.GET.get("status", "")
    q = request.GET.get("q", "").strip()
    if status in Booking.Status.values:
        bookings = bookings.filter(status=status)
    if q:
        bookings = bookings.filter(
            Q(client__username__icontains=q)
            | Q(client__first_name__icontains=q)
            | Q(client__last_name__icontains=q)
            | Q(service__name__icontains=q)
            | Q(event_location__icontains=q)
        )
    counts = _status_counts()
    from core.pagination import paginate
    page, querystring_prefix = paginate(request, bookings, per_page=24)
    context: dict[str, Any] = {
        "bookings": page,
        "status": status,
        "q": q,
        "statuses": Booking.Status.choices,
        "counts": counts,
        "total": sum(counts.values()),
        "querystring_prefix": querystring_prefix,
        "active": "bookings",
    }
    return render(request, "owner_portal/booking_list.html", context)


@owner_only
def booking_detail(request: HttpRequest, pk: int) -> HttpResponse:
    """One booking, with the accept/decline form and same-day conflicts."""
    booking = get_object_or_404(_bookings(), pk=pk)
    form = DecisionForm(
        initial={"quoted_price": booking.quoted_price or booking.service.starting_price}
    )
    context: dict[str, Any] = {
        "booking": booking,
        "form": form,
        "conflicts": cast(
            Callable[[Booking], Any], getattr(booking_services, "same_day_conflicts")
        )(booking),
        "active": "bookings",
    }
    return render(request, "owner_portal/booking_detail.html", context)


@owner_only
@require_POST
def booking_decide(request: HttpRequest, pk: int) -> HttpResponse:
    """Accept or decline a pending booking."""
    booking = get_object_or_404(Booking, pk=pk)
    action = request.POST.get("action")
    form = DecisionForm(request.POST)
    if action not in ("accept", "decline") or not form.is_valid():
        messages.error(request, "Invalid request.")
        return redirect("owner_portal:booking_detail", pk=pk)
    try:
        cast(
            Callable[[Booking, bool, str, Decimal | None], Booking],
            getattr(booking_services, "decide"),
        )(
            booking,
            action == "accept",
            form.cleaned_data["message"],
            form.cleaned_data["quoted_price"],
        )
        audit(
            request.user,
            "booking.accept" if action == "accept" else "booking.decline",
            f"{booking.reference}: {action}ed booking for {booking.client.display_name}",
            target=booking,
            request=request,
        )
        messages.success(
            request, "Booking accepted." if action == "accept" else "Booking declined."
        )
    except ValidationError as e:
        messages.error(request, e.messages[0])
    return redirect("owner_portal:booking_detail", pk=pk)


@owner_only
@require_POST
def booking_complete(request: HttpRequest, pk: int) -> HttpResponse:
    """Mark an accepted booking as completed (the client is invited to review)."""
    try:
        booking = get_object_or_404(Booking, pk=pk)
        cast(Callable[[Booking], Booking], getattr(booking_services, "complete"))(booking)
        audit(
            request.user,
            "booking.complete",
            f"{booking.reference}: marked completed",
            target=booking,
            request=request,
        )
        messages.success(
            request, "Marked as completed. The client was invited to leave a review."
        )
    except ValidationError as e:
        messages.error(request, e.messages[0])
    return redirect("owner_portal:booking_detail", pk=pk)


@owner_only
@require_POST
def booking_cancel(request: HttpRequest, pk: int) -> HttpResponse:
    """Cancel an accepted booking on behalf of the owner."""
    try:
        cast(Callable[..., Booking], getattr(booking_services, "cancel"))(
            get_object_or_404(Booking, pk=pk),
            by_owner=True,
            message=request.POST.get("message", ""),
        )
        audit(
            request.user,
            "booking.cancel",
            f"Booking {pk} cancelled by owner",
            target_type="Booking",
            target_id=pk,
            request=request,
        )
        messages.success(request, "Booking cancelled.")
    except ValidationError as e:
        messages.error(request, e.messages[0])
    return redirect("owner_portal:booking_detail", pk=pk)


# ------------------------------------------------------------------ calendar
@owner_only
def calendar_view(request: HttpRequest) -> HttpResponse:
    """Monthly calendar of non-cancelled bookings (``?y=YYYY&m=M``)."""
    today = timezone.localdate()
    first = _requested_month(request, today)
    last = first.replace(day=calendar.monthrange(first.year, first.month)[1])

    events = (
        _bookings()
        .filter(event_date__range=(first, last))
        .exclude(status__in=[Booking.Status.CANCELLED, Booking.Status.REJECTED])
    )
    by_day: dict[int, list[Booking]] = {}
    for booking in events:
        by_day.setdefault(booking.event_date.day, []).append(booking)

    is_current_month = (first.year, first.month) == (today.year, today.month)
    weeks: list[list[dict[str, int | list[Booking] | bool]]] = [
        [
            {
                "day": day,
                "events": by_day.get(day, []),
                "today": is_current_month and day == today.day,
            }
            for day in week
        ]
        for week in calendar.Calendar(firstweekday=0).monthdayscalendar(
            first.year, first.month
        )
    ]
    context: dict[str, Any] = {
        "weeks": weeks,
        "month_label": first.strftime("%B %Y"),
        "prev": _month_shift(first, -1),
        "next": _month_shift(first, 1),
        "active": "calendar",
    }
    return render(request, "owner_portal/calendar.html", context)


# ------------------------------------------------------------------ services
@owner_only
def service_list(request: HttpRequest) -> HttpResponse:
    """All services with their booking counts, plus the "add category" form."""
    context: dict[str, Any] = {
        "services": Service.objects.select_related("category").annotate(
            n_bookings=Count("bookings")
        ),
        "cat_form": CategoryForm(prefix="cat"),
        "active": "services",
    }
    return render(request, "owner_portal/service_list.html", context)


@owner_only
def service_form(request: HttpRequest, pk: int | None = None) -> HttpResponse:
    """Create a service, or edit one when ``pk`` is given."""
    instance = get_object_or_404(Service, pk=pk) if pk else None
    if request.method == "POST":
        form = ServiceForm(request.POST, request.FILES, instance=instance)
        if form.is_valid():
            form.save()
            messages.success(request, "Service saved.")
            return redirect("owner_portal:service_list")
    else:
        form = ServiceForm(instance=instance)
    context: dict[str, Any] = {
        "form": form,
        "service": instance,
        "active": "services",
    }
    return render(request, "owner_portal/service_form.html", context)


@owner_only
@require_POST
def service_delete(request: HttpRequest, pk: int) -> HttpResponse:
    """Delete a service, or only hide it when it already has bookings."""
    service = get_object_or_404(Service, pk=pk)
    if Booking.objects.filter(service=service).exists():
        service.is_active = False
        service.save(update_fields=["is_active"])
        messages.info(
            request, "This service has bookings, so it was hidden instead of deleted."
        )
    else:
        service.delete()
        messages.success(request, "Service deleted.")
    return redirect("owner_portal:service_list")


@owner_only
@require_POST
def category_create(request: HttpRequest) -> HttpResponse:
    """Add a service category from the services page."""
    form = CategoryForm(request.POST, prefix="cat")
    if form.is_valid():
        form.save()
        messages.success(request, "Category added.")
    else:
        messages.error(
            request, "Could not add category (name required and must be unique)."
        )
    return redirect("owner_portal:service_list")


# ------------------------------------------------------------------ portfolio
@owner_only
def portfolio_list(request: HttpRequest) -> HttpResponse:
    """Portfolio gallery (filterable by type) with the "publish new item" form."""
    if request.method == "POST":
        form = PortfolioForm(request.POST, request.FILES)
        if form.is_valid():
            item = cast(PortfolioItem, form.save(commit=False))
            item.created_by = request.user
            item.save()
            messages.success(
                request, "Published! It is now visible on your public gallery."
            )
            return redirect("owner_portal:portfolio_list")
    else:
        form = PortfolioForm()

    items = PortfolioItem.objects.select_related("service")
    kind = request.GET.get("type")
    if kind in PortfolioItem.MediaType.values:
        items = items.filter(media_type=kind)
    from core.pagination import paginate
    page, querystring_prefix = paginate(request, items, per_page=24)
    context: dict[str, Any] = {
        "form": form,
        "items": page,
        "kind": kind,
        "types": PortfolioItem.MediaType.choices,
        "querystring_prefix": querystring_prefix,
        "active": "portfolio",
    }
    return render(request, "owner_portal/portfolio_list.html", context)


@owner_only
def portfolio_edit(request: HttpRequest, pk: int) -> HttpResponse:
    """Edit one portfolio item."""
    item = get_object_or_404(PortfolioItem, pk=pk)
    if request.method == "POST":
        form = PortfolioForm(request.POST, request.FILES, instance=item)
        if form.is_valid():
            form.save()
            messages.success(request, "Item updated.")
            return redirect("owner_portal:portfolio_list")
    else:
        form = PortfolioForm(instance=item)
    context: dict[str, Any] = {"form": form, "item": item, "active": "portfolio"}
    return render(request, "owner_portal/portfolio_edit.html", context)


@owner_only
@require_POST
def portfolio_toggle(request: HttpRequest, pk: int) -> HttpResponse:
    """Show or hide a portfolio item on the public gallery."""
    item = get_object_or_404(PortfolioItem, pk=pk)
    item.is_published = not item.is_published
    item.save(update_fields=["is_published"])
    messages.success(
        request,
        "Published." if item.is_published else "Hidden from the public gallery.",
    )
    return redirect("owner_portal:portfolio_list")


@owner_only
@require_POST
def portfolio_delete(request: HttpRequest, pk: int) -> HttpResponse:
    """Delete a portfolio item and its stored files."""
    item = get_object_or_404(PortfolioItem, pk=pk)
    stored_files: list[Any] = [item.media_file, item.thumbnail]
    item.delete()  # remove the row first, so a failure never leaves a broken item
    for stored_file in stored_files:
        if stored_file:
            stored_file.delete(save=False)
    messages.success(request, "Item deleted.")
    return redirect("owner_portal:portfolio_list")


# ------------------------------------------------------------------ reviews
@owner_only
def reviews(request: HttpRequest) -> HttpResponse:
    """All reviews, with controls to reply to them or hide them."""
    qs = Review.objects.select_related("client", "service")
    from core.pagination import paginate
    page, querystring_prefix = paginate(request, qs, per_page=24)
    context: dict[str, Any] = {
        "reviews": page,
        "reply_form": ReplyForm(),
        "querystring_prefix": querystring_prefix,
        "active": "reviews",
    }
    return render(request, "owner_portal/reviews.html", context)


@owner_only
@require_POST
def review_reply(request: HttpRequest, pk: int) -> HttpResponse:
    """Save the owner's public reply to a review."""
    review = get_object_or_404(Review, pk=pk)
    form = ReplyForm(request.POST, instance=review)
    if form.is_valid():
        form.save()
        messages.success(request, "Reply published.")
    else:
        messages.error(request, "Could not save the reply.")
    return redirect("owner_portal:reviews")


@owner_only
@require_POST
def review_toggle(request: HttpRequest, pk: int) -> HttpResponse:
    """Show or hide a review on the public site."""
    review = get_object_or_404(Review, pk=pk)
    review.is_visible = not review.is_visible
    review.save(update_fields=["is_visible"])
    messages.success(
        request,
        (
            "Review is now public."
            if review.is_visible
            else "Review hidden from the public."
        ),
    )
    return redirect("owner_portal:reviews")


# ------------------------------------------------------------------ branding
@owner_only
def branding(request: HttpRequest) -> HttpResponse:
    """Website settings: name, logo, colors, contact details and chatbot."""
    site = SiteSettings.load()

    # "Remove logo" is a separate POST to this same URL; handle it before the form.
    if request.method == "POST" and request.POST.get("remove_logo") and site.logo:
        site.logo.delete(save=True)
        audit(request.user, "branding.logo_removed", "Logo removed", target=site, request=request)
        messages.success(request, "Logo removed.")
        return redirect("owner_portal:branding")

    if request.method == "POST":
        form = BrandingForm(request.POST, request.FILES, instance=site)
        if form.is_valid():
            form.save()
            audit(
                request.user,
                "branding.update",
                "Website settings updated",
                target=site,
                request=request,
            )
            messages.success(request, "Website settings saved — your changes are live.")
            return redirect("owner_portal:branding")
    else:
        form = BrandingForm(instance=site)
    return render(
        request, "owner_portal/branding.html", {"form": form, "active": "branding"}
    )