from django import forms
from django.contrib.auth.forms import PasswordResetForm, UserCreationForm
from django.contrib.auth.password_validation import validate_password
from django.utils.safestring import mark_safe

from core.images import optimize_image

from .models import User
from .recovery import normalize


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

    def clean_email(self):
        email = (self.cleaned_data.get("email") or "").strip()
        if email and User.objects.filter(email__iexact=email).exists():
            raise forms.ValidationError(
                "An account with this email address already exists. Sign in or reset its password."
            )
        return email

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


class StyledPasswordResetForm(PasswordResetForm):
    """Same enumeration-safe behaviour as Django's form, with our widget attrs."""

    email = forms.EmailField(
        max_length=254,
        label="Email address",
        widget=forms.EmailInput(attrs={"autocomplete": "email", "placeholder": "you@example.com"}),
    )


class TwoFactorForm(forms.Form):
    code = forms.CharField(
        max_length=8,
        label="Authentication code",
        widget=forms.TextInput(
            attrs={
                "inputmode": "numeric",
                "autocomplete": "one-time-code",
                "autocapitalize": "off",
                "spellcheck": "false",
                "placeholder": "123456",
            }
        ),
    )

    def clean_code(self):
        code = self.cleaned_data["code"].strip().replace(" ", "").replace("-", "")
        if not code.isdigit() or len(code) != 6:
            raise forms.ValidationError("Enter the 6-digit code from your authenticator app.")
        return code


class TwoFactorDisableForm(forms.Form):
    password = forms.CharField(
        label="Current password",
        widget=forms.PasswordInput(attrs={"autocomplete": "current-password"}),
    )
    code = forms.CharField(
        max_length=8,
        label="Authentication code",
        widget=forms.TextInput(
            attrs={"inputmode": "numeric", "autocomplete": "one-time-code", "placeholder": "123456"}
        ),
    )

    def clean_code(self):
        code = self.cleaned_data["code"].strip().replace(" ", "").replace("-", "")
        if not code.isdigit() or len(code) != 6:
            raise forms.ValidationError("Enter the 6-digit code from your authenticator app.")
        return code


class RecoveryCodeForm(forms.Form):
    """Second-factor fallback: one of the single-use codes issued at enrolment."""

    recovery_code = forms.CharField(
        max_length=20,
        label="Recovery code",
        widget=forms.TextInput(
            attrs={
                "autocomplete": "off",
                "autocapitalize": "characters",
                "spellcheck": "false",
                "placeholder": "ABCDE-23456",
            }
        ),
    )

    def clean_recovery_code(self):
        code = normalize(self.cleaned_data["recovery_code"])
        if len(code) != 10:
            raise forms.ValidationError("Recovery codes are 10 letters and digits, like ABCDE-23456.")
        return code


class RecoveryRegenerateForm(forms.Form):
    """Replacing the code set needs the current password, not a 2FA code, so a
    user who lost their device can still recover while signed in."""

    password = forms.CharField(
        label="Current password",
        widget=forms.PasswordInput(attrs={"autocomplete": "current-password"}),
    )


class DeleteAccountForm(forms.Form):
    password = forms.CharField(
        label="Current password",
        widget=forms.PasswordInput(attrs={"autocomplete": "current-password"}),
    )
    confirm = forms.BooleanField(
        label="I understand that my profile, photo, messages and reviews will be removed and cannot be restored.",
        error_messages={"required": "Tick the box to confirm you understand what deletion does."},
    )


class ProfileForm(forms.ModelForm):
    class Meta:
        model = User
        fields = ("first_name", "last_name", "email", "phone", "avatar")

    def clean_email(self):
        email = (self.cleaned_data.get("email") or "").strip()
        if email and (
            User.objects.filter(email__iexact=email).exclude(pk=self.instance.pk).exists()
        ):
            raise forms.ValidationError("Another account already uses this email address.")
        return email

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
