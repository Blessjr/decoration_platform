from django import forms
from django.contrib.auth.forms import UserCreationForm

from accounts.models import User


class StaffUserCreateForm(UserCreationForm):
    """Admin creates owner/admin/client accounts (public sign-up only creates clients)."""

    role = forms.ChoiceField(choices=User.Role.choices, initial=User.Role.OWNER)
    email = forms.EmailField()

    class Meta:
        model = User
        fields = ("username", "first_name", "last_name", "email", "phone", "role", "password1", "password2")

    def __init__(self, *args, can_make_admin=False, **kwargs):
        super().__init__(*args, **kwargs)
        if not can_make_admin:
            self.fields["role"].choices = [c for c in User.Role.choices if c[0] != User.Role.ADMIN]

    def save(self, commit=True):
        user = super().save(commit=False)
        user.role = self.cleaned_data["role"]
        if commit:
            user.save()
        return user
