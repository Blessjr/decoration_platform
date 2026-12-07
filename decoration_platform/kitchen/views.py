from __future__ import annotations

from datetime import timedelta
from decimal import Decimal

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.contrib.auth.views import LoginView
from django.core.exceptions import PermissionDenied
from django.db.models import Avg, Count, Q, Sum
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from core.utils import audit, notify, notify_roles

from .forms import KitchenBookingForm, KitchenMediaForm, KitchenReviewForm, KitchenSpaceForm
from .models import KitchenBooking, KitchenFavorite, KitchenMedia, KitchenReview, KitchenSpace

# ------------------------------------------------------------------ helpers
def _role(user) -> str:
    return getattr(user, "effective_role", "CLIENT")


def _is_admin(user) -> bool:
    return _role(user) == "ADMIN" or getattr(user, "is_superuser", False)


def _is_owner(user) -> bool:
    return _role(user) == "OWNER" or _is_admin(user)


def _is_kitchen_owner(user, kitchen: KitchenSpace) -> bool:
    return kitchen.owner_id == user.pk or _is_admin(user)


def _public_kitchens():
    return KitchenSpace.objects.filter(is_published=True, is_suspended=False, is_unavailable=False).select_related("owner").order_by("-is_featured", "name")


def _kitchen_or_404(pk, public=False):
    if public:
        return get_object_or_404(_public_kitchens(), pk=pk)
    return get_object_or_404(KitchenSpace.objects.select_related("owner"), pk=pk)


def _conflicts(kitchen, starts_at, ends_at, exclude_pk=None):
    qs = KitchenBooking.objects.filter(
        kitchen=kitchen,
        status__in=[KitchenBooking.Status.PENDING, KitchenBooking.Status.CONFIRMED],
        starts_at__lt=ends_at,
        ends_at__gt=starts_at,
    )
    if exclude_pk:
        qs = qs.exclude(pk=exclude_pk)
    return qs


def _quote(kitchen: KitchenSpace, starts_at, ends_at, discount_code="") -> dict:
    hours = max(0.25, (ends_at - starts_at).total_seconds() / 3600)
    if kitchen.hourly_price is not None:
        base = Decimal(kitchen.hourly_price) * Decimal(str(hours))
    elif kitchen.daily_price is not None:
        base = Decimal(kitchen.daily_price) * Decimal(str(max(1, hours / 24)))
    elif kitchen.weekly_price is not None:
        base = Decimal(kitchen.weekly_price) * Decimal(str(max(1, hours / (24 * 7))))
    elif kitchen.monthly_price is not None:
        base = Decimal(kitchen.monthly_price) * Decimal(str(max(1, hours / (24 * 30))))
    else:
        base = Decimal("0")
    base = base.quantize(Decimal("0.01"))
    pct = Decimal(min(100, max(0, kitchen.discount_percent or 0))) / Decimal("100")
    discount = (base * pct).quantize(Decimal("0.01"))
    total = max(Decimal("0"), base - discount + Decimal(kitchen.additional_service_charge or 0)).quantize(Decimal("0.01"))
    return {"base": base, "discount_amount": discount, "total": total, "hours": hours}


def _notify_kitchen(kitchen, message, link=""):
    notify(kitchen.owner, message, link)
    notify_roles(["ADMIN"], message, link)


# ------------------------------------------------------------------ public
def landing(request):
    kitchens = _public_kitchens().filter(is_featured=True)[:6] or _public_kitchens()[:6]
    return render(request, "kitchen/landing.html", {"kitchens": kitchens})


