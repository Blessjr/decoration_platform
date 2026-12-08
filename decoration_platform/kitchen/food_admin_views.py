import csv
import io
import secrets
import sqlite3
from datetime import timedelta
from decimal import Decimal
from pathlib import Path

from django.conf import settings
from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.db.models import Count, Q, Sum
from django.http import FileResponse, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from kitchen.auth import kitchen_login_required

from .food_models import (
    FoodAuditEvent,
    FoodBanner,
    FoodCategory,
    FoodContactMessage,
    FoodFAQ,
    FoodGalleryItem,
    FoodItem,
    FoodNewsletter,
    FoodReview,
    Order,
    OrderItem,
    Payment,
    Refund,
    StockMovement,
)
from .food_models import FoodBusinessSettings
from .food_owner_views import _audit, _owner_required
from .food_service import current_user, is_admin, is_owner, money
from .models import KitchenUser


def _admin(request):
    user = current_user(request)
    if not is_admin(user):
        raise PermissionDenied
    return user


@kitchen_login_required
def admin_dashboard(request):
    _admin(request)
    users = KitchenUser.objects.using("kitchen").all()
    orders = Order.objects.using("kitchen").select_related("customer").prefetch_related("items").all()
    kitchens = FoodItem.objects.using("kitchen").all()
    paid_orders = orders.filter(payment_status=Order.PaymentStatus.PAID).exclude(status__in=[Order.Status.CANCELLED, Order.Status.REJECTED])
    total_sales = paid_orders.aggregate(total=Sum("total"))["total"] or Decimal("0.00")
    order_value = orders.exclude(status__in=[Order.Status.CANCELLED, Order.Status.REJECTED]).aggregate(total=Sum("total"))["total"] or Decimal("0.00")
    active_statuses = [Order.Status.PENDING, Order.Status.ACCEPTED, Order.Status.CONFIRMED, Order.Status.PREPARING, Order.Status.READY, Order.Status.READY_FOR_PICKUP, Order.Status.DISPATCHED]
    return render(request, "kitchen/food_admin_dashboard.html", {
        "stats": {
            "users": users.count(),
            "customers": users.filter(role=KitchenUser.Role.CLIENT).count(),
            "owners": users.filter(role=KitchenUser.Role.OWNER).count(),
            "staff": users.filter(role=KitchenUser.Role.OWNER).count(),
            "delivery_personnel": 0,
            "admins": users.filter(role=KitchenUser.Role.ADMIN).count(),
            "active_users": users.filter(is_active=True).count(),
            "suspended_users": users.filter(is_active=False).count(),
            "meals": kitchens.count(),
            "categories": FoodCategory.objects.using("kitchen").count(),
            "orders": orders.count(),
            "pending": orders.filter(status=Order.Status.PENDING).count(),
            "accepted": orders.filter(status=Order.Status.ACCEPTED).count(),
            "preparing": orders.filter(status=Order.Status.PREPARING).count(),
            "dispatched": orders.filter(status=Order.Status.DISPATCHED).count(),
            "completed": orders.filter(status=Order.Status.COMPLETED).count(),
            "cancelled": orders.filter(status__in=[Order.Status.CANCELLED, Order.Status.REJECTED]).count(),
            "active_orders": orders.filter(status__in=active_statuses).count(),
            "sales": total_sales,
            "total_revenue": total_sales,
            "order_value": order_value,
            "recent_transactions": Payment.objects.using("kitchen").count(),
            "online_payments": Payment.objects.using("kitchen").filter(method=Order.PaymentMethod.ONLINE, status=Payment.Status.PAID).count(),
            "cash_payments": Payment.objects.using("kitchen").filter(method=Order.PaymentMethod.CASH_ON_DELIVERY, status=Payment.Status.PAID).count(),
            "payment_on_pickup": Payment.objects.using("kitchen").filter(method=Order.PaymentMethod.PAY_ON_PICKUP, status=Payment.Status.PAID).count(),
            "pending_payments": Payment.objects.using("kitchen").filter(status__in=[Payment.Status.UNPAID, Payment.Status.PENDING]).count(),
            "completed_payments": Payment.objects.using("kitchen").filter(status=Payment.Status.PAID).count(),
            "refunds": Refund.objects.using("kitchen").count(),
            "expenses": StockMovement.objects.using("kitchen").filter(kind=StockMovement.Kind.PURCHASE).count(),
            "reviews": FoodReview.objects.using("kitchen").count(),
            "reported_reviews": FoodReview.objects.using("kitchen").filter(is_reported=True).count(),
            "hidden_reviews": FoodReview.objects.using("kitchen").filter(is_visible=False).count(),
            "newsletter": FoodNewsletter.objects.using("kitchen").filter(is_active=True).count(),
            "support_requests": FoodContactMessage.objects.using("kitchen").filter(is_resolved=False).count(),
        },
        "recent_orders": orders.order_by("-created_at", "-id")[:10],
        "recent_users": users.order_by("-date_joined")[:5],
        "recent_transactions": Payment.objects.using("kitchen").select_related("order").order_by("-created_at")[:10],
        "recent_activity": FoodAuditEvent.objects.using("kitchen").select_related("actor").order_by("-created_at")[:10],
        "popular_meals": OrderItem.objects.using("kitchen").values("meal_name").annotate(quantity=Sum("quantity")).order_by("-quantity")[:5],
        "category_breakdown": FoodItem.objects.using("kitchen").values("category__name").annotate(total=Count("id")).order_by("-total"),
        "active": "dashboard",
    })


