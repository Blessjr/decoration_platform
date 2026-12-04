import uuid

from django import forms
from django.conf import settings
from django.utils import timezone

from bookings.models import Booking, Review


class BookingForm(forms.ModelForm):
    # Hidden, client-generated; makes retried submits idempotent.
    idempotency_key = forms.UUIDField(required=False, widget=forms.HiddenInput)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if not self.is_bound and not self.initial.get("idempotency_key"):
            self.initial["idempotency_key"] = uuid.uuid4()
        # The widget placeholder already lists the examples; don't print them twice.
        self.fields["event_type"].help_text = ""

    class Meta:
        model = Booking
        fields = ("event_date", "event_time", "event_type", "event_location", "guest_count", "budget",
                  "contact_phone", "details")
        widgets = {
            "event_date": forms.DateInput(attrs={"type": "date"}),
            "event_time": forms.TimeInput(attrs={"type": "time"}),
            "details": forms.Textarea(attrs={"rows": 4, "placeholder": "Colors, theme, ideas, number of tables…"}),
            "event_type": forms.TextInput(attrs={"placeholder": "Wedding, birthday, home, office, corporate, seasonal…"}),
            "contact_phone": forms.TextInput(attrs={"autocomplete": "tel", "inputmode": "tel"}),
            "event_location": forms.TextInput(attrs={"autocomplete": "street-address"}),
        }
        labels = {"budget": f"Your budget ({settings.CURRENCY_CODE}, optional)", "contact_phone": "Phone / WhatsApp", "event_type": "Type of decoration", "event_location": "Location", "event_date": "Date", "event_time": "Time", "guest_count": "Guests (optional)", "details": "Details / notes"}

    def clean_event_date(self):
        d = self.cleaned_data["event_date"]
        if d < timezone.localdate():
            raise forms.ValidationError("Choose today or a future date.")
        return d

    def clean_guest_count(self):
        n = self.cleaned_data.get("guest_count")
        if n is not None and n > 100000:
            raise forms.ValidationError("Please enter a realistic number.")
        return n


class ReviewForm(forms.ModelForm):
    rating = forms.TypedChoiceField(choices=[(i, f"{i} out of 5") for i in range(5, 0, -1)], coerce=int,
                                    widget=forms.RadioSelect)

    class Meta:
        model = Review
        fields = ("rating", "comment")
        widgets = {"comment": forms.Textarea(attrs={"rows": 4, "placeholder": "Tell others about your experience…"})}

    def clean_comment(self):
        c = self.cleaned_data["comment"].strip()
        if len(c) < 5:
            raise forms.ValidationError("Please write at least a few words.")
        return c