def kitchen_list(request):
    kitchens = _public_kitchens()
    q = request.GET.get("q", "").strip()
    location = request.GET.get("location", "").strip()
    category = request.GET.get("category", "").strip()
    rental = request.GET.get("rental", "").strip()
    price_max = request.GET.get("price_max", "").strip()
    capacity = request.GET.get("capacity", "").strip()
    rating = request.GET.get("rating", "").strip()
    if q:
        kitchens = kitchens.filter(Q(name__icontains=q) | Q(description__icontains=q) | Q(short_description__icontains=q))
    if location:
        kitchens = kitchens.filter(Q(location__icontains=location) | Q(city__icontains=location) | Q(state__icontains=location))
    if category in KitchenSpace.Category.values:
        kitchens = kitchens.filter(category=category)
    if rental == "hourly":
        kitchens = kitchens.filter(hourly_price__isnull=False)
    elif rental == "daily":
        kitchens = kitchens.filter(daily_price__isnull=False)
    elif rental == "weekly":
        kitchens = kitchens.filter(weekly_price__isnull=False)
    elif rental == "monthly":
        kitchens = kitchens.filter(monthly_price__isnull=False)
    if price_max:
        try:
            kitchens = kitchens.filter(hourly_price__lte=Decimal(price_max)) | kitchens.filter(daily_price__lte=Decimal(price_max)) | kitchens.filter(weekly_price__lte=Decimal(price_max)) | kitchens.filter(monthly_price__lte=Decimal(price_max))
        except Exception:  # noqa: BLE001
            pass
    if capacity:
        try:
            kitchens = kitchens.filter(capacity__gte=int(capacity))
        except ValueError:
            pass
    kitchens = kitchens.annotate(avg_rating=Avg("reviews__rating", filter=Q(reviews__is_visible=True)), review_count=Count("reviews", filter=Q(reviews__is_visible=True)))
    sort = request.GET.get("sort", "")
    if sort == "price":
        kitchens = kitchens.order_by("hourly_price", "daily_price", "weekly_price", "monthly_price", "name")
    elif sort == "popular":
        kitchens = kitchens.order_by("-favorites", "-review_count", "name") if False else kitchens.order_by("-is_featured", "-review_count", "name")
    elif sort == "rating":
        kitchens = kitchens.order_by("-avg_rating", "-review_count", "name")
    if rating:
        try:
            kitchens = kitchens.filter(avg_rating__gte=float(rating))
        except ValueError:
            pass
    from core.pagination import paginate
    page, querystring_prefix = paginate(request, kitchens, per_page=24)
    return render(request, "kitchen/kitchen_list.html", {
        "kitchens": page, "categories": KitchenSpace.Category.choices, "querystring_prefix": querystring_prefix,
    })


def kitchen_detail(request, pk):
    kitchen = _kitchen_or_404(pk, public=False)
    if not kitchen.is_published and not _is_kitchen_owner(request.user, kitchen):
        if not request.user.is_authenticated:
            return redirect("accounts:login")
        raise PermissionDenied
    reviews = kitchen.reviews.filter(is_visible=True).select_related("client")[:50]
    media = kitchen.media.all()
    stats = kitchen.review_stats
    user = request.user
    can_review = bool(user.is_authenticated and not kitchen.reviews.filter(client=user).exists())
    is_favorite = bool(user.is_authenticated and kitchen.favorites.filter(user=user).exists())
    conflicts = []
    return render(request, "kitchen/kitchen_detail.html", {
        "kitchen": kitchen, "reviews": reviews, "media": media, "stats": stats,
        "can_review": can_review, "is_favorite": is_favorite, "conflicts": conflicts,
    })


@login_required
@require_POST
def toggle_favorite(request, pk):
    kitchen = get_object_or_404(KitchenSpace, pk=pk, is_published=True, is_suspended=False)
    fav, created = KitchenFavorite.objects.get_or_create(user=request.user, kitchen=kitchen)
    if created:
        messages.success(request, "Saved to favorites.")
    else:
        fav.delete()
        messages.success(request, "Removed from favorites.")
    return redirect("kitchen:detail", pk=pk)


