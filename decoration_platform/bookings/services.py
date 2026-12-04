"""Booking business rules in one place so every portal behaves the same."""
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.urls import reverse
from django.utils import timezone

from core.utils import notify, notify_roles

from .models import Booking, Review


def submit_booking(booking):
    """Called after a client creates a booking: tell the owner(s)."""
    notify_roles(
        ["OWNER"],
        f"New booking request {booking.reference}: {booking.service.name} on {booking.event_date:%b %d, %Y} "
        f"from {booking.client.display_name}.",
        reverse("owner_portal:booking_detail", args=[booking.pk]),
    )


def same_day_conflicts(booking):
    """Accepted bookings on the same date (a warning for the owner, not a hard block)."""
    return Booking.objects.filter(status=Booking.Status.ACCEPTED, event_date=booking.event_date
                                  ).exclude(pk=booking.pk).select_related("service", "client")


def decide(booking, accept, message="", quoted_price=None):
    """Owner accepts or declines a PENDING booking."""
    # Keep the row lock short; email/notification I/O happens after commit so a
    # slow SMTP server cannot hold the booking lock.
    with transaction.atomic():
        booking = Booking.objects.select_for_update().get(pk=booking.pk)
        if booking.status != Booking.Status.PENDING:
            raise ValidationError("Only pending bookings can be accepted or declined.")
        booking.status = Booking.Status.ACCEPTED if accept else Booking.Status.REJECTED
        booking.owner_response = message
        if accept and quoted_price is not None:
            booking.quoted_price = quoted_price
        booking.responded_at = timezone.now()
        booking.save()
    word = "accepted ✅" if accept else "declined"
    notify(booking.client, f"Your booking {booking.reference} ({booking.service.name}) was {word}.",
           reverse("client_portal:booking_detail", args=[booking.pk]))
    return booking


def complete(booking):
    with transaction.atomic():
        booking = Booking.objects.select_for_update().get(pk=booking.pk)
        if booking.status != Booking.Status.ACCEPTED:
            raise ValidationError("Only accepted bookings can be marked completed.")
        booking.status = Booking.Status.COMPLETED
        booking.save()
    notify(booking.client, f"Your booking {booking.reference} is completed. Please leave a review!",
           reverse("client_portal:review_create", args=[booking.service_id]))
    return booking


def cancel(booking, by_owner=False, message=""):
    with transaction.atomic():
        booking = Booking.objects.select_for_update().get(pk=booking.pk)
        if not booking.is_open:
            raise ValidationError("This booking can no longer be cancelled.")
        booking.status = Booking.Status.CANCELLED
        if message:
            booking.owner_response = message
        booking.save()
    if by_owner:
        notify(booking.client, f"Your booking {booking.reference} was cancelled by the owner.",
               reverse("client_portal:booking_detail", args=[booking.pk]))
    else:
        notify_roles(["OWNER"], f"{booking.client.display_name} cancelled booking {booking.reference}.",
                     reverse("owner_portal:booking_detail", args=[booking.pk]))
    return booking


def add_review(client, service, rating, comment):
    """Create a review (one per client per service). Marks it verified when the client has a completed booking."""
    if Review.objects.filter(client=client, service=service).exists():
        raise ValidationError("You have already reviewed this service.")
    done = Booking.objects.filter(client=client, service=service, status=Booking.Status.COMPLETED).first()
    try:
        with transaction.atomic():
            review = Review.objects.create(service=service, client=client, booking=done, rating=rating,
                                           comment=comment, is_verified=bool(done))
    except IntegrityError:
        # The unique constraint caught a double submit that raced the pre-check.
        raise ValidationError("You have already reviewed this service.") from None
    notify_roles(["OWNER"], f"New {rating}-star review on {service.name} from {client.display_name}.",
                 reverse("owner_portal:reviews"))
    return review
