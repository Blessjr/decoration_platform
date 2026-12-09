from __future__ import annotations

import json
import logging
import time

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import login as auth_login, logout as auth_logout
from django.contrib.auth import views as auth_views
from django.contrib.auth.decorators import login_required
from django.contrib.auth.forms import PasswordChangeForm
from django.contrib.auth.views import LoginView
from django.http import HttpResponse
from django.shortcuts import redirect, render
from django.urls import reverse, reverse_lazy
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST

from core.models import SiteSettings
from core.utils import audit, client_ip

from . import consent, emails, privacy, recovery, throttle, totp
from .forms import (
    DeleteAccountForm,
    ProfileForm,
    RecoveryCodeForm,
    RecoveryRegenerateForm,
    RegisterForm,
    StyledPasswordResetForm,
    TwoFactorDisableForm,
    TwoFactorForm,
)
from .models import User

logger = logging.getLogger(__name__)
OTP_SESSION_KEYS = ("_otp_user_id", "_otp_started", "_otp_next")
OTP_TTL_MINUTES = 15


def _safe_next(request, candidate):
    if candidate and url_has_allowed_host_and_scheme(
        candidate, {request.get_host()}, require_https=request.is_secure()
    ):
        return candidate
    return reverse("accounts:dashboard")


def _lockout_message(seconds: int) -> str:
    return (
        "Too many failed sign-in attempts. "
        f"Try again in {throttle.humanize(seconds)}."
    )


def _clear_pending_otp(request) -> None:
    for key in OTP_SESSION_KEYS:
        request.session.pop(key, None)


def _pending_otp_user(request):
    """Return (user, next_url) for a valid pending challenge, else (None, None)."""
    uid = request.session.get("_otp_user_id")
    started = request.session.get("_otp_started") or 0
    try:
        fresh = time.time() - float(started) <= settings.OTP_CHALLENGE_SECONDS
    except (TypeError, ValueError):
        fresh = False
    if not uid or not fresh:
        _clear_pending_otp(request)
        return None, None
    user = User.objects.filter(pk=uid, is_active=True, totp_enabled=True).first()
    if user is None:
        _clear_pending_otp(request)
        return None, None
    return user, _safe_next(request, request.session.get("_otp_next"))


class BrandedLoginView(LoginView):
    """LoginView replaces `site` with django.contrib.sites' shim; keep our branding."""

    template_name = "accounts/login.html"
    redirect_authenticated_user = True

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["site"] = SiteSettings.load()
        return context

    def post(self, request, *args, **kwargs):
        username = (request.POST.get("username") or "").strip()
        wait = throttle.blocked_seconds("login-ip", client_ip(request))
        if username:
            wait = max(wait, throttle.blocked_seconds("login-user", username.lower()))
        if wait:
            form = self.get_form()
            form.add_error(None, _lockout_message(wait))
            return self.render_to_response(self.get_context_data(form=form), status=429)
        return super().post(request, *args, **kwargs)

    def form_valid(self, form):
        user = form.get_user()
        if user.totp_enabled:
            request = self.request
            request.session.cycle_key()
            request.session["_otp_user_id"] = user.pk
            request.session["_otp_started"] = time.time()
            request.session["_otp_next"] = self.get_success_url()
            return redirect("accounts:two_factor")
        return super().form_valid(form)