# ------------------------------------------------------------------ client
@login_required
def client_dashboard(request):
    user = request.user
    bookings = KitchenBooking.objects.filter(client=user).select_related("kitchen", "kitchen__owner")
    kitchen_reviews = KitchenReview.objects.filter(client=user).select_related("kitchen")[:50]
    favorites = KitchenFavorite.objects.filter(user=user).select_related("kitchen")[:50]
    from messaging.models import Conversation
    messages_qs = Conversation.objects.filter(client=user) if _role(user) == "CLIENT" else Conversation.objects.none()
    return render(request, "kitchen/client_dashboard.html", {
        "stats": {
            "total": bookings.count(),
            "upcoming": bookings.filter(status=KitchenBooking.Status.CONFIRMED, starts_at__gte=timezone.now()).count(),
            "completed": bookings.filter(status=KitchenBooking.Status.COMPLETED).count(),
            "pending": bookings.filter(status=KitchenBooking.Status.PENDING).count(),
            "cancelled": bookings.filter(status=KitchenBooking.Status.CANCELLED).count(),
            "favorites": favorites.count(),
            "reviews": kitchen_reviews.count(),
            "payments": None,
        },
        "upcoming": bookings.filter(starts_at__gte=timezone.now(), status__in=[KitchenBooking.Status.PENDING, KitchenBooking.Status.CONFIRMED]).order_by("starts_at")[:5],
        "recent": bookings[:5],
        "recent_messages": list(messages_qs[:5]),
        "recent_searches": [],
        "recommended": _public_kitchens().filter(is_featured=True)[:4],
        "favorites": favorites[:4],
        "kitchen_reviews": kitchen_reviews[:4],
        "user": user,
        "active": "dashboard",
    })


@login_required
def client_bookings(request):
    bookings = KitchenBooking.objects.filter(client=request.user).select_related("kitchen").order_by("-created_at")
    status = request.GET.get("status", "")
    if status in KitchenBooking.Status.values:
        bookings = bookings.filter(status=status)
    from core.pagination import paginate
    page, querystring_prefix = paginate(request, bookings, per_page=24)
    return render(request, "kitchen/client_bookings.html", {"bookings": page, "status": status, "statuses": KitchenBooking.Status.choices, "querystring_prefix": querystring_prefix, "active": "bookings"})


@login_required
def client_favorites(request):
    favorites = KitchenFavorite.objects.filter(user=request.user).select_related("kitchen")[:200]
    return render(request, "kitchen/client_favorites.html", {"favorites": favorites, "active": "favorites"})


@login_required
def kitchen_booking_create(request, pk):
    kitchen = _kitchen_or_404(pk)
    if not kitchen.is_available:
        messages.error(request, "This kitchen is not currently available.")
        return redirect("kitchen:detail", pk=pk)
    form = KitchenBookingForm(request.POST or None, initial={"num_users": 1, "contact_phone": getattr(request.user, "phone", "")})
    quote = None
    if request.method == "POST" and form.is_valid():
        starts_at = form.cleaned_data["starts_at"]
        ends_at = form.cleaned_data["ends_at"]
        if kitchen.capacity and form.cleaned_data["num_users"] > kitchen.capacity:
            form.add_error("num_users", f"This kitchen holds at most {kitchen.capacity} people.")
        elif _conflicts(kitchen, starts_at, ends_at).exists():
            form.add_error("starts_at", "This kitchen is already reserved during that time.")
        else:
            q = _quote(kitchen, starts_at, ends_at, form.cleaned_data.get("discount_code", ""))
            booking = KitchenBooking.objects.create(
                client=request.user, kitchen=kitchen, starts_at=starts_at, ends_at=ends_at,
                num_users=form.cleaned_data["num_users"], activities=form.cleaned_data.get("activities", ""),
                requirements=form.cleaned_data.get("requirements", ""), contact_phone=form.cleaned_data.get("contact_phone", ""),
                total_cost=q["total"], discount_amount=q["discount_amount"], discount_code=form.cleaned_data.get("discount_code", ""),
                security_deposit=kitchen.security_deposit,
            )
            _notify_kitchen(kitchen, f"New kitchen booking request {booking.reference} for {kitchen.name}.", reverse("kitchen:owner_bookings"))
            messages.success(request, f"Booking request {booking.reference} sent.")
            return redirect("kitchen:client_booking_detail", pk=booking.pk)
    if form.is_bound and form.is_valid():
        try:
            quote = _quote(kitchen, form.cleaned_data["starts_at"], form.cleaned_data["ends_at"], form.cleaned_data.get("discount_code", ""))
        except Exception:  # noqa: BLE001
            quote = None
    return render(request, "kitchen/kitchen_booking.html", {"kitchen": kitchen, "form": form, "quote": quote, "active": "bookings"})