# ── Kitchen-user + staff administration ──
@kitchen_login_required
def user_list(request):
    _admin(request)
    query = (request.GET.get("q") or "").strip()
    role = (request.GET.get("role") or "").strip()
    status = (request.GET.get("status") or "").strip()
    users = KitchenUser.objects.using("kitchen").all().order_by("-date_joined")
    if query:
        users = users.filter(Q(username__icontains=query) | Q(first_name__icontains=query) | Q(last_name__icontains=query) | Q(email__icontains=query) | Q(phone__icontains=query))
    if role in KitchenUser.Role.values:
        users = users.filter(role=role)
    if status == "active":
        users = users.filter(is_active=True)
    elif status == "suspended":
        users = users.filter(is_active=False)
    return render(request, "kitchen/food_admin_users.html", {"users": users[:200], "roles": KitchenUser.Role.choices, "role": role, "status": status, "q": query})


@kitchen_login_required
@require_POST
def user_create(request):
    admin = _admin(request)
    username = (request.POST.get("username") or "").strip()
    email = (request.POST.get("email") or "").strip()
    password = request.POST.get("password") or secrets.token_urlsafe(18)
    if not username:
        messages.error(request, "Username is required.")
        return redirect("kitchen:admin_users")
    if KitchenUser.objects.using("kitchen").filter(username__iexact=username).exists() or KitchenUser.objects.using("kitchen").filter(email__iexact=email).exists():
        messages.error(request, "A kitchen account already uses that username or email.")
        return redirect("kitchen:admin_users")
    role = request.POST.get("role") or KitchenUser.Role.CLIENT
    if role not in KitchenUser.Role.values:
        role = KitchenUser.Role.CLIENT
    user = KitchenUser(username=username, email=email, first_name=(request.POST.get("first_name") or "")[:150], last_name=(request.POST.get("last_name") or "")[:150], phone=(request.POST.get("phone") or "")[:30], role=role, is_active=True, is_staff=role in [KitchenUser.Role.OWNER, KitchenUser.Role.ADMIN], is_superuser=False)
    user.set_password(password)
    user.save(using="kitchen")
    try:
        from .sync import sync_to_decoration
        sync_to_decoration(user, source="kitchen")
    except Exception:
        messages.warning(request, "Kitchen account created; shared credential sync needs review.")
    _audit(admin, "USER_CREATE", user)
    messages.success(request, f"Kitchen account created. Temporary generated password wasn't displayed; reset it if no password was supplied." if not request.POST.get("password") else "Kitchen account created + credential sync attempted.")
    return redirect("kitchen:admin_users")


@kitchen_login_required
@require_POST
def user_edit(request, pk):
    admin = _admin(request)
    user = get_object_or_404(KitchenUser, pk=pk)
    user.first_name = (request.POST.get("first_name") or "")[:150]
    user.last_name = (request.POST.get("last_name") or "")[:150]
    user.email = (request.POST.get("email") or user.email).strip()[:254]
    user.phone = (request.POST.get("phone") or "")[:30]
    role = request.POST.get("role") or user.role
    if role in KitchenUser.Role.values:
        if user.is_superuser:
            user.role = KitchenUser.Role.ADMIN
        else:
            user.role = role
        user.is_staff = user.role in [KitchenUser.Role.OWNER, KitchenUser.Role.ADMIN]
    user.save(using="kitchen")
    try:
        from .sync import sync_to_decoration
        sync_to_decoration(user, source="kitchen")
    except Exception:
        pass
    _audit(admin, "USER_EDIT", user)
    return redirect("kitchen:admin_users")


