from __future__ import annotations

from functools import wraps

from django.contrib.auth import get_user_model
from django.contrib.auth.views import redirect_to_login
from django.shortcuts import redirect


User = get_user_model()
SESSION_KEY = "kitchen_user_id"


def kitchen_user(request) -> User | None:
    shared_user = getattr(request, "user", None)
    if shared_user is not None and getattr(shared_user, "is_authenticated", False):
        if getattr(shared_user, "is_active", True):
            return shared_user
    pk = request.session.get(SESSION_KEY)
    if not pk:
        return None
    try:
        return User.objects.filter(pk=pk, is_active=True).first()
    except Exception:  # noqa: BLE001
        return None


def kitchen_authenticated(request) -> bool:
    return kitchen_user(request) is not None


def kitchen_login(request, user: User):
    request.session[SESSION_KEY] = user.pk
    request.session.cycle_key()


def kitchen_logout(request):
    request.session.pop(SESSION_KEY, None)
    request.session.cycle_key()
    # Kitchen logout intentionally leaves shared IJCREATIVE session handling to shared accounts.


def kitchen_login_required(view):
    @wraps(view)
    def wrapper(request, *args, **kwargs):
        if kitchen_user(request) is None:
            return redirect_to_login(request.get_full_path(), login_url="/accounts/login/")
        return view(request, *args, **kwargs)
    return wrapper


def kitchen_role_required(*roles):
    def decorator(view):
        @wraps(view)
        def wrapper(request, *args, **kwargs):
            user = kitchen_user(request)
            if user is None:
                return redirect_to_login(request.get_full_path(), login_url="/accounts/login/")
            if user.effective_role in roles or (user.is_superuser and roles):
                return view(request, *args, **kwargs)
            return redirect("kitchen:client_dashboard")
        return wrapper
    return decorator
