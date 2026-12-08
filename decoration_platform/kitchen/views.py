from django.contrib import messages
from django.db.models import Q
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils.http import url_has_allowed_host_and_scheme

from kitchen.auth import kitchen_login_required

from .auth import kitchen_login as session_login
from .auth import kitchen_user


def _kuser(request):
    return kitchen_user(request)


def _role(user):
    return getattr(user, "effective_role", "CLIENT") if user else "CLIENT"


def _is_admin(user):
    return _role(user) == "ADMIN" or bool(user and user.is_superuser)


def _is_owner(user):
    return _role(user) == "OWNER" or _is_admin(user)


def _kitchen_dashboard_for(user):
    if _is_admin(user):
        return reverse("kitchen:admin_dashboard")
    if _is_owner(user):
        return reverse("kitchen:owner_dashboard")
    return reverse("kitchen:client_dashboard")


def _kitchen_destination(request, user, default_url):
    # One kitchen login: CLIENT / OWNER / ADMIN route by verified kitchen role.
    return _kitchen_dashboard_for(user)


def kitchen_landing(request):
    """Standalone kitchen homepage retired; kitchen lives inside IJCREATIVE."""
    return redirect("core:home")


@kitchen_login_required
def kitchen_dispatch(request):
    return redirect(_kitchen_dashboard_for(_kuser(request)))


def kitchen_login(request):
    from .forms import KitchenLoginForm
    from accounts.models import User as KitchenUser

    next_url = request.GET.get("next") or request.POST.get("next") or reverse("kitchen:client_dashboard")
    if not url_has_allowed_host_and_scheme(next_url, allowed_hosts={request.get_host()}, require_https=request.is_secure()):
        next_url = reverse("kitchen:client_dashboard")
    current_user = kitchen_user(request)
    if current_user:
        return redirect(_kitchen_dashboard_for(current_user))
    error = None
    form = KitchenLoginForm(request.POST or None)
    if request.method == "POST":
        ident = (request.POST.get("username") or "").strip()
        password = request.POST.get("password") or ""
        user = KitchenUser.objects.filter(Q(username__iexact=ident) | Q(email__iexact=ident)).first()
        if user is not None and user.is_active and user.check_password(password):
            session_login(request, user)
            return redirect(_kitchen_destination(request, user, next_url))
        error = "Please enter a correct username/email and password. Your kitchen account must be active."
    return render(request, "kitchen/kitchen_login.html", {"form": form, "error": error, "next": next_url})


def kitchen_register(request):
    from .forms import KitchenRegisterForm
    from accounts.models import User as KitchenUser
    from .sync import sync_to_decoration

    current_user = kitchen_user(request)
    if current_user:
        return redirect(_kitchen_dashboard_for(current_user))
    form = KitchenRegisterForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        user = form.save(commit=False)
        requested_role = form.cleaned_data.get("registration_role", KitchenUser.Role.CLIENT)
        user.role = KitchenUser.Role.OWNER if requested_role == KitchenUser.Role.OWNER else KitchenUser.Role.CLIENT
        user.is_superuser = False
        user.is_staff = user.role == KitchenUser.Role.OWNER
        user.save()
        sync_to_decoration(user, source="kitchen")
        session_login(request, user)
        messages.success(request, "Welcome! Your kitchen food account was created + linked.")
        return redirect("kitchen:client_dashboard")
    return render(request, "kitchen/kitchen_register.html", {"form": form})


def kitchen_logout(request):
    from .auth import kitchen_logout as session_logout
    if request.method == "POST":
        session_logout(request)
    return redirect("core:home")


@kitchen_login_required
def kitchen_change_password(request):
    from .forms import KitchenChangePasswordForm
    from .sync import sync_to_decoration
    user = _kuser(request)
    form = KitchenChangePasswordForm(request.POST or None, user=user)
    if request.method == "POST" and form.is_valid():
        user.set_password(form.cleaned_data["new_password1"])
        user.save(update_fields=["password"], using="default")
        sync_to_decoration(user, source="kitchen")
        messages.success(request, "Password changed + synced.")
        return redirect("kitchen:kitchen_profile")
    return render(request, "kitchen/kitchen_change_password.html", {
        "active": "profile",
        "kitchen_profile": user,
        "password_form": form,
        "dashboard_url": _kitchen_dashboard_for(user),
    })


def kitchen_password_reset_request(request):
    from datetime import timedelta
    from hashlib import sha256
    import secrets

    from django.core.mail import send_mail
    from django.utils import timezone

    from .forms import KitchenPasswordResetRequestForm
    from .models import KitchenPasswordResetOTP, KitchenUser

    form = KitchenPasswordResetRequestForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        email = form.cleaned_data["email"].strip().lower()
        user = KitchenUser.objects.filter(email__iexact=email, is_active=True).first()
        if user is not None:
            code = f"{secrets.randbelow(1_000_000):06d}"
            KitchenPasswordResetOTP.objects.filter(user=user, used=False).delete()
            KitchenPasswordResetOTP.objects.create(
                user=user,
                email=email,
                code_hash=sha256(code.encode()).hexdigest(),
                expires_at=timezone.now() + timedelta(minutes=15),
            )
            try:
                send_mail(
                    "Imma's Exotic Kitchen password recovery code",
                    f"Your one-time recovery code is: {code}\n\nIt expires in 15 minutes.",
                    None,
                    [user.email],
                    fail_silently=False,
                )
            except Exception:  # noqa: BLE001
                pass
        request.session["kitchen_password_reset_email"] = email
        return redirect("kitchen:password_reset_verify")
    return render(request, "kitchen/kitchen_password_reset.html", {"form": form})


def kitchen_password_reset_verify(request):
    from hashlib import sha256

    from .forms import KitchenPasswordResetVerifyForm
    from .models import KitchenPasswordResetOTP, KitchenUser
    from .sync import sync_to_decoration

    email = request.session.get("kitchen_password_reset_email", "")
    form = KitchenPasswordResetVerifyForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        user = KitchenUser.objects.filter(email__iexact=email, is_active=True).first()
        otp = KitchenPasswordResetOTP.objects.filter(user=user, used=False).order_by("-created_at").first() if user else None
        ok = bool(otp) and not otp.is_expired() and otp.attempts < KitchenPasswordResetOTP.MAX_ATTEMPTS and sha256(form.cleaned_data["code"].encode()).hexdigest() == otp.code_hash
        if not ok:
            if otp is not None:
                KitchenPasswordResetOTP.objects.filter(pk=otp.pk).update(attempts=otp.attempts + 1)
            form.add_error("code", "That recovery code is invalid or expired. Request a new code.")
        else:
            user.set_password(form.cleaned_data["new_password1"])
            user.save(update_fields=["password"], using="default")
            sync_to_decoration(user, source="kitchen")
            KitchenPasswordResetOTP.objects.filter(pk=otp.pk).update(used=True)
            request.session.pop("kitchen_password_reset_email", None)
            messages.success(request, "Password reset + synced. Please log in.")
            return redirect("kitchen:kitchen_login")
    return render(request, "kitchen/kitchen_password_reset_verify.html", {"form": form, "email": email})