def two_factor(request):
    """Second step of sign-in: verify the authenticator code before logging in.

    A single-use recovery code is accepted in place of the app code (see the
    ``mode=recovery`` form on the page). Both paths share the same throttle, so
    guessing either kind of secret is rate-limited.
    """
    if request.user.is_authenticated:
        return redirect("accounts:dashboard")
    user, next_url = _pending_otp_user(request)
    if user is None:
        messages.error(request, "Your sign-in session expired. Please log in again.")
        return redirect("accounts:login")

    is_post = request.method == "POST"
    use_recovery = is_post and request.POST.get("mode") == "recovery"
    form = TwoFactorForm(request.POST if is_post and not use_recovery else None)
    recovery_form = RecoveryCodeForm(request.POST if use_recovery else None)
    active = recovery_form if use_recovery else form

    if is_post:
        wait = throttle.blocked_seconds("otp-user", user.pk)
        if wait:
            active.add_error(None, _lockout_message(wait))
        elif active.is_valid():
            if use_recovery:
                accepted = recovery.consume(user, active.cleaned_data["recovery_code"])
                failure = "That recovery code is not valid or has already been used."
            else:
                accepted = totp.verify(user.totp_secret, active.cleaned_data["code"])
                failure = "That code is not valid. Check your authenticator app."
            if accepted:
                throttle.reset("otp-user", user.pk)
                _clear_pending_otp(request)
                auth_login(request, user)
                if use_recovery:
                    audit(user, "auth.2fa_recovery_used", "Signed in with a recovery code",
                          target=user, request=request)
                    left = recovery.remaining(user)
                    messages.success(
                        request,
                        f"Signed in with a recovery code. {left} unused "
                        f"code{'s' if left != 1 else ''} left — generate a new set soon.",
                    )
                else:
                    messages.success(request, "Signed in.")
                return redirect(next_url)
            throttle.record("otp-user", user.pk, limit=5, window_seconds=600, block_seconds=600)
            active.add_error(None, failure)

    return render(
        request,
        "accounts/two_factor.html",
        {
            "form": form,
            "recovery_form": recovery_form,
            "recovery_available": recovery.remaining(user) > 0,
            "username": user.username,
        },
        status=429 if active.non_field_errors() and throttle.blocked_seconds("otp-user", user.pk) else 200,
    )


@login_required
def totp_setup(request):
    """Enrol the signed-in user in TOTP, or show the disable form when enabled."""
    user = request.user
    error = ""
    secret = request.session.get("_totp_pending_secret")

    if request.method == "POST":
        form = TwoFactorForm(request.POST)
        if user.totp_enabled:
            messages.info(request, "Two-factor authentication is already enabled.")
            return redirect("accounts:totp_setup")
        if form.is_valid() and secret and totp.verify(secret, form.cleaned_data["code"]):
            user.totp_secret = secret
            user.totp_enabled = True
            user.totp_confirmed_at = timezone.now()
            user.save(update_fields=["totp_secret", "totp_enabled", "totp_confirmed_at"])
            request.session.pop("_totp_pending_secret", None)
            # Issue recovery codes at the same moment 2FA goes on, so the user is
            # never left without a way back in if the device is lost.
            request.session["_totp_new_codes"] = recovery.regenerate(user)
            audit(user, "auth.2fa_enabled", "Enabled two-factor authentication", target=user, request=request)
            messages.success(
                request,
                "Two-factor authentication is now enabled. Save your recovery codes — "
                "they are shown only once.",
            )
            return redirect("accounts:recovery_codes")
        error = "That code did not match. Check your authenticator app and try again."
    else:
        form = TwoFactorForm()
        if not user.totp_enabled and not secret:
            secret = totp.new_secret()
            request.session["_totp_pending_secret"] = secret

    uri = ""
    if secret and not user.totp_enabled:
        uri = totp.provisioning_uri(secret, user.username, SiteSettings.load().site_name)

    return render(
        request,
        "accounts/totp_setup.html",
        {
            "base_template": _base_template(user),
            "form": form,
            "disable_form": TwoFactorDisableForm(),
            "secret": secret if not user.totp_enabled else "",
            "uri": uri,
            "error": error,
            "enabled": user.totp_enabled,
            "remaining_codes": recovery.remaining(user) if user.totp_enabled else 0,
        },
    )


@login_required
@require_POST
def totp_disable(request):
    user = request.user
    if not user.totp_enabled:
        messages.info(request, "Two-factor authentication is not enabled.")
        return redirect("accounts:totp_setup")
    if getattr(settings, "REQUIRE_STAFF_2FA", False) and user.is_privileged:
        messages.error(request, "Two-factor authentication is required for staff accounts.")
        return redirect("accounts:totp_setup")

    form = TwoFactorDisableForm(request.POST)
    if not form.is_valid():
        messages.error(request, "Enter your password and a current authentication code.")
        return redirect("accounts:totp_setup")
    if not user.check_password(form.cleaned_data["password"]):
        messages.error(request, "That password is not correct.")
        return redirect("accounts:totp_setup")
    if not totp.verify(user.totp_secret, form.cleaned_data["code"]):
        messages.error(request, "That authentication code is not valid.")
        return redirect("accounts:totp_setup")

    user.totp_enabled = False
    user.totp_secret = ""
    user.totp_confirmed_at = None
    user.save(update_fields=["totp_enabled", "totp_secret", "totp_confirmed_at"])
    recovery.clear(user)  # codes only make sense while 2FA is on
    audit(user, "auth.2fa_disabled", "Disabled two-factor authentication", target=user, request=request)
    messages.success(request, "Two-factor authentication has been disabled.")
    return redirect("accounts:profile")