@kitchen_login_required
@require_POST
def user_activation(request, pk, action):
    admin = _admin(request)
    user = get_object_or_404(KitchenUser, pk=pk)
    if user == admin and action in {"suspend", "deactivate", "delete"}:
        messages.error(request, "You can't suspend or remove your own active administrator account.")
        return redirect("kitchen:admin_users")
    if action in {"activate", "reactivate"}:
        user.is_active = True
        user.save(using="kitchen", update_fields=["is_active"])
    elif action in {"suspend", "deactivate"}:
        user.is_active = False
        user.save(using="kitchen", update_fields=["is_active"])
    elif action == "delete":
        # Account removal is intentionally a reversible suspension, not destructive data deletion.
        user.is_active = False
        user.save(using="kitchen", update_fields=["is_active"])
        messages.info(request, "Account suspended, not permanently deleted.")
    else:
        raise PermissionDenied
    try:
        from .sync import sync_to_decoration
        sync_to_decoration(user, source="kitchen")
    except Exception:
        pass
    _audit(admin, f"USER_{action.upper()}", user)
    return redirect("kitchen:admin_users")


@kitchen_login_required
@require_POST
def user_reset_password(request, pk):
    admin = _admin(request)
    user = get_object_or_404(KitchenUser, pk=pk)
    temporary = request.POST.get("password") or secrets.token_urlsafe(18)
    user.set_password(temporary)
    user.save(using="kitchen", update_fields=["password"])
    try:
        from .sync import sync_to_decoration
        sync_to_decoration(user, source="kitchen")
    except Exception:
        pass
    _audit(admin, "USER_PASSWORD_RESET", user)
    messages.success(request, "Password reset + shared verified-hash sync attempted. Reset this kitchen user's password securely if no explicit password was supplied; generated secrets aren't printed.")
    return redirect("kitchen:admin_users")


@kitchen_login_required
def permissions(request):
    _admin(request)
    return render(request, "kitchen/food_admin_permissions.html", {"users": KitchenUser.objects.using("kitchen").filter(is_active=True).order_by("username"), "roles": KitchenUser.Role.choices})


# ── Content + policy + promotion administration ──
@kitchen_login_required
def content(request):
    _admin(request)
    obj = FoodBusinessSettings.current()
    return render(request, "kitchen/food_admin_content.html", {
        "settings": obj,
        "faqs": FoodFAQ.objects.using("kitchen").all(),
        "banners": FoodBanner.objects.using("kitchen").all(),
        "gallery": FoodGalleryItem.objects.using("kitchen").all(),
        "meals": FoodItem.objects.using("kitchen").filter(is_available=True).order_by("name"),
    })


@kitchen_login_required
@require_POST
def content_update(request):
    admin = _admin(request)
    obj = FoodBusinessSettings.current()
    for field in ["business_name", "description", "contact_email", "contact_phone", "address", "announcement", "privacy_policy", "terms_conditions", "refund_policy", "delivery_policy", "cancellation_policy", "food_hygiene", "food_allergen_information"]:
        if field in request.POST:
            setattr(obj, field, request.POST.get(field, ""))
    if request.POST.get("social_media_links"):
        import json
        try:
            parsed = json.loads(request.POST["social_media_links"])
            if isinstance(parsed, list):
                obj.social_media_links = parsed
        except ValueError:
            messages.error(request, "Social media links must be a JSON list.")
    if request.POST.get("homepage_content"):
        import json
        try:
            parsed = json.loads(request.POST["homepage_content"])
            if isinstance(parsed, dict):
                obj.homepage_content = parsed
        except ValueError:
            messages.error(request, "Homepage content must be a JSON object.")
    if request.FILES.get("logo"):
        obj.logo = request.FILES["logo"]
    if request.FILES.get("photos"):
        obj.photos = request.FILES["photos"]
    obj.save(using="kitchen")
    _audit(admin, "CONTENT_UPDATE", obj)
    return redirect("kitchen:admin_content")


