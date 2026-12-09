from django.urls import reverse

from .auth import kitchen_user
from .food_service import cart_count, is_admin, is_owner


def _dashboard_url(user):
    if not user:
        return reverse("kitchen:kitchen_login")
    if is_admin(user):
        return reverse("kitchen:admin_dashboard")
    if is_owner(user):
        return reverse("kitchen:owner_dashboard")
    return reverse("kitchen:client_dashboard")


def _show_back(request):
    match = getattr(request, "resolver_match", None)
    home_url = reverse("core:home")
    is_home = request.path == home_url or bool(
        match and match.namespace == "core" and match.url_name == "home"
    )
    return not is_home


def _back_fallback(request):
    user = kitchen_user(request)
    kitchen_path = request.path.startswith("/imma-exotic-kitchen/") or request.path == "/imma-exotic-kitchen"
    if kitchen_path:
        return _dashboard_url(user) if user else reverse("core:home")
    if getattr(request, "user", None) and request.user.is_authenticated:
        try:
            if is_admin(request.user):
                return reverse("admin_portal:dashboard")
            if getattr(request.user, "effective_role", "CLIENT") == "OWNER":
                return reverse("owner_portal:dashboard")
            return reverse("client_portal:dashboard")
        except Exception:  # noqa: BLE001
            pass
    return reverse("core:home")


def kitchen(request):
    user = kitchen_user(request)
    try:
        food_cart_count = cart_count(request)
    except Exception:  # noqa: BLE001
        food_cart_count = 0
    return {
        "kitchen_user": user,
        "kitchen_dashboard_url": _dashboard_url(user),
        "food_cart_count": food_cart_count,
        "show_back": _show_back(request),
        "back_fallback": _back_fallback(request),
    }
