"""Forms for the owner portal: services, portfolio, branding and booking replies."""

import re
from pathlib import Path

from django import forms
from django.conf import settings
from PIL import Image

from bookings.models import Review
from catalog.models import PortfolioItem, Service, ServiceCategory
from core.images import optimize_image
from core.models import SiteSettings

IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".gif"}
VIDEO_EXTS = {".mp4", ".webm", ".mov", ".m4v"}
HEX_COLOR_RE = re.compile(r"#[0-9a-fA-F]{6}")
BYTES_PER_MB = 1024 * 1024


# --------------------------------------------------------------------------- #
# Upload helpers
# --------------------------------------------------------------------------- #
def _exceeds_mb(uploaded_file, limit_mb: int) -> bool: # type: ignore
    """Return True if the file is larger than ``limit_mb`` megabytes."""
    return uploaded_file.size > limit_mb * BYTES_PER_MB # type: ignore


def _file_extension(uploaded_file) -> str: # type: ignore
    """Return the file's lower-cased extension, including the dot (e.g. ".png")."""
    return Path(uploaded_file.name).suffix.lower() # type: ignore


def _is_valid_image(uploaded_file) -> bool: # type: ignore
    """Confirm the bytes really are an image that Pillow can parse."""
    try:
        Image.open(uploaded_file).verify() # type: ignore
        uploaded_file.seek(0) # type: ignore
    except Exception:  # noqa: BLE001 - Pillow raises many different exception types
        return False
    return True


def _looks_like_video(uploaded_file) -> bool: # type: ignore
    """Check the container signature, not just the extension."""
    try:
        uploaded_file.seek(0) # type: ignore
        head = uploaded_file.read(16) # type: ignore
        uploaded_file.seek(0) # type: ignore
    except Exception:  # noqa: BLE001
        return False
    if len(head) < 12:
        return False
    if head[4:8] == b"ftyp":  # MP4 / MOV / M4V
        return True
    return head.startswith(b"\x1a\x45\xdf\xa3")  # WebM / Matroska


def check_image_size(uploaded_file): # type: ignore
    """Reject images larger than ``settings.MAX_IMAGE_UPLOAD_MB``.

    Returns the file unchanged so it can be used directly as the return value
    of a ``clean_<field>`` method.
    """
    if (
        uploaded_file
        and hasattr(uploaded_file, "size") # type: ignore
        and _exceeds_mb(uploaded_file, settings.MAX_IMAGE_UPLOAD_MB) # type: ignore
    ):
        raise forms.ValidationError(
            f"Image must be under {settings.MAX_IMAGE_UPLOAD_MB} MB."
        )
    return uploaded_file # type: ignore

# --------------------------------------------------------------------------- #
# Catalog forms
# --------------------------------------------------------------------------- #
class ServiceForm(forms.ModelForm): # type: ignore
    """Create or edit a service."""

    class Meta:
        model = Service
        fields = (
            "name",
            "category",
            "short_description",
            "description",
            "cover_image",
            "starting_price",
            "duration_note",
            "is_active",
            "is_featured",
        )
        widgets = {"description": forms.Textarea(attrs={"rows": 5})}

    def clean_cover_image(self):
        cover = check_image_size(self.cleaned_data.get("cover_image"))
        return optimize_image(cover, max_dimension=2400)


class CategoryForm(forms.ModelForm): # type: ignore
    """Quick "add a category" form shown on the services page."""

    class Meta:
        model = ServiceCategory
        fields = ("name", "description")
        widgets: dict[str, forms.Widget] = {
            "description": forms.TextInput(
                attrs={"placeholder": "Optional short description"}
            )
        }


