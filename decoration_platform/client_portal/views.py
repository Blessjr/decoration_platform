import uuid

from django.contrib import messages
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from bookings import services as booking_services
from bookings.models import Booking, Review
from catalog.models import Service
from core.decorators import role_required

client_only = role_required("CLIENT")


@client_only
def dashboard(request):
    bookings = Booking.objects.filter(client=request.user).select_related("service")
    stats = {
        "total": bookings.count(),
        "pending": bookings.filter(status=Booking.Status.PENDING).count(),
        "accepted": bookings.filter(status=Booking.Status.ACCEPTED).count(),
        "completed": bookings.filter(status=Booking.Status.COMPLETED).count(),
    }
    completed = bookings.filter(status=Booking.Status.COMPLETED)
    reviewed_service_ids = set(
        Review.objects.filter(
            client=request.user, service_id__in=completed.values("service_id")
        ).values_list("service_id", flat=True)
    )
    to_review = [b for b in completed if b.service_id not in reviewed_service_ids]
    upcoming = bookings.filter(status=Booking.Status.ACCEPTED).order_by("event_date")[:3]
    featured = Service.objects.filter(is_active=True)[:3]
    return render(request, "client_portal/dashboard.html", {
        "stats": stats, "recent": bookings[:5], "to_review": to_review, "upcoming": upcoming,
        "featured": featured, "active": "dashboard"})


@client_only
def booking_create(request, service_id):
    from .forms import BookingForm
    service = get_object_or_404(Service, pk=service_id, is_active=True)
    # Resolve a retried submit before ModelForm's unique validation would turn
    # the duplicate key into a form error instead of a redirect.
    if request.method == "POST" and request.POST.get("idempotency_key"):
        try:
            posted_key = uuid.UUID(request.POST["idempotency_key"])
        except (ValueError, TypeError):
            posted_key = None
        if posted_key:
            existing = Booking.objects.filter(
                client=request.user, idempotency_key=posted_key
            ).first()
            if existing:
                return redirect("client_portal:booking_detail", pk=existing.pk)
    form = BookingForm(request.POST or None, initial={"contact_phone": request.user.phone})
    if request.method == "POST" and form.is_valid():
        key = form.cleaned_data.get("idempotency_key")
        if key and Booking.objects.filter(client=request.user, idempotency_key=key).exists():
            existing = Booking.objects.filter(client=request.user, idempotency_key=key).first()
            return redirect("client_portal:booking_detail", pk=existing.pk)
        booking = form.save(commit=False)
        booking.client = request.user
        booking.service = service
        booking.idempotency_key = key
        try:
            with transaction.atomic():
                booking.save()
        except IntegrityError:
            # A retried POST won the race; send the client to the booking that exists.
            existing = (
                Booking.objects.filter(client=request.user, idempotency_key=key).first()
                if key else None
            )
            if existing:
                return redirect("client_portal:booking_detail", pk=existing.pk)
            form.add_error(None, "This booking request was already submitted.")
        else:
            booking_services.submit_booking(booking)
            messages.success(request, "Your booking request was sent! The owner will accept or decline it soon.")
            return redirect("client_portal:booking_detail", pk=booking.pk)
    return render(request, "client_portal/booking_form.html", {"form": form, "service": service, "active": "book"})


@client_only
def booking_list(request):
    status = request.GET.get("status", "")
    bookings = Booking.objects.filter(client=request.user).select_related("service")
    if status in Booking.Status.values:
        bookings = bookings.filter(status=status)
    from core.pagination import paginate
    page, querystring_prefix = paginate(request, bookings, per_page=24)
    return render(request, "client_portal/booking_list.html", {
        "bookings": page, "status": status, "statuses": Booking.Status.choices,
        "querystring_prefix": querystring_prefix, "active": "bookings"})


@client_only
def booking_detail(request, pk):
    booking = get_object_or_404(Booking.objects.select_related("service"), pk=pk, client=request.user)
    has_review = Review.objects.filter(client=request.user, service=booking.service).exists()
    return render(request, "client_portal/booking_detail.html", {
        "booking": booking, "has_review": has_review, "active": "bookings"})


@client_only
@require_POST
def booking_cancel(request, pk):
    booking = get_object_or_404(Booking, pk=pk, client=request.user)
    try:
        booking_services.cancel(booking)
        messages.success(request, "Booking cancelled.")
    except ValidationError as e:
        messages.error(request, e.messages[0])
    return redirect("client_portal:booking_detail", pk=pk)


@client_only
def my_reviews(request):
    reviews = Review.objects.filter(client=request.user).select_related("service")
    from core.pagination import paginate
    page, querystring_prefix = paginate(request, reviews, per_page=24)
    return render(request, "client_portal/my_reviews.html", {"reviews": page, "querystring_prefix": querystring_prefix, "active": "reviews"})


@client_only
def review_create(request, service_id):
    from .forms import ReviewForm
    service = get_object_or_404(Service, pk=service_id)
    if Review.objects.filter(client=request.user, service=service).exists():
        messages.info(request, "You have already reviewed this service. Thank you!")
        return redirect("client_portal:my_reviews")
    form = ReviewForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        try:
            booking_services.add_review(request.user, service, form.cleaned_data["rating"], form.cleaned_data["comment"])
            messages.success(request, "Thank you for your review!")
            return redirect("client_portal:my_reviews")
        except ValidationError as e:
            messages.error(request, e.messages[0])
    return render(request, "client_portal/review_form.html", {"form": form, "service": service, "active": "reviews"})