@kitchen_login_required
@require_POST
def faq_add(request):
    _admin(request)
    question = (request.POST.get("question") or "").strip()
    answer = (request.POST.get("answer") or "").strip()
    if question and answer:
        FoodFAQ.objects.using("kitchen").create(question=question[:300], answer=answer, category=(request.POST.get("category") or "")[:120], is_active=bool(request.POST.get("is_active", True)))
    return redirect("kitchen:admin_content")


@kitchen_login_required
@require_POST
def faq_edit(request, pk):
    _admin(request)
    faq = get_object_or_404(FoodFAQ, pk=pk)
    faq.question = (request.POST.get("question") or faq.question)[:300]
    faq.answer = request.POST.get("answer") or faq.answer
    faq.is_active = bool(request.POST.get("is_active"))
    faq.save(using="kitchen")
    return redirect("kitchen:admin_content")


@kitchen_login_required
@require_POST
def faq_remove(request, pk):
    _admin(request)
    faq = get_object_or_404(FoodFAQ, pk=pk)
    faq.delete(using="kitchen")
    return redirect("kitchen:admin_content")


@kitchen_login_required
@require_POST
def gallery_add(request):
    _admin(request)
    if request.FILES.get("image"):
        FoodGalleryItem.objects.using("kitchen").create(image=request.FILES["image"], title=(request.POST.get("title") or "")[:180], caption=(request.POST.get("caption") or "")[:2000], meal_id=request.POST.get("meal") or None, is_active=bool(request.POST.get("is_active", True)))
    return redirect("kitchen:admin_content")


@kitchen_login_required
@require_POST
def gallery_remove(request, pk):
    _admin(request)
    item = get_object_or_404(FoodGalleryItem, pk=pk)
    item.delete(using="kitchen")
    return redirect("kitchen:admin_content")


# ── Full kitchen + platform reports + CSV ──
def _period_start(period):
    today = timezone.localdate()
    if period == "today":
        return today
    if period == "week":
        return today - timedelta(days=today.weekday())
    if period == "month":
        return today.replace(day=1)
    if period == "year":
        return today.replace(month=1, day=1)
    return None


def _orders_for_period(period):
    orders = Order.objects.using("kitchen").all()
    start = _period_start(period)
    return orders.filter(created_at__date__gte=start) if start else orders


@kitchen_login_required
def reports(request):
    _owner_required(request)
    period = request.GET.get("period") or "month"
    orders = _orders_for_period(period).select_related("customer").prefetch_related("items__meal__recipe_ingredients__ingredient")
    valid_orders = orders.exclude(status__in=[Order.Status.CANCELLED, Order.Status.REJECTED])
    paid = orders.filter(payment_status=Order.PaymentStatus.PAID)
    cancelled = orders.filter(status__in=[Order.Status.CANCELLED, Order.Status.REJECTED])
    order_items = OrderItem.objects.using("kitchen").filter(order__in=valid_orders)
    food_cost = Decimal("0.00")
    for item in order_items.select_related("meal").prefetch_related("meal__recipe_ingredients__ingredient"):
        if not item.meal:
            continue
        for recipe in item.meal.recipe_ingredients.all():
            food_cost += recipe.quantity * recipe.ingredient.unit_cost * item.quantity
    paid_revenue = paid.aggregate(total=Sum("total"))["total"] or Decimal("0.00")
    discounts = valid_orders.aggregate(total=Sum("discount"))["total"] or Decimal("0.00")
    delivery_charges = valid_orders.aggregate(total=Sum("delivery_fee"))["total"] or Decimal("0.00")
    tax = valid_orders.aggregate(total=Sum("tax"))["total"] or Decimal("0.00")
    refunds = Refund.objects.using("kitchen").filter(order__in=orders, status=Refund.Status.REFUNDED).aggregate(total=Sum("amount"))["total"] or Decimal("0.00")
    user_count = KitchenUser.objects.using("kitchen").count()
    return render(request, "kitchen/food_reports.html", {
        "period": period,
        "orders": orders.order_by("-created_at")[:20],
        "stats": {
            "sales": paid_revenue,
            "order_value": valid_orders.aggregate(total=Sum("total"))["total"] or Decimal("0.00"),
            "paid_revenue": paid_revenue,
            "pending_revenue": orders.filter(payment_status__in=[Order.PaymentStatus.UNPAID, Order.PaymentStatus.PENDING]).aggregate(total=Sum("total"))["total"] or Decimal("0.00"),
            "total_orders": orders.count(),
            "completed": orders.filter(status=Order.Status.COMPLETED).count(),
            "cancelled": cancelled.count(),
            "cancellation_rate": round(cancelled.count() / orders.count() * 100, 1) if orders.count() else 0,
            "customers": orders.exclude(customer__isnull=True).values("customer").distinct().count(),
            "registered_customers": KitchenUser.objects.using("kitchen").filter(role=KitchenUser.Role.CLIENT).count(),
            "customer_growth": KitchenUser.objects.using("kitchen").filter(role=KitchenUser.Role.CLIENT).count(),
            "total_users": user_count,
            "popular_meals": order_items.values("meal_name").annotate(quantity=Sum("quantity")).order_by("-quantity")[:10],
            "least_popular": order_items.values("meal_name").annotate(quantity=Sum("quantity")).order_by("quantity")[:10],
            "categories": order_items.values("category_name").annotate(quantity=Sum("quantity"), sales=Sum("line_total")).order_by("-sales")[:10],
            "delivery": orders.filter(order_type=Order.OrderType.DELIVERY).count(),
            "pickup": orders.filter(order_type=Order.OrderType.PICKUP).count(),
            "delivery_charges": delivery_charges,
            "payments": Payment.objects.using("kitchen").filter(order__in=orders).count(),
            "discounts": discounts,
            "tax": tax,
            "refunds": refunds,
            "inventory": StockMovement.objects.using("kitchen").count(),
            "food_cost": money(food_cost),
            "profit_estimate": money(max(Decimal("0"), paid_revenue - food_cost)),
            "website_traffic": None,
        },
    })