class PortfolioForm(forms.ModelForm): # type: ignore
    """Create or edit a portfolio item (photo or video).

    A photo needs an image file. A video needs a video file or a YouTube/Vimeo
    link. When editing, the file already stored on the item counts as present.
    """

    class Meta:
        model = PortfolioItem
        fields = (
            "title",
            "media_type",
            "media_file",
            "video_url",
            "thumbnail",
            "service",
            "description",
            "is_published",
            "is_featured",
        )
        widgets = {"description": forms.Textarea(attrs={"rows": 3})}

    def clean(self):
        cleaned_data = super().clean()
        media_type = cleaned_data.get("media_type")
        upload = cleaned_data.get("media_file")
        video_url = cleaned_data.get("video_url")
        has_existing_file = bool(self.instance.pk and self.instance.media_file) # type: ignore

        if media_type == PortfolioItem.MediaType.VIDEO:
            self._validate_video(upload, video_url, has_existing_file) # type: ignore
        else:
            cleaned_data["media_file"] = self._validate_photo(upload, has_existing_file) # type: ignore
        return cleaned_data

    def clean_thumbnail(self):
        thumbnail = self.cleaned_data.get("thumbnail")
        if thumbnail and _exceeds_mb(thumbnail, settings.MAX_IMAGE_UPLOAD_MB): # type: ignore
            raise forms.ValidationError(
                f"Thumbnail must be under {settings.MAX_IMAGE_UPLOAD_MB} MB."
            )
        return optimize_image(thumbnail, max_dimension=1200) if thumbnail else thumbnail

    def _validate_video(self, upload, video_url, has_existing_file) -> None: # type: ignore
        if not upload and not video_url and not has_existing_file:
            raise forms.ValidationError(
                "For a video, upload a video file or paste a YouTube/Vimeo link."
            )
        if not (upload and hasattr(upload, "name")): # type: ignore
            return

        if _file_extension(upload) not in VIDEO_EXTS: # type: ignore
            self.add_error(
                "media_file", "Unsupported video type. Use MP4, WebM or MOV."
            )
        elif _exceeds_mb(upload, settings.MAX_VIDEO_UPLOAD_MB): # type: ignore
            self.add_error(
                "media_file",
                f"Video must be under {settings.MAX_VIDEO_UPLOAD_MB} MB. "
                "For longer videos paste a YouTube link instead.",
            )
        elif not _looks_like_video(upload): # type: ignore
            self.add_error(
                "media_file", "That file is not a valid MP4, WebM or MOV video."
            )

    def _validate_photo(self, upload: object | None, has_existing_file: bool):
        if not upload and not has_existing_file:
            raise forms.ValidationError("Please upload a photo.")
        if not (upload and hasattr(upload, "name") and hasattr(upload, "size")):
            return upload

        if _file_extension(upload) not in IMAGE_EXTS: # type: ignore
            self.add_error(
                "media_file", "Unsupported image type. Use JPG, PNG, WebP or GIF."
            )
            return upload
        if _exceeds_mb(upload, settings.MAX_IMAGE_UPLOAD_MB): # type: ignore
            self.add_error(
                "media_file",
                f"Photo must be under {settings.MAX_IMAGE_UPLOAD_MB} MB.",
            )
            return upload
        if not _is_valid_image(upload): # type: ignore
            self.add_error("media_file", "That file is not a valid image.")
            return upload
        return optimize_image(upload, max_dimension=2400)


# --------------------------------------------------------------------------- #
# Website settings
# --------------------------------------------------------------------------- #
class BrandingForm(forms.ModelForm): # type: ignore
    """Website name, images, accent color, contact details and chatbot settings."""

    class Meta:
        model = SiteSettings
        fields = (
            "site_name",
            "tagline",
            "logo",
            "favicon",
            "hero_image",
            "brand_color",
            "about_text",
            "contact_email",
            "contact_phone",
            "whatsapp",
            "address",
            "facebook_url",
            "instagram_url",
            "tiktok_url",
            "chatbot_enabled",
            "chatbot_welcome",
        )
        widgets = { # type: ignore
            "brand_color": forms.TextInput(attrs={"type": "color"}),
            "about_text": forms.Textarea(attrs={"rows": 4}),
        }

    def clean_brand_color(self) -> str:
        # The color is injected into the site's CSS, so only a strict
        # "#rrggbb" value may pass.
        color = (self.cleaned_data.get("brand_color") or "").strip()
        if not HEX_COLOR_RE.fullmatch(color):
            raise forms.ValidationError("Use a hex color like #b5835a.")
        return color

    def clean_site_name(self) -> str:
        name = self.cleaned_data["site_name"].strip()
        if not name:
            raise forms.ValidationError("The website needs a name.")
        return name

    def clean_logo(self):
        logo = check_image_size(self.cleaned_data.get("logo"))
        return optimize_image(logo, max_dimension=1200)

    def clean_favicon(self):
        favicon = check_image_size(self.cleaned_data.get("favicon"))
        return optimize_image(favicon, max_dimension=256)

    def clean_hero_image(self):
        hero = check_image_size(self.cleaned_data.get("hero_image"))
        return optimize_image(hero, max_dimension=2400)


# --------------------------------------------------------------------------- #
# Bookings and reviews
# --------------------------------------------------------------------------- #
class DecisionForm(forms.Form):
    """The owner's answer to a booking request (accept or decline)."""

    message = forms.CharField(
        required=False,
        widget=forms.Textarea(
            attrs={
                "rows": 3,
                "placeholder": (
                    "Message to the client (optional): availability, next steps, "
                    "reason for declining…"
                ),
            }
        ),
    )
    quoted_price = forms.DecimalField(
        required=False,
        min_value=0,
        max_digits=12,
        decimal_places=2,
        label=f"Quoted price ({settings.CURRENCY_CODE})",
    )


class ReplyForm(forms.ModelForm): # type: ignore
    """The owner's public reply to a review."""

    class Meta:
        model = Review
        fields = ("owner_reply",)
        widgets = {
            "owner_reply": forms.Textarea(
                attrs={"rows": 2, "placeholder": "Write a public reply…"}
            )
        }
        # The field is rendered next to the review, so no visible label is needed.
        labels = {"owner_reply": ""}