@login_required
def client_booking_detail(request, pk):
    booking = get_object_or_404(KitchenBooking.objects.select_related("kitchen", "kitchen__owner"), pk=pk)
    if booking.client_id != request.user.pk and not _is_kitchen_owner(request.user, booking.kitchen):
        raise PermissionDenied
    return render(request, "kitchen/client_booking_detail.html", {"booking": booking, "active": "bookings"})


@login_required
@require_POST
def kitchen_booking_cancel(request, pk):
    booking = get_object_or_404(KitchenBooking, pk=pk)
    if booking.client_id != request.user.pk and not _is_kitchen_owner(request.user, booking.kitchen):
        raise PermissionDenied
    if not booking.is_open:
        messages.error(request, "This booking can no longer be cancelled.")
    else:
        booking.status = KitchenBooking.Status.CANCELLED
        booking.save(update_fields=["status", "updated_at"])
        notify(booking.kitchen.owner, f"Kitchen booking {booking.reference} was cancelled.", reverse("kitchen:owner_bookings"))
        messages.success(request, "Booking cancelled.")
    return redirect("kitchen:client_booking_detail", pk=pk)


@login_required
def kitchen_review_create(request, pk):
    kitchen = get_object_or_404(KitchenSpace, pk=pk)
    if kitchen.reviews.filter(client=request.user).exists():
        messages.info(request, "You already reviewed this kitchen.")
        return redirect("kitchen:detail", pk=pk)
    form = KitchenReviewForm(request.POST or None, request.FILES or None)
    if request.method == "POST" and form.is_valid():
        verified = kitchen.bookings.filter(client=request.user, status=KitchenBooking.Status.COMPLETED).first()
        review = form.save(commit=False)
        review.kitchen = kitchen
        review.client = request.user
        review.booking = verified
        review.is_verified = bool(verified)
        review.save()
        _notify_kitchen(kitchen, f"New kitchen review for {kitchen.name}.", reverse("kitchen:owner_reviews"))
        messages.success(request, "Thank you for your review!")
        return redirect("kitchen:detail", pk=pk)
    return render(request, "kitchen/kitchen_review.html", {"kitchen": kitchen, "form": form, "active": "reviews"})


