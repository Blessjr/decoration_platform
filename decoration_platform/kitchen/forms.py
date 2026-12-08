from django import forms
from django.contrib.auth.forms import UserCreationForm
from django.contrib.auth.password_validation import validate_password


class KitchenRegisterForm(UserCreationForm):
    email = forms.EmailField(required=True, widget=forms.EmailInput(attrs={"autocomplete": "email"}))
    first_name = forms.CharField(required=True, max_length=150, widget=forms.TextInput(attrs={"autocomplete": "given-name"}))
    last_name = forms.CharField(required=True, max_length=150, widget=forms.TextInput(attrs={"autocomplete": "family-name"}))
    phone = forms.CharField(required=False, max_length=30, widget=forms.TextInput(attrs={"autocomplete": "tel", "inputmode": "tel"}))
    registration_role = forms.ChoiceField(required=True, label="Account type", choices=[("CLIENT", "Customer"), ("OWNER", "Kitchen owner / professional cook")], initial="CLIENT")
    agree_terms = forms.BooleanField(required=True, label="I agree to kitchen ordering terms, cancellation, delivery + privacy policies")

    class Meta:
        from accounts.models import User as KitchenUser
        model = KitchenUser
        fields = ("username", "first_name", "last_name", "email", "phone", "password1", "password2")
        widgets = {"username": forms.TextInput(attrs={"autocomplete": "username"})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["password1"].widget.attrs["autocomplete"] = "new-password"
        self.fields["password2"].widget.attrs["autocomplete"] = "new-password"
        self.fields["password1"].label = "Password"
        self.fields["password2"].label = "Confirm password"

    def save(self, commit=True):
        user = super().save(commit=False)
        user.role = "CLIENT"
        user.is_staff = False
        user.is_superuser = False
        if commit:
            user.save()
        return user


class KitchenLoginForm(forms.Form):
    username = forms.CharField(required=True, label="Username or email", widget=forms.TextInput(attrs={"autocomplete": "username", "autofocus": True}))
    password = forms.CharField(required=True, label="Password", widget=forms.PasswordInput(attrs={"autocomplete": "current-password"}))


class KitchenChangePasswordForm(forms.Form):
    current_password = forms.CharField(required=True, label="Current password", widget=forms.PasswordInput(attrs={"autocomplete": "current-password"}))
    new_password1 = forms.CharField(required=True, label="New password", widget=forms.PasswordInput(attrs={"autocomplete": "new-password"}))
    new_password2 = forms.CharField(required=True, label="Confirm new password", widget=forms.PasswordInput(attrs={"autocomplete": "new-password"}))

    def __init__(self, *args, user=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.user = user

    def clean_current_password(self):
        pw = self.cleaned_data.get("current_password", "")
        if self.user and not self.user.check_password(pw):
            raise forms.ValidationError("Current password is incorrect.")
        return pw

    def clean(self):
        cleaned = super().clean()
        p1 = cleaned.get("new_password1")
        p2 = cleaned.get("new_password2")
        if p1 and p2 and p1 != p2:
            self.add_error("new_password2", "The two passwords don't match.")
        if p1:
            try:
                validate_password(p1, user=self.user)
            except forms.ValidationError as e:
                for message in getattr(e, "messages", [str(e)]):
                    self.add_error("new_password1", message)
        return cleaned


class KitchenPasswordResetRequestForm(forms.Form):
    email = forms.EmailField(required=True, widget=forms.EmailInput(attrs={"autocomplete": "email"}))


class KitchenPasswordResetVerifyForm(forms.Form):
    code = forms.CharField(required=True, min_length=6, max_length=6, label="Six-digit recovery code", widget=forms.TextInput(attrs={"autocomplete": "one-time-code", "inputmode": "numeric", "maxlength": 6, "minlength": 6, "pattern": "[0-9]{6}"}))
    new_password1 = forms.CharField(required=True, label="New password", widget=forms.PasswordInput(attrs={"autocomplete": "new-password"}))
    new_password2 = forms.CharField(required=True, label="Confirm new password", widget=forms.PasswordInput(attrs={"autocomplete": "new-password"}))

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
            except forms.ValidationError as e:
                for message in getattr(e, "messages", [str(e)]):
                    self.add_error("new_password1", message)
        return cleaned
