import logging

from django.conf import settings
from django.core.mail import send_mail

from .models import Notification

logger = logging.getLogger(__name__)


def notify(user, message, link=""):
    """Create an in-app notification and (best effort) send an email copy."""
    Notification.objects.create(user=user, message=message[:240], link=link)
    if user.email:
        try:
            send_mail(subject=message[:120], message=message, from_email=None,
                      recipient_list=[user.email], fail_silently=True)
        except Exception:  # never break a user action because email failed
            logger.exception("Could not send notification email")


def notify_roles(roles, message, link=""):
    from accounts.models import User

    for user in User.objects.filter(role__in=roles, is_active=True):
        notify(user, message, link)


def client_ip(request):
    """Return the caller's IP address without trusting spoofable headers by default.

    ``X-Forwarded-For`` is only honoured when ``TRUST_X_FORWARDED_FOR`` is on,
    i.e. the deployment sits behind a proxy that overwrites the header.
    """
    if request is None:
        return ""
    if getattr(settings, "TRUST_X_FORWARDED_FOR", False):
        forwarded = request.META.get("HTTP_X_FORWARDED_FOR", "")
        if forwarded:
            return forwarded.split(",")[0].strip()
    return request.META.get("REMOTE_ADDR", "") or ""


def audit(actor, action, summary, *, target=None, target_type="", target_id="", request=None, metadata=None):
    """Append an audit-log entry for sensitive actions. Never raises."""
    try:
        from .models import AuditLog
        ip = client_ip(request)
        actor_label = ""
        if actor is not None:
            actor_label = getattr(actor, "display_name", None) or getattr(actor, "username", "") or str(actor)
        if target is not None and not target_id:
            target_id = str(getattr(target, "pk", ""))
        if target is not None and not target_type:
            target_type = type(target).__name__
        AuditLog.objects.create(
            actor=actor if getattr(actor, "is_authenticated", False) else None,
            actor_label=actor_label[:150],
            action=action,
            target_type=target_type,
            target_id=str(target_id),
            summary=summary[:255],
            ip_address=ip[:45],
            metadata=metadata or {},
        )
    except Exception:
        logger.exception("Could not write audit log")