# ------------------------------------------------------------------ owner / professional cook
@login_required
def owner_dashboard(request):
    if not _is_owner(request.user):
        raise PermissionDenied
    kitchens = KitchenSpace.objects.filter(owner=request.user) if not _is_admin(request.user) else KitchenSpace.objects.all()
    kitchen_ids = list(kitchens.values_list("pk", flat=True))
    bookings = KitchenBooking.objects.select_related("client", "kitchen").filter(kitchen_id__in=kitchen_ids)
    paid_pending = 0
    revenue = bookings.filter(status__in=[KitchenBooking.Status.CONFIRMED, KitchenBooking.Status.COMPLETED]).aggregate(t=Sum("total_cost"))["t"] or 0
    cancelled = bookings.filter(status=KitchenBooking.Status.CANCELLED).count()
    total = bookings.count()
    active_listings = kitchens.filter(is_published=True, is_suspended=False).count()
    from messaging.models import Conversation
    inquiries = Conversation.objects.all()[:5]
    return render(request, "kitchen/owner_dashboard.html", {
        "stats": {
            "kitchens": kitchens.count(), "active": active_listings,
            "bookings": total, "pending": bookings.filter(status=KitchenBooking.Status.PENDING).count(),
            "confirmed": bookings.filter(status=KitchenBooking.Status.CONFIRMED).count(),
            "cancelled": cancelled, "completed": bookings.filter(status=KitchenBooking.Status.COMPLETED).count(),
            "earnings": revenue, "monthly": revenue, "yearly": revenue,
            "occupancy": 0 if not kitchens else round(bookings.filter(status=KitchenBooking.Status.CONFIRMED).count() / max(1, kitchens.count()) * 100),
            "paid_pending": paid_pending,
        },
        "kitchens": kitchens[:10], "upcoming": bookings.filter(starts_at__gte=timezone.now(), status=KitchenBooking.Status.CONFIRMED).order_by("starts_at")[:5],
        "recent_inquiries": inquiries, "reviews": KitchenReview.objects.filter(kitchen_id__in=kitchen_ids).select_related("client", "kitchen")[:5],
        "notifications": __import__("core.models", fromlist=["Notification"]).Notification.objects.filter(user=request.user, is_read=False)[:5],
        "active": "dashboard",
    })


@login_required
def owner_kitchens(request):
    if not _is_owner(request.user):
        raise PermissionDenied
    kitchens = KitchenSpace.objects.select_related("owner").all() if _is_admin(request.user) else KitchenSpace.objects.select_related("owner").filter(owner=request.user)
    kitchens = kitchens.annotate(n_bookings=Count("bookings"), avg_rating=Avg("reviews__rating", filter=Q(reviews__is_visible=True)))
    return render(request, "kitchen/owner_kitchens.html", {"kitchens": kitchens, "active": "kitchens"})


@login_required
def owner_kitchen_form(request, pk=None):
    if not _is_owner(request.user):
        raise PermissionDenied
    instance = None
    if pk:
        instance = get_object_or_404(KitchenSpace, pk=pk)
        if not _is_kitchen_owner(request.user, instance):
            raise PermissionDenied
    form = KitchenSpaceForm(request.POST or None, instance=instance)
    if request.method == "POST" and form.is_valid():
        kitchen = form.save(commit=False)
        kitchen.owner = request.user if instance is None else instance.owner
        if not kitchen.slug:
            from django.utils.text import slugify
            kitchen.slug = slugify(kitchen.name)[:200]
        kitchen.save()
        messages.success(request, "Kitchen saved.")
        return redirect("kitchen:owner_kitchens")
    return render(request, "kitchen/owner_kitchen_form.html", {"form": form, "kitchen": instance, "active": "kitchens"})


@login_required
@require_POST
def owner_kitchen_toggle(request, pk):
    kitchen = get_object_or_404(KitchenSpace, pk=pk)
    if not _is_kitchen_owner(request.user, kitchen):
        raise PermissionDenied
    kitchen.is_published = not kitchen.is_published
    kitchen.save(update_fields=["is_published", "updated_at"])
    messages.success(request, "Published." if kitchen.is_published else "Unpublished.")
    return redirect("kitchen:owner_kitchens")


@login_required
@require_POST
def owner_kitchen_unavailable(request, pk):
    kitchen = get_object_or_404(KitchenSpace, pk=pk)
    if not _is_kitchen_owner(request.user, kitchen):
        raise PermissionDenied
    kitchen.is_unavailable = not kitchen.is_unavailable
    kitchen.save(update_fields=["is_unavailable", "updated_at"])
    messages.success(request, "Marked unavailable." if kitchen.is_unavailable else "Marked available.")
    return redirect("kitchen:owner_kitchens")