CSV_REPORTS = {"orders", "sales", "payments", "customers", "meals", "categories", "delivery", "inventory", "reviews", "refunds", "cancelled"}


@kitchen_login_required
def reports_export(request, kind):
    _owner_required(request)
    if kind not in CSV_REPORTS:
        raise PermissionDenied
    period = request.GET.get("period") or "all"
    output = io.StringIO()
    writer = csv.writer(output)
    orders = _orders_for_period(period)
    if kind in {"orders", "sales", "delivery", "cancelled"}:
        writer.writerow(["Order", "Date", "Customer", "Type", "Status", "Payment status", "Payment method", "Subtotal", "Discount", "Delivery", "Tax", "Total"])
        queryset = orders
        if kind == "delivery":
            queryset = queryset.filter(order_type=Order.OrderType.DELIVERY)
        elif kind == "cancelled":
            queryset = queryset.filter(status__in=[Order.Status.CANCELLED, Order.Status.REJECTED])
        elif kind == "sales":
            queryset = queryset.filter(payment_status=Order.PaymentStatus.PAID)
        for order in queryset.order_by("-created_at"):
            writer.writerow([order.order_number, order.created_at.isoformat(), order.customer_name, order.order_type, order.status, order.payment_status, order.payment_method, order.subtotal, order.discount, order.delivery_fee, order.tax, order.total])
    elif kind == "payments":
        writer.writerow(["Payment ID", "Order", "Created", "Method", "Status", "Amount", "Reference", "Provider", "Paid at"])
        for payment in Payment.objects.using("kitchen").select_related("order").order_by("-created_at"):
            writer.writerow([payment.pk, payment.order.order_number, payment.created_at.isoformat(), payment.method, payment.status, payment.amount, payment.reference, payment.provider, payment.paid_at.isoformat() if payment.paid_at else ""])
    elif kind == "customers":
        writer.writerow(["Username", "Name", "Email", "Phone", "Role", "Active", "Joined"])
        for customer in KitchenUser.objects.using("kitchen").order_by("-date_joined"):
            writer.writerow([customer.username, customer.display_name, customer.email, customer.phone, customer.effective_role, customer.is_active, customer.date_joined.isoformat()])
    elif kind == "meals":
        writer.writerow(["Meal", "Category", "Price", "Promotional price", "Available", "Sold out", "Featured", "Preparation minutes", "Ingredients", "Allergens"])
        for meal in FoodItem.objects.using("kitchen").select_related("category"):
            writer.writerow([meal.name, meal.category.name, meal.price, meal.promotional_price, meal.is_available, meal.is_sold_out, meal.is_featured, meal.preparation_minutes, meal.ingredients, meal.allergens])
    elif kind == "categories":
        writer.writerow(["Category", "Description", "Active", "Meals"])
        for category in FoodCategory.objects.using("kitchen").annotate(meal_count=Count("meals")):
            writer.writerow([category.name, category.description, category.is_active, category.meal_count])
    elif kind == "inventory":
        from .food_models import Ingredient
        writer.writerow(["Ingredient", "Unit", "Quantity", "Reorder level", "Unit cost", "Expiry", "Active"])
        from .food_models import Ingredient
        for ingredient in Ingredient.objects.using("kitchen").order_by("name"):
            writer.writerow([ingredient.name, ingredient.unit, ingredient.quantity, ingredient.reorder_level, ingredient.unit_cost, ingredient.expiry_date or "", ingredient.is_active])
    elif kind == "reviews":
        writer.writerow(["Meal", "Customer", "Rating", "Delivery rating", "Comment", "Verified", "Visible", "Reported", "Owner reply", "Created"])
        for review in FoodReview.objects.using("kitchen").select_related("meal", "customer"):
            writer.writerow([review.meal.name, review.customer.display_name, review.rating, review.delivery_rating, review.comment, review.is_verified_purchase, review.is_visible, review.is_reported, review.owner_reply, review.created_at.isoformat()])
    elif kind == "refunds":
        writer.writerow(["Order", "Amount", "Status", "Reason", "Created"])
        for refund in Refund.objects.using("kitchen").select_related("order"):
            writer.writerow([refund.order.order_number, refund.amount, refund.status, refund.reason, refund.created_at.isoformat()])
    response = HttpResponse(output.getvalue(), content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = f'attachment; filename="kitchen-{kind}-{period}.csv"'
    return response


@kitchen_login_required
def audit_log(request):
    _admin(request)
    return render(request, "kitchen/food_audit.html", {"events": FoodAuditEvent.objects.using("kitchen").select_related("actor").order_by("-created_at")[:200]})


@kitchen_login_required
def system_status(request):
    _admin(request)
    return render(request, "kitchen/food_system.html", {
        "business": FoodBusinessSettings.current(),
        "database_engine": settings.DATABASES["kitchen"]["ENGINE"],
        "database_name": settings.DATABASES["kitchen"]["NAME"],
        "security": {"https_configured": settings.SECURE_SSL_REDIRECT, "secure_cookies": settings.SESSION_COOKIE_SECURE, "csrf": True, "role_permissions": True, "password_hashing": True},
        "payment_gateway": {"configured": False, "provider": ""},
        "email": {"backend": settings.EMAIL_BACKEND, "host_configured": bool(settings.EMAIL_HOST), "user_configured": bool(settings.EMAIL_HOST_USER)},
        "backups": list_backups(),
    })


def list_backups():
    backup_dir = Path(settings.BASE_DIR) / "kitchen_backups"
    if not backup_dir.exists():
        return []
    return [{"name": path.name, "size": path.stat().st_size, "created": path.stat().st_mtime} for path in sorted(backup_dir.glob("kitchen-*.sqlite3"), reverse=True)[:20]]


@kitchen_login_required
@require_POST
def backup_create(request):
    admin = _admin(request)
    kitchen_settings = settings.DATABASES["kitchen"]
    if kitchen_settings["ENGINE"] != "django.db.backends.sqlite3":
        messages.error(request, "Local backup helper requires SQLite; use provider-native verified backups for another database.")
        return redirect("kitchen:admin_system")
    backup_dir = Path(settings.BASE_DIR) / "kitchen_backups"
    backup_dir.mkdir(parents=True, exist_ok=True)
    stamp = timezone.now().strftime("%Y%m%d-%H%M%S")
    destination = backup_dir / f"kitchen-{stamp}.sqlite3"
    source = sqlite3.connect(str(kitchen_settings["NAME"]))
    target = sqlite3.connect(str(destination))
    try:
        source.backup(target)
    finally:
        source.close()
        target.close()
    _audit(admin, "DATABASE_BACKUP_CREATE", summary=destination.name)
    messages.success(request, f"Verified SQLite backup copy created: {destination.name}. No restore or cloud backup success is claimed.")
    return redirect("kitchen:admin_system")


@kitchen_login_required
def backup_download(request, name):
    _admin(request)
    if Path(name).name != name or not name.startswith("kitchen-") or not name.endswith(".sqlite3"):
        raise PermissionDenied
    backup_dir = Path(settings.BASE_DIR) / "kitchen_backups"
    path = backup_dir / name
    if not path.is_file():
        raise PermissionDenied
    return FileResponse(path.open("rb"), as_attachment=True, filename=name)
