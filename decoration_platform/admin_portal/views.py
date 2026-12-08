from datetime import timedelta

from django.contrib import messages
from django.db.models import Count, Q
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from accounts.models import User
from bookings.models import Booking, Review
from catalog.models import PortfolioItem, Service
from chatbot.models import ChatMessage, ChatSession
from core.decorators import role_required
from core.utils import audit

from .forms import StaffUserCreateForm

admin_only = role_required("ADMIN")


@admin_only
def dashboard(request):
    users = User.objects.all()
    since = timezone.now() - timedelta(days=30)
    ctx = {
        "user_counts": {
            "clients": users.filter(role=User.Role.CLIENT).count(),
            "owners": users.filter(role=User.Role.OWNER).count(),
            "admins": users.filter(role=User.Role.ADMIN).count(),
            "inactive": users.filter(is_active=False).count(),
        },
        "booking_counts": {
            "total": Booking.objects.count(),
            "pending": Booking.objects.filter(status=Booking.Status.PENDING).count(),
            "accepted": Booking.objects.filter(status=Booking.Status.ACCEPTED).count(),
            "completed": Booking.objects.filter(status=Booking.Status.COMPLETED).count(),
            "last30": Booking.objects.filter(created_at__gte=since).count(),
        },
        "content": {
            "services": Service.objects.count(), "portfolio": PortfolioItem.objects.count(),
            "reviews": Review.objects.count(), "hidden_reviews": Review.objects.filter(is_visible=False).count(),
            "chats": ChatSession.objects.count(), "chat_messages": ChatMessage.objects.count(),
        },
        "recent_users": users.order_by("-date_joined")[:6],
        "recent_bookings": Booking.objects.select_related("client", "service")[:6],
        "active": "dashboard",
    }
    return render(request, "admin_portal/dashboard.html", ctx)


@admin_only
def user_list(request):
    qs = User.objects.all().order_by("-date_joined")
    role = request.GET.get("role", "")
    q = request.GET.get("q", "").strip()
    if role in User.Role.values:
        qs = qs.filter(role=role)
    if q:
        qs = qs.filter(Q(username__icontains=q) | Q(email__icontains=q) | Q(first_name__icontains=q) |
                       Q(last_name__icontains=q))
    qs = qs.annotate(n_bookings=Count("bookings"))

    from core.pagination import paginate
    page, querystring_prefix = paginate(request, qs, per_page=25)
    return render(request, "admin_portal/user_list.html", {
        "users_list": page, "role": role, "q": q, "roles": User.Role.choices,
        "querystring_prefix": querystring_prefix, "active": "users"})


@admin_only
def user_create(request):
    form = StaffUserCreateForm(request.POST or None, can_make_admin=request.user.is_superuser)
    if request.method == "POST" and form.is_valid():
        user = form.save()
        messages.success(request, f"Account '{user.username}' created as {user.get_role_display()}.")
        audit(request.user, "user.create", f"Created account {user.username} as {user.get_role_display()}", target=user, request=request, metadata={"role": user.role})
        return redirect("admin_portal:user_list")
    return render(request, "admin_portal/user_form.html", {"form": form, "active": "users"})


def _can_modify(actor, target):
    """Nobody edits themselves here; only superusers may modify other admins."""
    if actor.pk == target.pk:
        return False, "You can't change your own account here."
    if target.effective_role == "ADMIN" and not actor.is_superuser:
        return False, "Only a superuser can change another admin."
    return True, ""


@admin_only
@require_POST
def user_toggle_active(request, pk):
    target = get_object_or_404(User, pk=pk)
    ok, why = _can_modify(request.user, target)
    if not ok:
        messages.error(request, why)
    else:
        target.is_active = not target.is_active
        target.save(update_fields=["is_active"])
        messages.success(request, f"{target.username} is now {'active' if target.is_active else 'deactivated'}.")
        audit(request.user, "user.activate" if target.is_active else "user.deactivate",
              f"{'Activated' if target.is_active else 'Deactivated'} {target.username}", target=target, request=request)
    return redirect("admin_portal:user_list")


