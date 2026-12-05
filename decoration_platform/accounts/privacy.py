"""Data-subject access (export) and erasure (account deletion) helpers.

Export gives the signed-in user everything the platform holds about them in one
JSON file. Deletion anonymises the account in place rather than deleting rows:
bookings are business records that may need to survive for accounting, and
reviews are public content other people replied to. Personal identifiers are
cleared, the password becomes unusable, and the row is marked ``deleted_at``.
"""
from __future__ import annotations

from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from . import recovery
from .consent import history


def _iso(value):
    return value.isoformat() if value is not None else None


def account_export(user) -> dict:
    """A JSON-safe snapshot of the user's own data."""
    from bookings.models import Booking, Review
    from core.models import Notification
    from messaging.models import Message

    bookings = [
        {
            "id": b.pk,
            "service": b.service.name,
            "status": b.status,
            "event_date": _iso(b.event_date),
            "event_time": _iso(b.event_time),
            "event_location": b.event_location,
            "event_type": b.event_type,
            "guest_count": b.guest_count,
            "budget": str(b.budget) if b.budget is not None else None,
            "contact_phone": b.contact_phone,
            "details": b.details,
            "created_at": _iso(b.created_at),
        }
        for b in Booking.objects.filter(client=user).select_related("service")
    ]
    reviews = [
        {
            "id": r.pk,
            "service": r.service.name,
            "rating": r.rating,
            "comment": r.comment,
            "created_at": _iso(r.created_at),
        }
        for r in Review.objects.filter(client=user).select_related("service")
    ]
    messages = [
        {
            "conversation": m.conversation.subject,
            "direction": "sent" if m.sender_id == user.pk else "received",
            "body": m.body,
            "created_at": _iso(m.created_at),
        }
        for m in Message.objects.filter(Q(sender=user) | Q(conversation__client=user))
        .select_related("conversation")
        .distinct()
        .order_by("created_at")
    ]
    notifications = [
        {"message": n.message, "created_at": _iso(n.created_at)}
        for n in Notification.objects.filter(user=user)
    ]
    consents = [
        {"kind": c.kind, "version": c.version, "accepted_at": _iso(c.accepted_at)}
        for c in history(user)
    ]
    audit = [
        {"action": e.action, "summary": e.summary, "created_at": _iso(e.created_at)}
        for e in user.audit_entries.all().order_by("created_at")
    ]

    return {
        "exported_at": _iso(timezone.now()),
        "account": {
            "username": user.username,
            "email": user.email,
            "first_name": user.first_name,
            "last_name": user.last_name,
            "phone": user.phone,
            "role": user.effective_role,
            "date_joined": _iso(user.date_joined),
            "email_verified": user.email_verified,
            "two_factor_enabled": user.totp_enabled,
        },
        "bookings": bookings,
        "reviews": reviews,
        "messages": messages,
        "notifications": notifications,
        "policy_acceptances": consents,
        "audit_events": audit,
    }


def export_filename(user) -> str:
    stamp = timezone.now().strftime("%Y-%m-%d")
    return f"decoration-account-{user.pk}-{stamp}.json"


def anonymize(user) -> None:
    """Strip personal data while keeping linked business/content rows."""
    from core.models import Notification
    from messaging.models import Message

    with transaction.atomic():
        if user.avatar:
            user.avatar.delete(save=False)
        # Blank bodies of messages this user wrote, so correspondence does not
        # keep identifying them; the other party's messages stay.
        Message.objects.filter(sender=user).update(body="[message removed with account]")
        Notification.objects.filter(user=user).delete()
        recovery.clear(user)

        user.username = f"deleted-{user.pk}"
        user.email = ""  # excluded from the unique-email constraint
        user.first_name = ""
        user.last_name = ""
        user.phone = ""
        user.avatar = None
        user.is_active = False
        user.email_verified = False
        user.totp_enabled = False
        user.totp_secret = ""
        user.totp_confirmed_at = None
        user.deleted_at = timezone.now()
        user.set_unusable_password()
        user.save()


def can_delete(user) -> bool:
    """Superusers cannot delete themselves through the self-service flow."""
    return not user.is_superuser