@login_required
@require_POST
def owner_kitchen_delete(request, pk):
    kitchen = get_object_or_404(KitchenSpace, pk=pk)
    if not _is_kitchen_owner(request.user, kitchen):
        raise PermissionDenied
    if kitchen.bookings.exists():
        kitchen.is_published = False
        kitchen.save(update_fields=["is_published", "updated_at"])
        messages.info(request, "Kitchen has bookings; unpublished instead of deleted.")
    else:
        kitchen.delete()
        messages.success(request, "Kitchen deleted.")
    return redirect("kitchen:owner_kitchens")


@login_required
@require_POST
def owner_kitchen_media_upload(request, pk):
    kitchen = get_object_or_404(KitchenSpace, pk=pk)
    if not _is_kitchen_owner(request.user, kitchen):
        raise PermissionDenied
    form = KitchenMediaForm(request.POST, request.FILES)
    if form.is_valid():
        media = form.save(commit=False)
        media.kitchen = kitchen
        media.save()
        messages.success(request, "Media uploaded.")
    else:
        messages.error(request, "Could not upload media.")
    return redirect("kitchen:detail", pk=pk)


@login_required
def owner_bookings(request):
    if not _is_owner(request.user):
        raise PermissionDenied
    kitchen_ids = KitchenSpace.objects.all().values_list("pk", flat=True) if _is_admin(request.user) else KitchenSpace.objects.filter(owner=request.user).values_list("pk", flat=True)
    bookings = KitchenBooking.objects.select_related("client", "kitchen").filter(kitchen_id__in=kitchen_ids)
    status = request.GET.get("status", "")
    q = request.GET.get("q", "").strip()
    if status in KitchenBooking.Status.values:
        bookings = bookings.filter(status=status)
    if q:
        bookings = bookings.filter(Q(reference="") | Q(client__username__icontains=q) | Q(client__first_name__icontains=q) | Q(client__last_name__icontains=q) | Q(kitchen__name__icontains=q))
    from core.pagination import paginate
    page, querystring_prefix = paginate(request, bookings, per_page=24)
    return render(request, "kitchen/owner_bookings.html", {"bookings": page, "status": status, "statuses": KitchenBooking.Status.choices, "querystring_prefix": querystring_prefix, "active": "bookings"})


@login_required
def owner_booking_detail(request, pk):
    booking = get_object_or_404(KitchenBooking.objects.select_related("client", "kitchen"), pk=pk)
    if not _is_kitchen_owner(request.user, booking.kitchen):
        raise PermissionDenied
    conflicts = _conflicts(booking.kitchen, booking.starts_at, booking.ends_at, exclude_pk=booking.pk)
    return render(request, "kitchen/owner_booking_detail.html", {"booking": booking, "conflicts": conflicts, "active": "bookings"})


def _owner_booking(request, pk):
    booking = get_object_or_404(KitchenBooking, pk=pk)
    if not _is_kitchen_owner(request.user, booking.kitchen):
        raise PermissionDenied
    return booking