@admin_only
@require_POST
def user_set_role(request, pk):
    target = get_object_or_404(User, pk=pk)
    role = request.POST.get("role")
    ok, why = _can_modify(request.user, target)
    if role not in User.Role.values:
        ok, why = False, "Invalid role."
    elif role == User.Role.ADMIN and not request.user.is_superuser:
        ok, why = False, "Only a superuser can create admins."
    if not ok:
        messages.error(request, why)
    elif target.is_superuser:
        messages.error(request, "Superusers are always admins.")
    else:
        previous = target.role
        target.role = role
        target.save(update_fields=["role"])
        messages.success(request, f"{target.username} is now {target.get_role_display()}.")
        audit(request.user, "user.role_change", f"Changed {target.username} role {previous} -> {role}",
              target=target, request=request, metadata={"previous": previous, "role": role})
    return redirect("admin_portal:user_list")


@admin_only
def booking_list(request):
    qs = Booking.objects.select_related("client", "service")
    status = request.GET.get("status", "")
    if status in Booking.Status.values:
        qs = qs.filter(status=status)
    from core.pagination import paginate
    page, querystring_prefix = paginate(request, qs, per_page=25)
    return render(request, "admin_portal/booking_list.html", {
        "bookings": page, "status": status, "statuses": Booking.Status.choices,
        "querystring_prefix": querystring_prefix, "active": "bookings"})


@admin_only
def review_list(request):
    qs = Review.objects.select_related("client", "service")
    from core.pagination import paginate
    page, querystring_prefix = paginate(request, qs, per_page=25)
    return render(request, "admin_portal/review_list.html", {
        "reviews": page, "querystring_prefix": querystring_prefix, "active": "reviews"})


@admin_only
@require_POST
def review_toggle(request, pk):
    review = get_object_or_404(Review, pk=pk)
    review.is_visible = not review.is_visible
    review.save(update_fields=["is_visible"])
    messages.success(request, "Review is now public." if review.is_visible else "Review hidden.")
    audit(request.user, "review.visibility", f"Review #{review.pk} {'shown' if review.is_visible else 'hidden'}",
          target=review, request=request)
    return redirect("admin_portal:review_list")


@admin_only
@require_POST
def review_delete(request, pk):
    review = get_object_or_404(Review, pk=pk)
    summary = f"Deleted review #{review.pk} ({review.rating}/5 on {review.service.name})"
    review.delete()
    messages.success(request, "Review deleted.")
    audit(request.user, "review.delete", summary, target_type="Review", target_id=str(pk), request=request)
    return redirect("admin_portal:review_list")


@admin_only
def audit_log(request):
    from core.models import AuditLog
    from core.pagination import paginate
    qs = AuditLog.objects.select_related("actor").all()
    action = request.GET.get("action", "").strip()
    if action:
        qs = qs.filter(action=action)
    page, querystring_prefix = paginate(request, qs, per_page=50)
    actions = AuditLog.objects.values_list("action", flat=True).distinct().order_by("action")
    return render(request, "admin_portal/audit_log.html", {
        "entries": page, "action": action, "actions": actions,
        "querystring_prefix": querystring_prefix, "active": "audit"})


@admin_only
@require_POST
def user_delete(request, pk):
    """Permanently delete a user account. Cannot delete self; only superusers can delete admins."""
    target = get_object_or_404(User, pk=pk)
    ok, why = _can_modify(request.user, target)
    if not ok:
        messages.error(request, why)
        return redirect("admin_portal:user_list")
    username = target.username
    role = target.get_role_display()
    target.delete()
    messages.success(request, f"Account '{username}' has been permanently deleted.")
    audit(request.user, "user.delete", f"Deleted account {username} ({role})",
          target_type="User", target_id=str(pk), request=request, metadata={"role": role})
    return redirect("admin_portal:user_list")
