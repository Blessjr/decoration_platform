from django.contrib import messages as flash
from django.db.models import Count, OuterRef, Q, Subquery
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from accounts.models import User
from core.decorators import role_required
from core.utils import notify

from .models import Conversation, Message

message_user = role_required("CLIENT", "OWNER", "ADMIN")


def _base_template(user):
    return {
        "CLIENT": "client_portal/base.html",
        "OWNER": "owner_portal/base.html",
        "ADMIN": "admin_portal/base.html",
    }.get(user.effective_role, "client_portal/base.html")


def _can_view(user, conversation):
    if user.effective_role in ("OWNER", "ADMIN"):
        return True
    return conversation.client_id == user.pk


def _owner_users():
    return User.objects.filter(role=User.Role.OWNER, is_active=True)


@message_user
def inbox(request):
    user = request.user
    last_message = Message.objects.filter(conversation=OuterRef("pk")).order_by(
        "-created_at", "-id"
    )
    qs = Conversation.objects.select_related(
        "client", "booking", "booking__service"
    ).annotate(
        unread=Count(
            "messages",
            filter=Q(messages__is_read=False) & ~Q(messages__sender=user),
        ),
        last_body=Subquery(last_message.values("body")[:1]),
    )
    if user.effective_role == "CLIENT":
        qs = qs.filter(client=user)
    # owner/admin see all conversations
    conversations = list(qs.order_by("-updated_at", "-id"))
    return render(request, "messaging/inbox.html", {
        "conversations": conversations, "base_template": _base_template(user), "active": "messages",
    })


@message_user
def thread(request, pk):
    user = request.user
    conversation = get_object_or_404(Conversation.objects.select_related("client", "booking", "booking__service"), pk=pk)
    if not _can_view(user, conversation):
        flash.error(request, "You don't have access to that conversation.")
        return redirect("messaging:inbox")
    msgs = list(conversation.messages.select_related("sender").order_by("created_at", "id"))
    # mark incoming as read
    conversation.messages.filter(is_read=False).exclude(sender=user).update(is_read=True)
    return render(request, "messaging/thread.html", {
        "conversation": conversation, "messages": msgs, "base_template": _base_template(user), "active": "messages",
    })


@message_user
@require_POST
def send(request, pk):
    user = request.user
    conversation = get_object_or_404(Conversation, pk=pk)
    if not _can_view(user, conversation):
        flash.error(request, "You don't have access to that conversation.")
        return redirect("messaging:inbox")
    body = (request.POST.get("body") or "").strip()[:5000]
    if not body:
        flash.error(request, "Please enter a message.")
        return redirect("messaging:thread", pk=pk)
    Message.objects.create(conversation=conversation, sender=user, body=body)
    conversation.updated_at = conversation.updated_at  # noop; auto_now updates on save
    conversation.save(update_fields=["updated_at"])
    # notify the other side
    recipients = []
    if user.effective_role in ("OWNER", "ADMIN"):
        recipients = [conversation.client]
    else:
        recipients = list(_owner_users())
    for r in recipients:
        if r and r.pk != user.pk:
            notify(r, f"New message from {user.display_name}: {body[:60]}", link=f"/messages/{conversation.pk}/")
    return redirect("messaging:thread", pk=pk)


@message_user
def start(request):
    """Start a conversation. Clients message the owner; owner/admin message a client."""
    user = request.user
    if request.method == "POST":
        subject = (request.POST.get("subject") or "").strip()[:200]
        body = (request.POST.get("body") or "").strip()[:5000]
        booking_id = request.POST.get("booking") or None
        if not body:
            flash.error(request, "Please enter a message.")
            return redirect("messaging:start")
        from bookings.models import Booking
        booking = None
        if booking_id:
            booking = Booking.objects.filter(pk=booking_id).first()
            if booking and user.effective_role == "CLIENT" and booking.client_id != user.pk:
                booking = None
        if user.effective_role == "CLIENT":
            client = user
        else:
            client_id = request.POST.get("client")
            client = User.objects.filter(pk=client_id, role=User.Role.CLIENT).first()
            if client is None and booking is not None:
                client = booking.client
            if client is None:
                flash.error(request, "Choose a client.")
                return redirect("messaging:start")
        conversation = Conversation.objects.create(client=client, booking=booking, subject=subject)
        Message.objects.create(conversation=conversation, sender=user, body=body)
        if user.effective_role in ("OWNER", "ADMIN"):
            notify(client, f"New message from {user.display_name}: {body[:60]}", link=f"/messages/{conversation.pk}/")
            target = conversation
        else:
            for r in _owner_users():
                notify(r, f"New message from {user.display_name}: {body[:60]}", link=f"/messages/{conversation.pk}/")
            target = conversation
        return redirect("messaging:thread", pk=target.pk)
    # GET form
    from bookings.models import Booking
    if user.effective_role == "CLIENT":
        bookings = Booking.objects.filter(client=user).select_related("service")[:50]
        clients = []
    else:
        bookings = Booking.objects.select_related("service").order_by("-created_at")[:50]
        clients = list(User.objects.filter(role=User.Role.CLIENT, is_active=True).order_by("username")[:200])
    return render(request, "messaging/start.html", {
        "base_template": _base_template(user), "active": "messages",
        "bookings": bookings, "clients": clients, "is_staff": user.effective_role in ("OWNER", "ADMIN"),
    })
