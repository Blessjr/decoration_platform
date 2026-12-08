from datetime import timedelta
import logging
from django.conf import settings
from django.contrib import messages
from django.contrib.auth import login
from django.contrib.auth.decorators import login_required
from django.contrib.auth.views import LoginView
from django.core.mail import send_mail
from django.shortcuts import redirect, render
from django.utils import timezone

from core.models import SiteSettings

from .forms import (PasswordResetRequestForm, PasswordResetVerifyForm, ProfileForm, RegisterForm)
from .models import PasswordResetOTP, User

logger = logging.getLogger(__name__)


class BrandedLoginView(LoginView):
    """LoginView replaces `site` with django.contrib.sites' shim; keep our branding."""

    template_name = "accounts/login.html"
    redirect_authenticated_user = True

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["site"] = SiteSettings.load()
        return context


def register_view(request):
    if request.user.is_authenticated:
        return redirect("accounts:dashboard")
    form = RegisterForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        user = form.save()
        from kitchen.sync import sync_to_kitchen
        sync_to_kitchen(user, source="decoration")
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
        user = form.save()
        from kitchen.sync import sync_to_kitchen
        sync_to_kitchen(user, source="decoration")
        messages.success(request, "Profile updated.")
        return redirect("accounts:profile")
    role = request.user.effective_role.lower()
    base = {"client": "client_portal/base.html", "owner": "owner_portal/base.html",
            "admin": "admin_portal/base.html"}[role]
    return render(request, "accounts/profile.html", {"form": form, "base_template": base, "active": "profile"})


# ── OTP password recovery (forgot password) ─────────────────────────────
OTP_TTL_MINUTES = 15


def password_reset_request(request):
    """Step 1: enter email; send a one-time recovery code to that address."""
    form = PasswordResetRequestForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        email = form.cleaned_data["email"].strip().lower()
        _send_otp(request, email)
        request.session["password_reset_email"] = email
        # Generic response: never reveal whether the email is registered.
        return redirect("accounts:password_reset_verify")
    return render(request, "accounts/password_reset_request.html", {"form": form})


def _send_otp(request, email):
    """Create + email a 6-digit OTP. Never raises; never reveals account existence."""
    import hashlib
    import secrets

    user = User.objects.filter(email__iexact=email, is_active=True).first()
    if user is None:
        return
    code = f"{secrets.randbelow(1_000_000):06d}"
    PasswordResetOTP.objects.filter(user=user, used=False).delete()
    PasswordResetOTP.objects.create(
        user=user, email=email.lower(),
        code_hash=hashlib.sha256(code.encode()).hexdigest(),
        expires_at=timezone.now() + timedelta(minutes=OTP_TTL_MINUTES),
    )
    try:
        send_mail(
            subject=f"Password recovery code for {SiteSettings.load().site_name}",
            message=(
                f"Your password recovery code is: {code}\n\n"
                f"It expires in {OTP_TTL_MINUTES} minutes. If you did not request this, ignore this email."
            ),
            from_email=None, recipient_list=[user.email], fail_silently=False,
        )
    except Exception:  # noqa: BLE001 - email must not break the flow
        logger.exception("Failed to send password reset OTP email")


def password_reset_verify(request):
    """Step 2: enter OTP + new password; reset it."""
    import hashlib

    email = request.session.get("password_reset_email", "")
    form = PasswordResetVerifyForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        code = form.cleaned_data["code"]
        user = User.objects.filter(email__iexact=email, is_active=True).first()
        otp = None
        if user is not None:
            otp = PasswordResetOTP.objects.filter(user=user, used=False).order_by("-created_at").first()
        ok = bool(otp) and not otp.is_expired() and otp.attempts < PasswordResetOTP.MAX_ATTEMPTS \
            and hashlib.sha256(code.encode()).hexdigest() == otp.code_hash
        if not ok:
            if otp is not None:
                PasswordResetOTP.objects.filter(pk=otp.pk).update(attempts=otp.attempts + 1)
            form.add_error("code", "That recovery code is invalid or expired. Request a new code.")
        else:
            user.set_password(form.cleaned_data["new_password1"])
            user.save(update_fields=["password"])
            from kitchen.sync import sync_to_kitchen
            sync_to_kitchen(user, source="decoration")
            PasswordResetOTP.objects.filter(pk=otp.pk).update(used=True)
            request.session.pop("password_reset_email", None)
            try:
                from core.utils import audit
                audit(user, "auth.password_reset", f"Password reset via OTP for {user.username}", target=user, request=request)
            except Exception:  # noqa: BLE001
                pass
            messages.success(request, "Your password has been reset. Please log in with your new password.")
            return redirect("accounts:login")
    return render(request, "accounts/password_reset_verify.html", {"form": form, "email": email})