@login_required
@require_POST
def owner_booking_action(request, pk, action):
    booking = _owner_booking(request, pk)
    if action == "accept":
        if booking.status != KitchenBooking.Status.PENDING:
            messages.error(request, "Only pending bookings can be accepted.")
        elif _conflicts(booking.kitchen, booking.starts_at, booking.ends_at, exclude_pk=booking.pk).exists():
            messages.error(request, "Another booking overlaps this time.")
        else:
            booking.status = KitchenBooking.Status.CONFIRMED
            booking.owner_response = request.POST.get("owner_response", "")
            booking.save(update_fields=["status", "owner_response", "updated_at"])
            notify(booking.client, f"Your kitchen booking {booking.reference} was confirmed.", reverse("kitchen:client_booking_detail", args=[booking.pk]))
            messages.success(request, "Booking confirmed.")
    elif action == "reject":
        if booking.status != KitchenBooking.Status.PENDING:
            messages.error(request, "Only pending bookings can be declined.")
        else:
            booking.status = KitchenBooking.Status.REJECTED
            booking.owner_response = request.POST.get("owner_response", "")
            booking.save(update_fields=["status", "owner_response", "updated_at"])
            notify(booking.client, f"Your kitchen booking {booking.reference} was declined.", reverse("kitchen:client_booking_detail", args=[booking.pk]))
            messages.success(request, "Booking declined.")
    elif action == "cancel":
        if not booking.is_open:
            messages.error(request, "This booking can no longer be cancelled.")
        else:
            booking.status = KitchenBooking.Status.CANCELLED
            booking.owner_response = request.POST.get("owner_response", "")
            booking.save(update_fields=["status", "owner_response", "updated_at"])
            notify(booking.client, f"Your kitchen booking {booking.reference} was cancelled.", reverse("kitchen:client_booking_detail", args=[booking.pk]))
            messages.success(request, "Booking cancelled.")
    elif action == "complete":
        booking.status = KitchenBooking.Status.COMPLETED
        booking.save(update_fields=["status", "updated_at"])
        messages.success(request, "Marked completed.")
    elif action == "checkin":
        booking.check_in_at = timezone.now()
        booking.save(update_fields=["check_in_at", "updated_at"])
        messages.success(request, "Checked in.")
    elif action == "checkout":
        booking.check_out_at = timezone.now()
        booking.save(update_fields=["check_out_at", "updated_at"])
        messages.success(request, "Checked out.")
    elif action == "reschedule":
        starts_at = request.POST.get("starts_at")
        ends_at = request.POST.get("ends_at")
        if not starts_at or not ends_at:
            messages.error(request, "Start and end are required.")
        else:
            try:
                starts_dt = timezone.make_aware(timezone.datetime.fromisoformat(starts_at)) if timezone.is_naive(timezone.datetime.fromisoformat(starts_at)) else timezone.datetime.fromisoformat(starts_at)
                ends_dt = timezone.make_aware(timezone.datetime.fromisoformat(ends_at)) if timezone.is_naive(timezone.datetime.fromisoformat(ends_at)) else timezone.datetime.fromisoformat(ends_at)
                if ends_dt <= starts_dt:
                    messages.error(request, "End must be after start.")
                elif _conflicts(booking.kitchen, starts_dt, ends_dt, exclude_pk=booking.pk).exists():
                    messages.error(request, "Another booking overlaps this time.")
                else:
                    booking.starts_at = starts_dt
                    booking.ends_at = ends_dt
                    q = _quote(booking.kitchen, starts_dt, ends_dt, booking.discount_code)
                    booking.total_cost = q["total"]
                    booking.discount_amount = q["discount_amount"]
                    booking.save(update_fields=["starts_at", "ends_at", "total_cost", "discount_amount", "updated_at"])
                    notify(booking.client, f"Kitchen booking {booking.reference} was rescheduled.", reverse("kitchen:client_booking_detail", args=[booking.pk]))
                    messages.success(request, "Booking rescheduled.")
            except (ValueError, OverflowError):
                messages.error(request, "Invalid start/end.")
    elif action == "issue":
        booking.issue_report = (request.POST.get("issue_report") or "")[:5000]
        booking.save(update_fields=["issue_report", "updated_at"])
        messages.success(request, "Issue reported.")
    return redirect("kitchen:owner_booking_detail", pk=pk)


@login_required
def owner_reviews(request):
    if not _is_owner(request.user):
        raise PermissionDenied
    kitchen_ids = KitchenSpace.objects.all().values_list("pk", flat=True) if _is_admin(request.user) else KitchenSpace.objects.filter(owner=request.user).values_list("pk", flat=True)
    reviews = KitchenReview.objects.select_related("client", "kitchen").filter(kitchen_id__in=kitchen_ids)
    return render(request, "kitchen/owner_reviews.html", {"reviews": reviews, "active": "reviews"})