@login_required
def recovery_codes(request):
    """Show the codes issued a moment ago, or the number still unused."""
    user = request.user
    if not user.totp_enabled:
        messages.info(request, "Turn on two-factor authentication first.")
        return redirect("accounts:totp_setup")
    # pop: the plaintext set is displayed once and never stored server-side.
    fresh = request.session.pop("_totp_new_codes", None)
    return render(
        request,
        "accounts/recovery_codes.html",
        {
            "base_template": _base_template(user),
            "active": "",
            "codes": fresh,
            "remaining": recovery.remaining(user),
            "form": RecoveryRegenerateForm(),
        },
    )


@login_required
@require_POST
def recovery_regenerate(request):
    """Replace every code after confirming the password."""
    user = request.user
    if not user.totp_enabled:
        messages.info(request, "Turn on two-factor authentication first.")
        return redirect("accounts:totp_setup")
    form = RecoveryRegenerateForm(request.POST)
    if not form.is_valid() or not user.check_password(form.cleaned_data["password"]):
        messages.error(request, "That password is not correct, so your existing codes are unchanged.")
        return redirect("accounts:recovery_codes")
    request.session["_totp_new_codes"] = recovery.regenerate(user)
    audit(user, "auth.recovery_codes_regenerated", "Generated a new set of recovery codes",
          target=user, request=request)
    messages.success(request, "New recovery codes generated. All previous codes no longer work.")
    return redirect("accounts:recovery_codes")


def _base_template(user) -> str:
    role = user.effective_role.lower()
    return {
        "client": "client_portal/base.html",
        "owner": "owner_portal/base.html",
        "admin": "admin_portal/base.html",
    }[role]


def register_view(request):
    if request.user.is_authenticated:
        return redirect("accounts:dashboard")
    form = RegisterForm(request.POST or None)
    if request.method == "POST":
        wait = throttle.blocked_seconds("register-ip", client_ip(request))
        if wait:
            form.add_error(None, _lockout_message(wait))
        else:
            throttle.record(
                "register-ip", client_ip(request),
                limit=10, window_seconds=3600, block_seconds=3600,
            )
            if form.is_valid():
                user = form.save()
                from kitchen.sync import sync_to_kitchen
                sync_to_kitchen(user, source="decoration")
                consent.record(user, request=request)
                verification_email_sent = emails.send_verification_email(request, user)
                request.session["verification_email_sent"] = verification_email_sent
                auth_login(request, user)
                if verification_email_sent:
                    messages.success(
                        request,
                        "Welcome! Your account has been created. "
                        "Check your email to verify your address.",
                    )
                else:
                    messages.error(
                        request,
                        "Your account has been created, but we could not send the verification email. "
                        "Request another email.",
                    )
                return redirect("accounts:dashboard")
    return render(request, "accounts/register.html", {"form": form})


def verify_email(request, token):
    payload = emails.read_token(token)
    user = None
    if payload:
        user = User.objects.filter(pk=payload.get("uid")).first()
    if user is None or (payload or {}).get("email", "").lower() != (user.email or "").lower():
        return render(request, "accounts/email_verification_invalid.html", status=400)

    if not user.email_verified:
        user.email_verified = True
        user.save(update_fields=["email_verified"])
        audit(user, "account.email_verified", "Verified email address", target=user, request=request)
    messages.success(request, "Your email address is verified.")
    if request.user.is_authenticated:
        return redirect("accounts:dashboard")
    return redirect("accounts:login")


@login_required
@require_POST
def resend_verification(request):
    user = request.user
    next_url = _safe_next(request, request.POST.get("next"))
    if user.email_verified:
        messages.info(request, "Your email address is already verified.")
        return redirect(next_url)
    wait = throttle.blocked_seconds("verify-resend", user.pk)
    if wait:
        messages.error(request, f"Please wait {throttle.humanize(wait)} before requesting another email.")
        return redirect(next_url)
    throttle.record("verify-resend", user.pk, limit=3, window_seconds=3600, block_seconds=3600)
    if emails.send_verification_email(request, user):
        audit(user, "account.verification_sent", "Sent email verification link", target=user, request=request)
        messages.success(request, "Verification email sent. Check your inbox.")
    else:
        messages.error(request, "We could not send the verification email. Try again later.")
    return redirect(next_url)


