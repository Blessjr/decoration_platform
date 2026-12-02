from functools import wraps

from django.contrib import messages
from django.contrib.auth.views import redirect_to_login
from django.shortcuts import redirect


def role_required(*roles):
    """Allow only users whose role is in `roles`. Superusers count as ADMIN.

    Superusers (superadmins) may enter any privileged area (OWNER / ADMIN)
    but are never auto-admitted to CLIENT-only views.

    Anonymous users are sent to login; logged-in users with the wrong role are
    redirected to their own dashboard with a message.
    """

    def decorator(view):
        @wraps(view)
        def wrapper(request, *args, **kwargs):
            if not request.user.is_authenticated:
                return redirect_to_login(request.get_full_path())
            if not request.user.is_active:
                return redirect("accounts:login")
            user_role = request.user.effective_role
            if user_role in roles:
                return view(request, *args, **kwargs)
            # Superadmins can manage privileged areas, but not impersonate clients.
            if request.user.is_superuser and "CLIENT" not in roles:
                return view(request, *args, **kwargs)
            messages.error(request, "You don't have access to that area.")
            return redirect("accounts:dashboard")

        return wrapper

    return decorator
