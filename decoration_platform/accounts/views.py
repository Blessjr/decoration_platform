from django.contrib import messages
from django.contrib.auth import login
from django.contrib.auth.decorators import login_required
from django.shortcuts import redirect, render

from .forms import ProfileForm, RegisterForm


def register_view(request):
    if request.user.is_authenticated:
        return redirect("accounts:dashboard")
    form = RegisterForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        user = form.save()
        login(request, user)
        messages.success(request, "Welcome! Your account has been created.")
        return redirect("accounts:dashboard")
    return render(request, "accounts/register.html", {"form": form})


@login_required
def dashboard_redirect(request):
    """Send each role to its own dashboard."""
    return redirect(request.user.dashboard_url_name)


@login_required
def profile(request):
    form = ProfileForm(request.POST or None, request.FILES or None, instance=request.user)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Profile updated.")
        return redirect("accounts:profile")
    role = request.user.effective_role.lower()
    base = {"client": "client_portal/base.html", "owner": "owner_portal/base.html",
            "admin": "admin_portal/base.html"}[role]
    return render(request, "accounts/profile.html", {"form": form, "base_template": base, "active": "profile"})