@login_required
@require_POST
def owner_review_toggle(request, pk):
    review = get_object_or_404(KitchenReview, pk=pk)
    if not _is_kitchen_owner(request.user, review.kitchen):
        raise PermissionDenied
    review.is_visible = not review.is_visible
    review.save(update_fields=["is_visible"])
    return redirect("kitchen:owner_reviews")


@login_required
@require_POST
def owner_review_reply(request, pk):
    review = get_object_or_404(KitchenReview, pk=pk)
    if not _is_kitchen_owner(request.user, review.kitchen):
        raise PermissionDenied
    review.owner_reply = (request.POST.get("owner_reply") or "").strip()[:5000]
    review.save(update_fields=["owner_reply"])
    messages.success(request, "Reply published.")
    return redirect("kitchen:owner_reviews")


@login_required
def owner_clients(request):
    if not _is_owner(request.user):
        raise PermissionDenied
    kitchen_ids = KitchenSpace.objects.all().values_list("pk", flat=True) if _is_admin(request.user) else KitchenSpace.objects.filter(owner=request.user).values_list("pk", flat=True)
    clients = []
    for b in KitchenBooking.objects.select_related("client", "kitchen").filter(kitchen_id__in=kitchen_ids):
        clients.append(b.client)
    seen = {}
    for c in clients:
        seen.setdefault(c.pk, {"client": c, "bookings": 0})["bookings"] += 1
    return render(request, "kitchen/owner_clients.html", {"clients": list(seen.values()), "active": "clients"})


# ------------------------------------------------------------------ admin
@login_required
def admin_dashboard(request):
    if not _is_admin(request.user):
        raise PermissionDenied
    bookings = KitchenBooking.objects.select_related("client", "kitchen").all()
    kitchens = KitchenSpace.objects.all()
    from accounts.models import User
    from core.models import AuditLog
    revenue = bookings.filter(status__in=[KitchenBooking.Status.CONFIRMED, KitchenBooking.Status.COMPLETED]).aggregate(t=Sum("total_cost"))["t"] or 0
    return render(request, "kitchen/admin_dashboard.html", {
        "stats": {
            "users": User.objects.count(), "owners": User.objects.filter(role="OWNER").count(), "cooks": User.objects.filter(role="OWNER").count(),
            "clients": User.objects.filter(role="CLIENT").count(), "kitchens": kitchens.count(), "active": kitchens.filter(is_published=True, is_suspended=False).count(),
            "pending_listings": kitchens.filter(is_published=False).count(), "suspended_listings": kitchens.filter(is_suspended=True).count(),
            "reservations": bookings.count(), "pending": bookings.filter(status=KitchenBooking.Status.PENDING).count(),
            "confirmed": bookings.filter(status=KitchenBooking.Status.CONFIRMED).count(), "completed": bookings.filter(status=KitchenBooking.Status.COMPLETED).count(),
            "cancelled": bookings.filter(status=KitchenBooking.Status.CANCELLED).count(), "revenue": revenue, "monthly": revenue,
            "commission": Decimal(revenue) * Decimal("0.00"), "payouts": 0, "transactions": bookings.count(),
            "active_users": User.objects.filter(is_active=True).count(), "suspended_users": User.objects.filter(is_active=False).count(),
        },
        "recent": bookings[:10], "recent_users": User.objects.order_by("-date_joined")[:5],
        "audit": AuditLog.objects.all()[:8], "active": "dashboard",
    })


@login_required
def client_reviews(request):
    reviews = KitchenReview.objects.filter(client=request.user).select_related("kitchen").order_by("-created_at")
    return render(request, "kitchen/client_reviews.html", {"reviews": reviews, "active": "reviews"})


class KitchenLoginView(LoginView):
    template_name = "kitchen/kitchen_login.html"
    redirect_authenticated_user = True