@login_required
def email_verification_notice(request):
    if request.user.email_verified:
        return redirect("accounts:dashboard")
    verification_email_sent = request.session.pop("verification_email_sent", True)
    return render(
        request,
        "accounts/email_verification_notice.html",
        {
            "base_template": _base_template(request.user),
            "active": "",
            "verification_email_sent": verification_email_sent,
        },
    )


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
    return render(
        request,
        "accounts/profile.html",
        {
            "form": form,
            "base_template": _base_template(request.user),
            "active": "profile",
            "consents": consent.history(request.user)[:10],
            "outstanding_policies": consent.outstanding(request.user),
            "policy_version": consent.current_version(),
        },
    )


@login_required
@require_POST
def accept_policies(request):
    """Record acceptance of the current Terms and Privacy Policy version."""
    consent.record(request.user, request=request)
    audit(request.user, "privacy.policies_accepted",
          f"Accepted policies version {consent.current_version()}",
          target=request.user, request=request)
    messages.success(request, "Thank you — your acceptance has been recorded.")
    return redirect("accounts:profile")


@login_required
def data_export(request):
    """Download everything held about the signed-in user as one JSON file."""
    user = request.user
    if request.method == "POST":
        wait = throttle.blocked_seconds("export-user", user.pk)
        if wait:
            messages.error(request, f"Please wait {throttle.humanize(wait)} before exporting again.")
            return redirect("accounts:data_export")
        throttle.record("export-user", user.pk, limit=5, window_seconds=3600, block_seconds=3600)
        audit(user, "privacy.data_exported", "Downloaded a copy of their data", target=user, request=request)
        body = json.dumps(privacy.account_export(user), indent=2, ensure_ascii=False)
        response = HttpResponse(body, content_type="application/json; charset=utf-8")
        response["Content-Disposition"] = (
            f'attachment; filename="{privacy.export_filename(user)}"'
        )
        return response
    return render(
        request,
        "accounts/data_export.html",
        {"base_template": _base_template(user), "active": "profile"},
    )


def password_reset_request(request):
    """Step 1: enter email; send a one-time recovery code to that address."""
    from .forms import PasswordResetRequestForm

    form = PasswordResetRequestForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        email = form.cleaned_data["email"].strip().lower()
        _send_otp(request, email)
        request.session["password_reset_email"] = email
        return redirect("accounts:password_reset_verify")
    return render(request, "accounts/password_reset_request.html", {"form": form})


def _send_otp(request, email):
    """Create + email a 6-digit OTP without revealing account existence."""
    import hashlib
    import secrets
    from datetime import timedelta

    from django.core.mail import send_mail

    from .models import PasswordResetOTP

    user = User.objects.filter(email__iexact=email, is_active=True).first()
    if user is None:
        return
    code = f"{secrets.randbelow(1_000_000):06d}"
    PasswordResetOTP.objects.filter(user=user, used=False).delete()
    PasswordResetOTP.objects.create(
        user=user,
        email=email.lower(),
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
            from_email=None,
            recipient_list=[user.email],
            fail_silently=False,
        )
    except Exception:  # noqa: BLE001
        logger.exception("Failed to send password reset OTP email")


def password_reset_verify(request):
    """Step 2: enter OTP + new password; reset it."""
    import hashlib

    from .forms import PasswordResetVerifyForm
    from .models import PasswordResetOTP

    email = request.session.get("password_reset_email", "")
    form = PasswordResetVerifyForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        code = form.cleaned_data["code"]
        user = User.objects.filter(email__iexact=email, is_active=True).first()
        otp = PasswordResetOTP.objects.filter(user=user, used=False).order_by("-created_at").first() if user else None
        ok = bool(otp) and not otp.is_expired() and otp.attempts < PasswordResetOTP.MAX_ATTEMPTS and hashlib.sha256(code.encode()).hexdigest() == otp.code_hash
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
                audit(user, "auth.password_reset", f"Password reset via OTP for {user.username}", target=user, request=request)
            except Exception:  # noqa: BLE001
                pass
            messages.success(request, "Your password has been reset. Please log in with your new password.")
            return redirect("accounts:login")
    return render(request, "accounts/password_reset_verify.html", {"form": form, "email": email})


