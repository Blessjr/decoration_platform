from django.conf import settings
from django.db.utils import OperationalError, ProgrammingError

from .models import Notification, SiteSettings


def site(request):
    """Makes `site` (branding) and notification counters available in every template."""
    try:
        site_obj = SiteSettings.load()
    except (OperationalError, ProgrammingError):  # before first migrate
        site_obj = SiteSettings()
    ctx = {
        "site": site_obj,
        # US-standard currency presentation
        "currency_code": getattr(settings, "CURRENCY_CODE", "USD"),
        "currency_symbol": getattr(settings, "CURRENCY_SYMBOL", "$"),
        "currency_name": getattr(settings, "CURRENCY_NAME", "US dollars"),
    }
    user = getattr(request, "user", None)
    if user is not None and user.is_authenticated:
        ctx["unread_notifications"] = Notification.objects.filter(user=user, is_read=False).count()
    return ctx
