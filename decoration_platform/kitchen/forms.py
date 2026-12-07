from django import forms
from django.utils import timezone

from .models import KitchenBooking, KitchenMedia, KitchenReview, KitchenSpace


class KitchenSpaceForm(forms.ModelForm):
    class Meta:
        model = KitchenSpace
        fields = [
            "name", "category", "short_description", "description", "location", "city", "state", "postal_code",
            "capacity", "cooking_stations", "dimensions_length_cm", "dimensions_width_cm", "ceiling_height_cm",
            "equipment", "amenities", "safety_certifications", "operating_hours", "hourly_price", "daily_price",
            "weekly_price", "monthly_price", "discount_percent", "additional_service_charge", "security_deposit",
            "booking_policy", "cancellation_policy", "is_published", "is_unavailable",
        ]
        widgets = {
            "description": forms.Textarea(attrs={"rows": 5}),
            "equipment": forms.Textarea(attrs={"rows": 3}),
            "amenities": forms.Textarea(attrs={"rows": 3}),
            "safety_certifications": forms.Textarea(attrs={"rows": 3}),
            "booking_policy": forms.Textarea(attrs={"rows": 3}),
            "cancellation_policy": forms.Textarea(attrs={"rows": 3}),
        }

    def clean_discount_percent(self):
        value = self.cleaned_data.get("discount_percent") or 0
        if value > 100:
            raise forms.ValidationError("Discount cannot exceed 100%.")
        return value


class KitchenMediaForm(forms.ModelForm):
    class Meta:
        model = KitchenMedia
        fields = ["kind", "title", "image", "video"]


class KitchenBookingForm(forms.Form):
    starts_at = forms.DateTimeField(
        label="Start", required=True,
        widget=forms.DateTimeInput(attrs={"type": "datetime-local"}),
    )
    ends_at = forms.DateTimeField(
        label="End", required=True,
        widget=forms.DateTimeInput(attrs={"type": "datetime-local"}),
    )
    num_users = forms.IntegerField(label="Number of users", min_value=1, initial=1)
    activities = forms.CharField(label="Intended kitchen activities", required=False, widget=forms.Textarea(attrs={"rows": 3}))
    requirements = forms.CharField(label="Special requirements", required=False, widget=forms.Textarea(attrs={"rows": 3}))
    contact_phone = forms.CharField(label="Contact phone", required=False, widget=forms.TextInput(attrs={"autocomplete": "tel", "inputmode": "tel"}))
    discount_code = forms.CharField(label="Discount code", required=False, max_length=60)

    def clean_starts_at(self):
        value = self.cleaned_data["starts_at"]
        if value < timezone.now().replace(second=0, microsecond=0):
            raise forms.ValidationError("Choose a future start time.")
        if timezone.is_naive(value):
            value = timezone.make_aware(value)
        return value

    def clean(self):
        cleaned = super().clean()
        start = cleaned.get("starts_at")
        end = cleaned.get("ends_at")
        if start and end:
            if timezone.is_naive(end):
                end = timezone.make_aware(end)
                cleaned["ends_at"] = end
            if end <= start:
                self.add_error("ends_at", "End must be after start.")
        return cleaned


class KitchenReviewForm(forms.ModelForm):
    class Meta:
        model = KitchenReview
        fields = ["rating", "comment", "kitchen_cleanliness", "equipment_quality", "owner_professionalism", "photo"]
        widgets = {"comment": forms.Textarea(attrs={"rows": 4}), "rating": forms.RadioSelect}
        labels = {"owner_professionalism": "Owner professionalism"}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["kitchen_cleanliness"].widget.attrs.update({"min": 1, "max": 5})
        self.fields["equipment_quality"].widget.attrs.update({"min": 1, "max": 5})
        self.fields["owner_professionalism"].widget.attrs.update({"min": 1, "max": 5})