@login_required
def delete_account(request):
    """Step one: password check, then email a signed confirmation link."""
    user = request.user
    if not privacy.can_delete(user):
        messages.error(request, "Superuser accounts cannot be deleted from this page.")
        return redirect("accounts:profile")
    form = DeleteAccountForm(request.POST or None)
    if request.method == "POST":
        wait = throttle.blocked_seconds("delete-user", user.pk)
        if wait:
            form.add_error(None, _lockout_message(wait))
        elif form.is_valid():
            if not user.check_password(form.cleaned_data["password"]):
                form.add_error("password", "That password is not correct.")
            else:
                throttle.record(
                    "delete-user", user.pk, limit=3, window_seconds=3600, block_seconds=3600
                )
                token = emails.make_deletion_token(user)
                url = request.build_absolute_uri(
                    reverse("accounts:delete_account_confirm", args=[token])
                )
                if emails.send_deletion_email(request, user, url):
                    audit(user, "privacy.deletion_requested",
                          "Requested account deletion", target=user, request=request)
                    return redirect("accounts:delete_account_sent")
                form.add_error(
                    None,
                    "We could not send the confirmation email. Nothing has been deleted; "
                    "please try again later.",
                )
    return render(
        request,
        "accounts/delete_account.html",
        {"form": form, "base_template": _base_template(user), "active": "profile"},
    )


@login_required
def delete_account_sent(request):
    return render(
        request,
        "accounts/delete_account_sent.html",
        {"base_template": _base_template(request.user), "active": "profile"},
    )


@login_required
def delete_account_confirm(request, token):
    """Step two: the emailed link, then anonymise the account."""
    user = request.user
    if not emails.read_deletion_token(token, user):
        messages.error(request, "That confirmation link is invalid or has expired.")
        return redirect("accounts:delete_account")
    if not privacy.can_delete(user):
        messages.error(request, "Superuser accounts cannot be deleted from this page.")
        return redirect("accounts:profile")
    if request.method == "POST":
        privacy.anonymize(user)
        audit(user, "privacy.account_deleted", "Account anonymised at the owner's request",
              target=user, request=request)
        auth_logout(request)
        messages.success(
            request,
            "Your account has been deleted. Bookings already placed are kept as "
            "anonymised business records; everything that identified you has been removed.",
        )
        return redirect("core:home")
    return render(
        request,
        "accounts/delete_account_confirm.html",
        {"base_template": _base_template(user), "active": "profile"},
    )


class ThrottledPasswordResetView(auth_views.PasswordResetView):
    template_name = "accounts/password_reset_form.html"
    email_template_name = "accounts/password_reset_email.txt"
    subject_template_name = "accounts/password_reset_subject.txt"
    form_class = StyledPasswordResetForm
    success_url = reverse_lazy("accounts:password_reset_done")

    def dispatch(self, request, *args, **kwargs):
        self.extra_email_context = {"site_name": SiteSettings.load().site_name}
        return super().dispatch(request, *args, **kwargs)

    def post(self, request, *args, **kwargs):
        ip = client_ip(request)
        wait = throttle.blocked_seconds("pwreset-ip", ip)
        if wait:
            messages.error(request, _lockout_message(wait))
            return redirect("accounts:password_reset_done")
        throttle.record("pwreset-ip", ip, limit=5, window_seconds=3600, block_seconds=3600)
        return super().post(request, *args, **kwargs)


class PasswordResetDoneView(auth_views.PasswordResetDoneView):
    template_name = "accounts/password_reset_done.html"


class PasswordResetConfirmView(auth_views.PasswordResetConfirmView):
    template_name = "accounts/password_reset_confirm.html"
    success_url = reverse_lazy("accounts:password_reset_complete")


class PasswordResetCompleteView(auth_views.PasswordResetCompleteView):
    template_name = "accounts/password_reset_complete.html"


class _DashboardTemplateMixin:
    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["base_template"] = _base_template(self.request.user)
        context.setdefault("active", "profile")
        return context


class PasswordChangeView(_DashboardTemplateMixin, auth_views.PasswordChangeView):
    template_name = "accounts/password_change_form.html"
    form_class = PasswordChangeForm
    success_url = reverse_lazy("accounts:password_change_done")


class PasswordChangeDoneView(_DashboardTemplateMixin, auth_views.PasswordChangeDoneView):
    template_name = "accounts/password_change_done.html"
