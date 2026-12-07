from django import forms
from django.contrib.auth.forms import UserCreationForm
from django.contrib.auth.password_validation import validate_password
from django.utils.safestring import mark_safe

from core.images import optimize_image

from .models import User


class RegisterForm(UserCreationForm):
    """Public registration. Always creates CLIENT accounts."""

    email = forms.EmailField(
        required=True,
        label="Email address",
        widget=forms.EmailInput(attrs={"autocomplete": "email", "placeholder": "you@example.com"}),
    )
    first_name = forms.CharField(max_length=150, widget=forms.TextInput(attrs={"autocomplete": "given-name"}))
    last_name = forms.CharField(max_length=150, widget=forms.TextInput(attrs={"autocomplete": "family-name"}))
    phone = forms.CharField(
        max_length=30, required=False, label="Phone number",
        widget=forms.TextInput(attrs={"autocomplete": "tel", "inputmode": "tel", "placeholder": "+1 (555) 123-4567"}),
    )

    agree_terms = forms.BooleanField(
        required=True,
        label=mark_safe(
            'I agree to the <a href="/terms/" target="_blank" rel="noopener">Terms of Service</a> '
            'and <a href="/privacy/" target="_blank" rel="noopener">Privacy Policy</a>'
        ),
        error_messages={"required": "You must agree to the Terms and Privacy Policy to create an account."},
    )

    class Meta:
        model = User
        fields = ("username", "first_name", "last_name", "email", "phone", "password1", "password2")
        widgets = {"username": forms.TextInput(attrs={"autocomplete": "username"})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["password1"].widget.attrs["autocomplete"] = "new-password"
        self.fields["password2"].widget.attrs["autocomplete"] = "new-password"
        self.fields["username"].widget.attrs.setdefault("autocomplete", "username")

    def save(self, commit=True):
        user = super().save(commit=False)
        user.role = User.Role.CLIENT
        user.is_staff = False
        user.is_superuser = False
        if commit:
            user.save()
        return user


class ProfileForm(forms.ModelForm):
    class Meta:
        model = User
        fields = ("first_name", "last_name", "email", "phone", "avatar")

    def clean_avatar(self):
        f = self.cleaned_data.get("avatar")
        if f and hasattr(f, "size") and f.size > 3 * 1024 * 1024:
            raise forms.ValidationError("Profile picture must be under 3 MB.")
        return optimize_image(f, max_dimension=800)


class PasswordResetRequestForm(forms.Form):
    email = forms.EmailField(
        required=True,
        label="Email address",
        widget=forms.EmailInput(attrs={"autocomplete": "email", "placeholder": "you@example.com"}),
    )


class PasswordResetVerifyForm(forms.Form):
    code = forms.CharField(
        required=True, min_length=6, max_length=6, label="Recovery code (OTP)",
        widget=forms.TextInput(attrs={"autocomplete": "one-time-code", "inputmode": "numeric",
                                      "placeholder": "123456", "class": "otp-input"}),
    )
    new_password1 = forms.CharField(
        required=True, label="New password",
        widget=forms.PasswordInput(attrs={"autocomplete": "new-password"}),
    )
    new_password2 = forms.CharField(
        required=True, label="Confirm new password",
        widget=forms.PasswordInput(attrs={"autocomplete": "new-password"}),
    )

    def clean_code(self):
        return (self.cleaned_data.get("code") or "").strip()

    def clean(self):
        cleaned = super().clean()
        p1 = cleaned.get("new_password1")
        p2 = cleaned.get("new_password2")
        if p1 and p2 and p1 != p2:
            self.add_error("new_password2", "The two passwords don't match.")
        if p1:
            try:
                validate_password(p1)
            except Exception as e:  # noqa: BLE001 - surface validator messages
                for msg in getattr(e, "messages", [str(e)]):
                    self.add_error("new_password1", msg)
        return cleaned
