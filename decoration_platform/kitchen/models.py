from django.conf import settings
from django.contrib.auth.models import AbstractUser
from django.db import models
from django.urls import reverse


class KitchenUser(AbstractUser):
    class Role(models.TextChoices):
        CLIENT = "CLIENT", "Client"
        OWNER = "OWNER", "Kitchen owner / professional cook"
        ADMIN = "ADMIN", "Administrator"

    role = models.CharField(max_length=10, choices=Role.choices, default=Role.CLIENT, db_index=True)
    phone = models.CharField(max_length=30, blank=True)
    avatar = models.ImageField(upload_to="kitchen/avatars/", blank=True, null=True)

    groups = models.ManyToManyField("auth.Group", verbose_name="groups", blank=True, related_name="kitchen_user_set", related_query_name="kitchen_user")
    user_permissions = models.ManyToManyField("auth.Permission", verbose_name="user permissions", blank=True, related_name="kitchen_user_set", related_query_name="kitchen_user")
    @property
    def effective_role(self):
        return self.Role.ADMIN if self.is_superuser else self.role

    @property
    def display_name(self):
        return self.get_full_name() or self.username

    @property
    def initial(self):
        return (self.display_name[:1] or "?").upper()

class KitchenSpace(models.Model):
    class Category(models.TextChoices):
        COMMERCIAL = "COMMERCIAL", "Commercial kitchens"
        SHARED = "SHARED", "Shared kitchens"
        BAKERY = "BAKERY", "Bakery kitchens"
        CATERING = "CATERING", "Catering kitchens"
        RESTAURANT = "RESTAURANT", "Restaurant kitchens"
        CLOUD = "CLOUD", "Cloud kitchens"
        INDUSTRIAL = "INDUSTRIAL", "Industrial kitchens"

    owner = models.ForeignKey("kitchen.KitchenUser", on_delete=models.CASCADE, related_name="kitchen_spaces", db_index=True)
    name = models.CharField(max_length=180)
    slug = models.SlugField(max_length=200, blank=True)
    category = models.CharField(max_length=20, choices=Category.choices, default=Category.COMMERCIAL, db_index=True)
    short_description = models.CharField(max_length=240, blank=True)
    description = models.TextField()
    location = models.CharField(max_length=255)
    city = models.CharField(max_length=120, blank=True)
    state = models.CharField(max_length=60, blank=True)
    postal_code = models.CharField(max_length=20, blank=True)
    capacity = models.PositiveIntegerField(null=True, blank=True, help_text="Total people that can work inside.")
    cooking_stations = models.PositiveIntegerField(default=1)
    dimensions_length_cm = models.PositiveIntegerField(null=True, blank=True)
    dimensions_width_cm = models.PositiveIntegerField(null=True, blank=True)
    ceiling_height_cm = models.PositiveIntegerField(null=True, blank=True)
    equipment = models.TextField(blank=True, help_text="Available equipment + appliances, one per line or comma-separated.")
    amenities = models.TextField(blank=True, help_text="Facilities + amenities.")
    safety_certifications = models.TextField(blank=True, help_text="Safety + hygiene certifications.")
    operating_hours = models.CharField(max_length=200, blank=True, help_text="e.g. Mon–Fri 8am–6pm.")
    hourly_price = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    daily_price = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    weekly_price = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    monthly_price = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    discount_percent = models.PositiveIntegerField(default=0, help_text="0–100.")
    additional_service_charge = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    security_deposit = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    booking_policy = models.TextField(blank=True)
    cancellation_policy = models.TextField(blank=True)
    is_published = models.BooleanField(default=False, db_index=True)
    is_unavailable = models.BooleanField(default=False, help_text="Temporarily mark unavailable.")
    is_verified = models.BooleanField(default=False)
    is_featured = models.BooleanField(default=False)
    is_suspended = models.BooleanField(default=False, db_index=True)
    is_reported = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ("-is_featured", "name")
        indexes = [
            models.Index(fields=["is_published", "is_suspended", "category"], name="kitchen_pub_cat_idx"),
            models.Index(fields=["location"], name="kitchen_location_idx"),
        ]

    def __str__(self):
        return self.name

    def get_absolute_url(self):
        return reverse("kitchen:detail", args=[self.pk])

    @property
    def is_available(self):
        return self.is_published and not self.is_unavailable and not self.is_suspended

    @property
    def review_stats(self):
        return KitchenReview.objects.filter(kitchen=self, is_visible=True).aggregate(avg=models.Avg("rating"), n=models.Count("id"))

    def clean_discount(self):
        return max(0, min(100, self.discount_percent or 0))


