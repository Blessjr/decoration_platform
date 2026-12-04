from django.conf import settings
from django.db import models
from django.urls import reverse

from catalog.models import Service


class Booking(models.Model):
    class Status(models.TextChoices):
        PENDING = "PENDING", "Pending"
        ACCEPTED = "ACCEPTED", "Accepted"
        REJECTED = "REJECTED", "Declined"
        COMPLETED = "COMPLETED", "Completed"
        CANCELLED = "CANCELLED", "Cancelled"

    client = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="bookings")
    service = models.ForeignKey(Service, on_delete=models.PROTECT, related_name="bookings")
    event_date = models.DateField(db_index=True)
    event_time = models.TimeField(null=True, blank=True)
    event_location = models.CharField(max_length=255)
    event_type = models.CharField(max_length=120, blank=True, help_text="Wedding, birthday, home, office, corporate, seasonal…")
    guest_count = models.PositiveIntegerField(null=True, blank=True)
    budget = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    contact_phone = models.CharField(max_length=30, blank=True)
    details = models.TextField(blank=True)
    # Client-generated key so a double-click / retried POST creates one booking.
    idempotency_key = models.UUIDField(null=True, blank=True, unique=True, editable=False)

    status = models.CharField(max_length=20, choices=Status.choices, default=Status.PENDING, db_index=True)
    owner_response = models.TextField(blank=True)
    quoted_price = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    responded_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ("-created_at",)
        constraints = [
            models.CheckConstraint(
                condition=models.Q(budget__isnull=True) | models.Q(budget__gte=0),
                name="booking_budget_non_negative",
            ),
            models.CheckConstraint(
                condition=models.Q(quoted_price__isnull=True) | models.Q(quoted_price__gte=0),
                name="booking_quoted_price_non_negative",
            ),
            models.CheckConstraint(
                condition=models.Q(guest_count__isnull=True) | models.Q(guest_count__gt=0),
                name="booking_guest_count_positive",
            ),
        ]
        indexes = [
            models.Index(fields=["status", "event_date"], name="booking_status_date_idx"),
            models.Index(fields=["client", "status"], name="booking_client_status_idx"),
            models.Index(fields=["event_date"], name="booking_event_date_idx"),
        ]

    def __str__(self):
        return f"Booking #{self.pk} — {self.service.name} ({self.event_date})"

    @property
    def is_open(self):
        return self.status in (self.Status.PENDING, self.Status.ACCEPTED)

    @property
    def reference(self):
        return f"BK{self.pk:04d}"

    def get_absolute_url(self):
        return reverse("client_portal:booking_detail", args=[self.pk])


class Review(models.Model):
    """A customer review of a service. `is_verified` = the client has a completed booking for it."""

    service = models.ForeignKey(Service, on_delete=models.CASCADE, related_name="reviews")
    client = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="reviews")
    booking = models.ForeignKey(Booking, on_delete=models.SET_NULL, null=True, blank=True, related_name="reviews")
    rating = models.PositiveSmallIntegerField(choices=[(i, str(i)) for i in range(1, 6)], db_index=True)
    comment = models.TextField()
    is_verified = models.BooleanField(default=False)
    is_visible = models.BooleanField(default=True, db_index=True)
    owner_reply = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ("-created_at",)
        constraints = [
            models.UniqueConstraint(fields=["service", "client"], name="one_review_per_client_service"),
            models.CheckConstraint(
                condition=models.Q(rating__gte=1, rating__lte=5),
                name="review_rating_between_1_and_5",
            ),
        ]
        indexes = [
            models.Index(fields=["service", "is_visible"], name="review_service_visible_idx"),
            models.Index(fields=["client", "is_visible"], name="review_client_visible_idx"),
        ]

    def __str__(self):
        return f"{self.rating}/5 — {self.service} by {self.client}"
