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
    }