class KitchenMedia(models.Model):
    class Kind(models.TextChoices):
        PHOTO = "PHOTO", "Photograph"
        VIDEO = "VIDEO", "Video"

    kitchen = models.ForeignKey(KitchenSpace, on_delete=models.CASCADE, related_name="media")
    kind = models.CharField(max_length=10, choices=Kind.choices, default=Kind.PHOTO)
    title = models.CharField(max_length=160, blank=True)
    image = models.ImageField(upload_to="kitchen/photos/", blank=True, null=True)
    video = models.FileField(upload_to="kitchen/videos/", blank=True, null=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ("-created_at",)

    def __str__(self):
        return self.title or f"{self.kitchen} {self.kind}"


class KitchenBooking(models.Model):
    class Status(models.TextChoices):
        PENDING = "PENDING", "Pending"
        CONFIRMED = "CONFIRMED", "Confirmed"
        REJECTED = "REJECTED", "Declined"
        CANCELLED = "CANCELLED", "Cancelled"
        COMPLETED = "COMPLETED", "Completed"

    client = models.ForeignKey("kitchen.KitchenUser", on_delete=models.CASCADE, related_name="kitchen_bookings", db_index=True)
    kitchen = models.ForeignKey(KitchenSpace, on_delete=models.PROTECT, related_name="bookings", db_index=True)
    starts_at = models.DateTimeField(db_index=True)
    ends_at = models.DateTimeField()
    num_users = models.PositiveIntegerField(default=1)
    activities = models.TextField(blank=True, help_text="Intended kitchen activities.")
    requirements = models.TextField(blank=True, help_text="Special requirements.")
    contact_phone = models.CharField(max_length=30, blank=True)
    total_cost = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    discount_amount = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    discount_code = models.CharField(max_length=60, blank=True)
    security_deposit = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.PENDING, db_index=True)
    owner_response = models.TextField(blank=True)
    check_in_at = models.DateTimeField(null=True, blank=True)
    check_out_at = models.DateTimeField(null=True, blank=True)
    check_in_notes = models.TextField(blank=True)
    check_out_notes = models.TextField(blank=True)
    issue_report = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ("-created_at", "-id")
        indexes = [
            models.Index(fields=["kitchen", "starts_at", "ends_at"], name="kitchen_booking_window_idx"),
            models.Index(fields=["client", "status"], name="kitchen_client_status_idx"),
        ]

    def __str__(self):
        return f"{self.reference} — {self.kitchen.name}"

    @property
    def reference(self):
        return f"KB{self.pk:04d}"

    @property
    def duration_hours(self):
        return max(0.25, (self.ends_at - self.starts_at).total_seconds() / 3600)

    @property
    def is_open(self):
        return self.status in (self.Status.PENDING, self.Status.CONFIRMED)


class KitchenReview(models.Model):
    kitchen = models.ForeignKey(KitchenSpace, on_delete=models.CASCADE, related_name="reviews")
    client = models.ForeignKey("kitchen.KitchenUser", on_delete=models.CASCADE, related_name="kitchen_reviews")
    owner_reply = models.TextField(blank=True)
    booking = models.ForeignKey(KitchenBooking, on_delete=models.SET_NULL, null=True, blank=True, related_name="reviews")
    rating = models.PositiveSmallIntegerField(choices=[(i, str(i)) for i in range(1, 6)], db_index=True)
    comment = models.TextField()
    photo = models.ImageField(upload_to="kitchen/reviews/", blank=True, null=True)
    kitchen_cleanliness = models.PositiveSmallIntegerField(default=5, choices=[(i, str(i)) for i in range(1, 6)])
    equipment_quality = models.PositiveSmallIntegerField(default=5, choices=[(i, str(i)) for i in range(1, 6)])
    owner_professionalism = models.PositiveSmallIntegerField(default=5, choices=[(i, str(i)) for i in range(1, 6)])
    is_verified = models.BooleanField(default=False)
    is_visible = models.BooleanField(default=True, db_index=True)
    is_reported = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ("-created_at",)
        constraints = [models.UniqueConstraint(fields=["kitchen", "client"], name="one_review_per_client_kitchen")]

    def __str__(self):
        return f"{self.rating}/5 {self.kitchen} {self.client}"


class KitchenFavorite(models.Model):
    user = models.ForeignKey("kitchen.KitchenUser", on_delete=models.CASCADE, related_name="kitchen_favorites")
    kitchen = models.ForeignKey(KitchenSpace, on_delete=models.CASCADE, related_name="favorites")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["user", "kitchen"], name="unique_kitchen_favorite")]
        ordering = ("-created_at",)


class KitchenNotification(models.Model):
    user = models.ForeignKey("kitchen.KitchenUser", on_delete=models.CASCADE, related_name="notifications", db_index=True)
    message = models.CharField(max_length=240)
    link = models.CharField(max_length=200, blank=True)
    is_read = models.BooleanField(default=False, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ("-created_at", "-id")


class KitchenPasswordResetOTP(models.Model):
    user = models.ForeignKey("kitchen.KitchenUser", on_delete=models.CASCADE, related_name="password_reset_otps")
    email = models.EmailField()
    code_hash = models.CharField(max_length=128)
    expires_at = models.DateTimeField()
    attempts = models.PositiveIntegerField(default=0)
    used = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    MAX_ATTEMPTS = 5

    def is_expired(self):
        from django.utils import timezone
        return timezone.now() >= self.expires_at


from .food_models import *
