from __future__ import annotations

from functools import wraps

from django.contrib.auth.views import redirect_to_login
from django.shortcuts import redirect

from .models import KitchenUser

SESSION_KEY = "kitchen_user_id"


def kitchen_user(request) -> KitchenUser | None:
    pk = request.session.get(SESSION_KEY)
    if not pk:
        return None
    try:
        return KitchenUser.objects.using("kitchen").filter(pk=pk, is_active=True).first()
    except Exception:  # noqa: BLE001
        return None


def kitchen_authenticated(request) -> bool:
    return kitchen_user(request) is not None


def kitchen_login(request, user: KitchenUser):
    request.session[SESSION_KEY] = user.pk
    request.session.cycle_key()


def kitchen_logout(request):
    request.session.pop(SESSION_KEY, None)
    request.session.cycle_key()


def kitchen_login_required(view):
    @wraps(view)
    def wrapper(request, *args, **kwargs):
        if kitchen_user(request) is None:
            return redirect_to_login(request.get_full_path(), login_url="/imma-exotic-kitchen/login/")
        return view(request, *args, **kwargs)
    return wrapper


def kitchen_role_required(*roles):
    def decorator(view):
        @wraps(view)
        def wrapper(request, *args, **kwargs):
            user = kitchen_user(request)
            if user is None:
                return redirect_to_login(request.get_full_path(), login_url="/imma-exotic-kitchen/login/")
            if user.effective_role in roles or (user.is_superuser and roles):
                return view(request, *args, **kwargs)
            return redirect("kitchen:client_dashboard")
        return wrapper
    return decorator
