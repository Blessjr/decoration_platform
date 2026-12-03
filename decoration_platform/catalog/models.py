import re

from django.conf import settings
from django.db import models
from django.db.models import Avg, Count


class ServiceCategory(models.Model):
    name = models.CharField(max_length=100, unique=True)
    description = models.TextField(blank=True)

    class Meta:
        verbose_name_plural = "service categories"
        ordering = ("name",)

    def __str__(self):
        return self.name


class Service(models.Model):
    """A decoration package or service clients can book (any type: event, home, office, rental…)."""

    category = models.ForeignKey(ServiceCategory, on_delete=models.SET_NULL, null=True, blank=True,
                                 related_name="services")
    name = models.CharField(max_length=160)
    short_description = models.CharField(max_length=200, blank=True)
    description = models.TextField()
    cover_image = models.ImageField(upload_to="services/", blank=True, null=True)
    starting_price = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    duration_note = models.CharField(max_length=80, blank=True, help_text="e.g. '1 day setup'")
    is_active = models.BooleanField(default=True)
    is_featured = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ("-is_featured", "name")

    def __str__(self):
        return self.name

    @property
    def review_stats(self):
        from bookings.models import Review
        return Review.objects.filter(service=self, is_visible=True).aggregate(avg=Avg("rating"), n=Count("id"))


class PortfolioItem(models.Model):
    """Pictures, videos and 'snapshots' (behind-the-scenes shots of the owner at work) used as publicity."""

    class MediaType(models.TextChoices):
        IMAGE = "IMAGE", "Finished work (photo)"
        VIDEO = "VIDEO", "Video"
        SNAPSHOT = "SNAPSHOT", "Snapshot — behind the scenes / at work"

    title = models.CharField(max_length=160)
    description = models.TextField(blank=True)
    media_type = models.CharField(max_length=10, choices=MediaType.choices, default=MediaType.IMAGE)
    media_file = models.FileField(upload_to="portfolio/", blank=True, null=True,
                                  help_text="Upload a photo or a video file.")
    video_url = models.URLField(blank=True, help_text="Or paste a YouTube / Vimeo link instead of uploading.")
    thumbnail = models.ImageField(upload_to="portfolio/thumbs/", blank=True, null=True,
                                  help_text="Optional cover image for videos.")
    service = models.ForeignKey(Service, on_delete=models.SET_NULL, null=True, blank=True,
                                related_name="portfolio_items")
    is_published = models.BooleanField(default=True)
    is_featured = models.BooleanField(default=False)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                   related_name="portfolio_items")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ("-created_at",)

    def __str__(self):
        return self.title

    @property
    def is_video(self):
        return self.media_type == self.MediaType.VIDEO

    @property
    def embed_url(self):
        """Convert a YouTube/Vimeo link into an embeddable URL (else empty)."""
        url = self.video_url or ""
        m = re.search(r"(?:youtube\.com/watch\?v=|youtu\.be/|youtube\.com/embed/|youtube\.com/shorts/)([\w-]{6,})", url)
        if m:
            return f"https://www.youtube.com/embed/{m.group(1)}"
        m = re.search(r"vimeo\.com/(\d+)", url)
        if m:
            return f"https://player.vimeo.com/video/{m.group(1)}"
        return ""

    @property
    def cover_url(self):
        if self.thumbnail:
            return self.thumbnail.url
        if self.media_file and not self.is_video:
            return self.media_file.url
        return ""
