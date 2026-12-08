from django import forms
from django.utils import timezone

from .food_models import DeliveryZone, FoodCategory, FoodItem, FoodReview, SavedAddress


class FoodCheckoutForm(forms.Form):
    customer_name = forms.CharField(max_length=180, required=True, widget=forms.TextInput(attrs={"autocomplete": "name"}))
    customer_email = forms.EmailField(required=False, widget=forms.EmailInput(attrs={"autocomplete": "email"}))
    customer_phone = forms.CharField(max_length=30, required=False, widget=forms.TextInput(attrs={"autocomplete": "tel", "inputmode": "tel"}))
    order_type = forms.ChoiceField(choices=[("DELIVERY", "Delivery"), ("PICKUP", "Collection / pickup")], initial="DELIVERY")
    payment_method = forms.ChoiceField(choices=[("CASH_ON_DELIVERY", "Cash on delivery"), ("PAY_ON_PICKUP", "Payment on pickup")])
    delivery_zone = forms.IntegerField(required=False)
    address_line1 = forms.CharField(max_length=255, required=False, widget=forms.TextInput(attrs={"autocomplete": "address-line1"}))
    address_line2 = forms.CharField(max_length=255, required=False, widget=forms.TextInput(attrs={"autocomplete": "address-line2"}))
    city = forms.CharField(max_length=120, required=False, widget=forms.TextInput(attrs={"autocomplete": "address-level2"}))
    state = forms.CharField(max_length=120, required=False, widget=forms.TextInput(attrs={"autocomplete": "address-level1"}))
    postal_code = forms.CharField(max_length=30, required=False, widget=forms.TextInput(attrs={"autocomplete": "postal-code"}))
    country = forms.CharField(max_length=120, required=False, widget=forms.TextInput(attrs={"autocomplete": "country-name"}))
    delivery_instructions = forms.CharField(required=False, widget=forms.Textarea(attrs={"rows": 3}))
    delivery_speed = forms.CharField(max_length=40, required=False, initial="standard")
    scheduled_for = forms.DateTimeField(required=False, widget=forms.DateTimeInput(attrs={"type": "datetime-local"}))
    discount_code = forms.CharField(max_length=60, required=False)
    saved_address = forms.ModelChoiceField(queryset=SavedAddress.objects.none(), required=False, label="Saved delivery address")
    save_address = forms.BooleanField(required=False, label="Save this delivery address")
    accept_terms = forms.BooleanField(required=True, label="I agree to the ordering terms, cancellation + delivery policies")

    def clean_scheduled_for(self):
        value = self.cleaned_data.get("scheduled_for")
        if value and value < timezone.now().replace(second=0, microsecond=0):
            raise forms.ValidationError("Choose a future order time.")
        if value and timezone.is_naive(value):
            value = timezone.make_aware(value)
        return value

    def clean(self):
        cleaned = super().clean()
        if cleaned.get("order_type") == "DELIVERY":
            if not cleaned.get("address_line1") and not cleaned.get("saved_address"):
                self.add_error("address_line1", "Enter a delivery address or choose a saved address.")
            if not cleaned.get("delivery_zone"):
                self.add_error("delivery_zone", "Select an available delivery zone.")
        if cleaned.get("order_type") == "PICKUP" and cleaned.get("payment_method") != "PAY_ON_PICKUP":
            cleaned["payment_method"] = "PAY_ON_PICKUP"
        return cleaned


class FoodMealForm(forms.ModelForm):
    class Meta:
        model = FoodItem
        fields = [
            "name", "category", "short_description", "description", "ingredients", "allergens",
            "dietary_preferences", "price", "promotional_price", "image", "preparation_minutes",
            "portion_size", "spice_levels", "is_available", "is_sold_out", "is_featured",
            "is_best_selling", "is_chef_special", "scheduled_days", "extras",
        ]
        widgets = {
            "description": forms.Textarea(attrs={"rows": 4}),
            "ingredients": forms.Textarea(attrs={"rows": 3}),
            "allergens": forms.Textarea(attrs={"rows": 3}),
            "short_description": forms.Textarea(attrs={"rows": 2}),
            "scheduled_days": forms.TextInput(attrs={"placeholder": "Monday,Wednesday,Friday"}),
            "spice_levels": forms.TextInput(attrs={"placeholder": "mild,medium,hot"}),
            "dietary_preferences": forms.TextInput(attrs={"placeholder": "vegetarian,vegan,halal,gluten-free"}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["category"].queryset = FoodCategory.objects.filter(is_active=True)
        self.fields["extras"].queryset = self.fields["extras"].queryset.filter(is_available=True)
        self.fields["price"].widget.attrs.update({"min": "0", "step": "0.01"})
        self.fields["promotional_price"].widget.attrs.update({"min": "0", "step": "0.01"})

    def clean(self):
        cleaned = super().clean()
        price = cleaned.get("price")
        promotional = cleaned.get("promotional_price")
        if price is not None and promotional is not None and promotional >= price:
            self.add_error("promotional_price", "Promotional price must be lower than regular price.")
        return cleaned


class FoodCategoryForm(forms.ModelForm):
    class Meta:
        model = FoodCategory
        fields = ["name", "description", "image", "is_active", "ordering"]
        widgets = {"description": forms.Textarea(attrs={"rows": 3})}


class FoodReviewForm(forms.Form):
    rating = forms.IntegerField(min_value=1, max_value=5, widget=forms.NumberInput(attrs={"min": 1, "max": 5}))
    comment = forms.CharField(required=False, widget=forms.Textarea(attrs={"rows": 4, "maxlength": 2000}))
    photo = forms.ImageField(required=False)
    delivery_rating = forms.IntegerField(required=False, min_value=1, max_value=5, widget=forms.NumberInput(attrs={"min": 1, "max": 5}))


class FoodContactForm(forms.Form):
    name = forms.CharField(max_length=180)
    email = forms.EmailField()
    phone = forms.CharField(max_length=30, required=False)
    order_number = forms.CharField(max_length=32, required=False)
    kind = forms.ChoiceField(choices=[("SUPPORT", "Customer support"), ("MISSING_ITEM", "Missing items"), ("INCORRECT_ORDER", "Incorrect order"), ("DELIVERY", "Delivery problem"), ("COMPLAINT", "Complaint"), ("OTHER", "Other")])
    subject = forms.CharField(max_length=200)
    message = forms.CharField(widget=forms.Textarea(attrs={"rows": 5}))


class DeliveryZoneForm(forms.ModelForm):
    class Meta:
        model = DeliveryZone
        fields = ["name", "description", "coverage_area", "fee", "minimum_order", "free_delivery_threshold", "is_active"]
        widgets = {"description": forms.Textarea(attrs={"rows": 3}), "coverage_area": forms.Textarea(attrs={"rows": 3})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in ("fee", "minimum_order", "free_delivery_threshold"):
            self.fields[field].widget.attrs.update({"min": "0", "step": "0.01"})