from datetime import timedelta
from decimal import Decimal

from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import Avg, Count, F, Q, Sum
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from kitchen.auth import kitchen_login_required

from .food_forms import FoodCategoryForm, FoodMealForm
from .food_models import (
    DeliveryAssignment,
    Discount,
    FoodBanner,
    FoodBusinessSettings,
    FoodCategory,
    FoodContactMessage,
    FoodExtra,
    FoodFAQ,
    FoodItem,
    FoodReview,
    FoodVariation,
    Ingredient,
    Invoice,
    Order,
    OrderItem,
    Payment,
    RecipeIngredient,
    Refund,
    StockMovement,
    Supplier,
)
from .food_service import change_order_status, current_user, is_admin, is_owner, money
from .models import KitchenNotification, KitchenUser


def _user(request):
    return current_user(request)


def _owner_required(request):
    user = current_user(request)
    if not is_owner(user):
        raise PermissionDenied
    return user


def _admin_required(request):
    user = current_user(request)
    if not is_admin(user):
        raise PermissionDenied
    return user


def _audit(user, action, obj=None, summary=""):
    from .food_models import FoodAuditEvent
    FoodAuditEvent.objects.create(actor=user, action=action, object_type=obj.__class__.__name__ if obj else "", object_id=str(obj.pk) if obj and obj.pk else "", summary=summary[:2000])


@kitchen_login_required
def owner_dashboard(request):
    user = _owner_required(request)
    now = timezone.now()
    today = now.date()
    week_start = today - timedelta(days=today.weekday())
    month_start = today.replace(day=1)
    year_start = today.replace(month=1, day=1)
    kitchens = FoodItem.objects.all()
    orders = Order.objects.select_related("customer").prefetch_related("items")
    active_orders = orders.exclude(status__in=[Order.Status.CANCELLED, Order.Status.REJECTED, Order.Status.COMPLETED])
    paid_orders = orders.filter(payment_status=Order.PaymentStatus.PAID).exclude(status__in=[Order.Status.CANCELLED, Order.Status.REJECTED])
    pending_payments = orders.filter(payment_status__in=[Order.PaymentStatus.UNPAID, Order.PaymentStatus.PENDING, Order.PaymentStatus.FAILED]).exclude(status__in=[Order.Status.CANCELLED, Order.Status.REJECTED])
    total_revenue = paid_orders.aggregate(total=Sum("total"))["total"] or Decimal("0.00")
    order_value = orders.exclude(status__in=[Order.Status.CANCELLED, Order.Status.REJECTED]).aggregate(total=Sum("total"))["total"] or Decimal("0.00")
    customer_ids = orders.exclude(customer__isnull=True).values_list("customer", flat=True).distinct()
    popular = OrderItem.objects.exclude(order__status__in=[Order.Status.CANCELLED, Order.Status.REJECTED]).values("meal_name").annotate(quantity=Sum("quantity"), sales=Sum("line_total"), orders=Count("order", distinct=True)).order_by("-quantity")[:5]
    recent_transactions = Payment.objects.select_related("order").order_by("-created_at")[:8]
    inventory = Ingredient.objects.all()
    return render(request, "kitchen/food_owner_dashboard.html", {
        "stats": {
            "revenue": total_revenue,
            "total_revenue": total_revenue,
            "today_revenue": paid_orders.filter(created_at__date=today).aggregate(total=Sum("total"))["total"] or Decimal("0.00"),
            "weekly_revenue": paid_orders.filter(created_at__date__gte=week_start).aggregate(total=Sum("total"))["total"] or Decimal("0.00"),
            "monthly_revenue": paid_orders.filter(created_at__date__gte=month_start).aggregate(total=Sum("total"))["total"] or Decimal("0.00"),
            "yearly_revenue": paid_orders.filter(created_at__date__gte=year_start).aggregate(total=Sum("total"))["total"] or Decimal("0.00"),
            "order_value": order_value,
            "total_orders": orders.count(),
            "new_orders": orders.filter(status=Order.Status.PENDING).count(),
            "pending": orders.filter(status=Order.Status.PENDING).count(),
            "accepted": orders.filter(status=Order.Status.ACCEPTED).count(),
            "confirmed": orders.filter(status=Order.Status.CONFIRMED).count(),
            "preparing": orders.filter(status=Order.Status.PREPARING).count(),
            "ready": orders.filter(status__in=[Order.Status.READY, Order.Status.READY_FOR_PICKUP]).count(),
            "dispatched": orders.filter(status=Order.Status.DISPATCHED).count(),
            "completed": orders.filter(status=Order.Status.COMPLETED).count(),
            "cancelled": orders.filter(status__in=[Order.Status.CANCELLED, Order.Status.REJECTED]).count(),
            "customers": KitchenUser.objects.filter(role=KitchenUser.Role.CLIENT).count(),
            "ordered_customers": len(set(customer_ids)),
            "meals": kitchens.count(),
            "available_meals": kitchens.filter(is_available=True, is_sold_out=False).count(),
            "sold_out": kitchens.filter(is_sold_out=True).count(),
            "categories": FoodCategory.objects.count(),
            "online_payments": orders.filter(payment_status=Order.PaymentStatus.PAID, payment_method=Order.PaymentMethod.ONLINE).count(),
            "cash_payments": orders.filter(payment_status=Order.PaymentStatus.PAID, payment_method=Order.PaymentMethod.CASH_ON_DELIVERY).count(),
            "pay_on_pickup": orders.filter(payment_status=Order.PaymentStatus.PAID, payment_method=Order.PaymentMethod.PAY_ON_PICKUP).count(),
            "pending_payments": pending_payments.count(),
            "pending_payment_value": pending_payments.aggregate(total=Sum("total"))["total"] or Decimal("0.00"),
            "completed_transactions": Payment.objects.filter(status=Payment.Status.PAID).count(),
            "refunds": Refund.objects.count(),
            "refunded": Refund.objects.filter(status=Refund.Status.REFUNDED).aggregate(total=Sum("amount"))["total"] or Decimal("0.00"),
            "delivery_charges": orders.aggregate(total=Sum("delivery_fee"))["total"] or Decimal("0.00"),
            "reviews": FoodReview.objects.count(),
            "rating": FoodReview.objects.aggregate(avg=Avg("rating"))["avg"],
        },
        "recent_orders": orders.order_by("-created_at")[:8],
        "pending_requests": orders.filter(status=Order.Status.PENDING).order_by("created_at")[:5],
        "upcoming": orders.filter(scheduled_for__isnull=False, scheduled_for__gte=now).order_by("scheduled_for")[:5],
        "recent_transactions": recent_transactions,
        "recent_customers": KitchenUser.objects.order_by("-date_joined")[:5],
        "popular_meals": popular,
        "best_selling": popular,
        "recent_reviews": FoodReview.objects.select_related("meal", "customer").order_by("-created_at")[:5],
        "low_stock": inventory.filter(quantity__lte=F("reorder_level"))[:8],
        "inventory": inventory[:8],
        "active": "dashboard",
        "is_admin": is_admin(user),
    })


# ── Meal + category management ──
@kitchen_login_required
def meal_list(request):
    _owner_required(request)
    meals = FoodItem.objects.select_related("category").annotate(order_count=Count("order_items")).order_by("name")
    query = (request.GET.get("q") or "").strip()
    if query:
        meals = meals.filter(Q(name__icontains=query) | Q(ingredients__icontains=query))
    return render(request, "kitchen/food_meal_list.html", {"meals": meals, "q": query})


@kitchen_login_required
def meal_form(request, pk=None):
    _owner_required(request)
    instance = get_object_or_404(FoodItem, pk=pk) if pk else None
    form = FoodMealForm(request.POST or None, request.FILES or None, instance=instance)
    if request.method == "POST" and form.is_valid():
        meal = form.save(commit=False)
        if not meal.slug:
            from django.utils.text import slugify
            meal.slug = slugify(meal.name)[:220]
        meal.save()
        form.save_m2m()
        messages.success(request, "Meal saved.")
        return redirect("kitchen:owner_meals")
    return render(request, "kitchen/food_meal_form.html", {"form": form, "meal": instance, "variations": instance.variations.all() if instance else [], "extra_choices": FoodExtra.objects.filter(is_available=True)})


@kitchen_login_required
@require_POST
def meal_delete(request, pk):
    user = _owner_required(request)
    meal = get_object_or_404(FoodItem, pk=pk)
    if meal.order_items.exists():
        meal.is_available = False
        meal.save( update_fields=["is_available", "updated_at"])
        messages.info(request, "Meal has orders; it was marked unavailable instead of deleted.")
    else:
        name = meal.name
        meal.delete()
        _audit(user, "MEAL_DELETE", summary=name)
        messages.success(request, "Meal deleted.")
    return redirect("kitchen:owner_meals")


@kitchen_login_required
@require_POST
def meal_toggle(request, pk, field):
    _owner_required(request)
    meal = get_object_or_404(FoodItem, pk=pk)
    allowed = {"available": "is_available", "sold_out": "is_sold_out", "featured": "is_featured", "best_selling": "is_best_selling", "chef_special": "is_chef_special"}
    if field not in allowed:
        raise PermissionDenied
    attribute = allowed[field]
    setattr(meal, attribute, not getattr(meal, attribute))
    meal.save( update_fields=[attribute, "updated_at"])
    return redirect(request.POST.get("next") or reverse("kitchen:owner_meals"))


@kitchen_login_required
def category_list(request):
    _owner_required(request)
    categories = FoodCategory.objects.annotate(meal_count=Count("meals")).order_by("ordering", "name")
    form = FoodCategoryForm(request.POST or None, request.FILES or None)
    if request.method == "POST" and form.is_valid():
        form.save(commit=False).save()
        messages.success(request, "Category added.")
        return redirect("kitchen:owner_categories")
    return render(request, "kitchen/food_category_list.html", {"categories": categories, "form": form})


@kitchen_login_required
def category_form(request, pk):
    _owner_required(request)
    instance = get_object_or_404(FoodCategory, pk=pk)
    form = FoodCategoryForm(request.POST or None, request.FILES or None, instance=instance)
    if request.method == "POST" and form.is_valid():
        form.save(commit=False).save()
        messages.success(request, "Category updated.")
        return redirect("kitchen:owner_categories")
    return render(request, "kitchen/food_category_form.html", {"form": form, "kitchen_category": instance})


@kitchen_login_required
@require_POST
def category_delete(request, pk):
    _owner_required(request)
    category = get_object_or_404(FoodCategory, pk=pk)
    if category.meals.exists():
        category.is_active = False
        category.save( update_fields=["is_active", "updated_at"])
        messages.info(request, "Category has meals; it was deactivated instead of deleted.")
    else:
        category.delete()
        messages.success(request, "Category deleted.")
    return redirect("kitchen:owner_categories")


@kitchen_login_required
@require_POST
def variation_add(request, pk):
    _owner_required(request)
    meal = get_object_or_404(FoodItem, pk=pk)
    name = (request.POST.get("name") or "").strip()
    if not name:
        messages.error(request, "Variation name is required.")
    else:
        try:
            adjustment = Decimal(request.POST.get("price_adjustment") or "0")
        except ArithmeticError:
            adjustment = Decimal("0")
        FoodVariation.objects.create(meal=meal, name=name[:120], price_adjustment=adjustment, is_available=bool(request.POST.get("is_available", True)))
        messages.success(request, "Meal size / variation added.")
    return redirect("kitchen:owner_meal_edit", pk=meal.pk)


@kitchen_login_required
@require_POST
def variation_remove(request, pk):
    _owner_required(request)
    variation = get_object_or_404(FoodVariation, pk=pk)
    meal_pk = variation.meal_id
    variation.delete()
    return redirect("kitchen:owner_meal_edit", pk=meal_pk)


@kitchen_login_required
@require_POST
def extra_add(request):
    _owner_required(request)
    name = (request.POST.get("name") or "").strip()
    kind = request.POST.get("kind") or FoodExtra.Kind.EXTRA
    if kind not in FoodExtra.Kind.values:
        kind = FoodExtra.Kind.EXTRA
    if name:
        try:
            price = max(Decimal("0"), Decimal(request.POST.get("price") or "0"))
        except ArithmeticError:
            price = Decimal("0")
        FoodExtra.objects.get_or_create(name=name[:120], kind=kind, defaults={"price": price})
    return redirect(request.POST.get("next") or reverse("kitchen:owner_meals"))


@kitchen_login_required
@require_POST
def extra_attach(request, pk):
    _owner_required(request)
    meal = get_object_or_404(FoodItem, pk=pk)
    extra_ids = request.POST.getlist("extra_ids")
    meal.extras.set(FoodExtra.objects.filter(pk__in=extra_ids, is_available=True))
    return redirect("kitchen:owner_meal_edit", pk=meal.pk)


# ── Orders ──
@kitchen_login_required
def order_list(request):
    _owner_required(request)
    orders = Order.objects.select_related("customer").prefetch_related("items").all()
    status = (request.GET.get("status") or "").strip()
    query = (request.GET.get("q") or "").strip()
    order_type = (request.GET.get("order_type") or "").strip()
    date = (request.GET.get("date") or "").strip()
    if status in Order.Status.values:
        orders = orders.filter(status=status)
    if order_type in Order.OrderType.values:
        orders = orders.filter(order_type=order_type)
    if query:
        orders = orders.filter(Q(order_number__icontains=query) | Q(customer_name__icontains=query) | Q(customer_email__icontains=query) | Q(items__meal_name__icontains=query) | Q(customer__username__icontains=query)).distinct()
    if date:
        orders = orders.filter(created_at__date=date)
    page = orders.order_by("-created_at", "-id")
    return render(request, "kitchen/food_owner_orders.html", {"orders": page[:100], "statuses": Order.Status.choices, "status": status, "q": query, "order_type": order_type, "date": date})


@kitchen_login_required
def order_detail(request, order_number):
    user = _owner_required(request)
    order = get_object_or_404(Order.objects.select_related("customer", "delivery_zone", "assigned_staff").prefetch_related("items", "status_history", "payments", "invoice", "refunds", "reviews", "delivery_assignment"), order_number=order_number)
    staff = KitchenUser.objects.filter(is_active=True, role__in=[KitchenUser.Role.OWNER, KitchenUser.Role.ADMIN]).order_by("username")
    return render(request, "kitchen/food_owner_order_detail.html", {"order": order, "staff": staff, "user": user, "is_admin": is_admin(user)})


@kitchen_login_required
@require_POST
def order_action(request, order_number, action):
    user = _owner_required(request)
    order = get_object_or_404(Order, order_number=order_number)
    response = (request.POST.get("owner_response") or request.POST.get("note") or "").strip()[:2000]
    transitions = {
        "accept": Order.Status.ACCEPTED,
        "reject": Order.Status.REJECTED,
        "confirm": Order.Status.CONFIRMED,
        "preparing": Order.Status.PREPARING,
        "ready": Order.Status.READY_FOR_PICKUP if order.order_type == Order.OrderType.PICKUP else Order.Status.READY,
        "dispatch": Order.Status.DISPATCHED,
        "complete": Order.Status.COMPLETED,
        "cancel": Order.Status.CANCELLED,
    }
    if action == "accept":
        action = "accept"
    if action not in transitions:
        raise PermissionDenied
    order.owner_response = response or order.owner_response
    order.save( update_fields=["owner_response", "updated_at"])
    payment_status = None
    if action == "complete" and order.payment_method in (Order.PaymentMethod.CASH_ON_DELIVERY, Order.PaymentMethod.PAY_ON_PICKUP):
        # Completion doesn't itself prove payment; payment remains separately recorded.
        payment_status = None
    change_order_status(order, transitions[action], user=user, note=response, payment_status=payment_status, save_fields=["status", "payment_status", "cancellation_reason", "owner_response", "updated_at"])
    _audit(user, f"ORDER_{action.upper()}", order, response)
    messages.success(request, f"Order {order.order_number}: {order.get_status_display()}.")
    return redirect("kitchen:owner_order_detail", order_number=order.order_number)


@kitchen_login_required
@require_POST
def order_reschedule(request, order_number):
    from django.utils.dateparse import parse_datetime

    from .food_models import OrderStatusHistory
    from .food_service import notify_order
    user = _owner_required(request)
    order = get_object_or_404(Order, order_number=order_number)
    raw_value = (request.POST.get("scheduled_for") or "").strip()
    scheduled_for = parse_datetime(raw_value) if raw_value else None
    if scheduled_for is None:
        messages.error(request, "Choose a valid future scheduled time.")
    else:
        if timezone.is_naive(scheduled_for):
            scheduled_for = timezone.make_aware(scheduled_for)
        if scheduled_for < timezone.now():
            messages.error(request, "Choose a future scheduled time.")
            return redirect("kitchen:owner_order_detail", order_number=order.order_number)
        order.scheduled_for = scheduled_for
        order.save( update_fields=["scheduled_for", "updated_at"])
        OrderStatusHistory.objects.create(order=order, status=order.status, note=f"Scheduled time rescheduled to {scheduled_for.isoformat()}", changed_by=user)
        notify_order(order, f"Order {order.order_number} scheduled time updated.", reverse("kitchen:order_detail", args=[order.order_number]))
        messages.success(request, "Order scheduled time rescheduled + customer notified in-app.")
    return redirect("kitchen:owner_order_detail", order_number=order.order_number)


@kitchen_login_required
@require_POST
def order_assign(request, order_number):
    user = _owner_required(request)
    order = get_object_or_404(Order, order_number=order_number)
    staff_id = request.POST.get("assigned_staff") or request.POST.get("delivery_personnel") or None
    staff = KitchenUser.objects.filter(pk=staff_id, is_active=True).first() if staff_id else None
    order.assigned_staff = staff
    order.save( update_fields=["assigned_staff", "updated_at"])
    if order.order_type == Order.OrderType.DELIVERY:
        assignment, _ = DeliveryAssignment.objects.get_or_create(order=order)
        assignment.delivery_personnel = staff
        assignment.notes = (request.POST.get("notes") or assignment.notes)[:2000]
        assignment.save()
    messages.success(request, "Order assignment updated.")
    return redirect("kitchen:owner_order_detail", order_number=order.order_number)


@kitchen_login_required
@require_POST
def delivery_update(request, order_number):
    user = _owner_required(request)
    order = get_object_or_404(Order, order_number=order_number, order_type=Order.OrderType.DELIVERY)
    assignment, _ = DeliveryAssignment.objects.get_or_create(order=order)
    status = request.POST.get("status") or assignment.status
    if status not in DeliveryAssignment.Status.values:
        raise PermissionDenied
    assignment.status = status
    if status in (DeliveryAssignment.Status.PICKED_UP, DeliveryAssignment.Status.ON_THE_WAY, DeliveryAssignment.Status.DELIVERED) and assignment.picked_up_at is None:
        assignment.picked_up_at = timezone.now()
    if status == DeliveryAssignment.Status.DELIVERED:
        assignment.delivered_at = timezone.now()
    for field in ("cash_collected", "delivery_earnings"):
        if request.POST.get(field, "") == "":
            continue
        try:
            setattr(assignment, field, max(Decimal("0"), Decimal(request.POST.get(field) or "0")))
        except ArithmeticError:
            messages.error(request, f"{field.replace('_', ' ')} must be numeric.")
    assignment.notes = (request.POST.get("notes") or assignment.notes)[:2000]
    assignment.save()
    if status == DeliveryAssignment.Status.ON_THE_WAY and order.status in (Order.Status.READY, Order.Status.ACCEPTED, Order.Status.CONFIRMED):
        change_order_status(order, Order.Status.DISPATCHED, user=user, note="Delivery picked up / on the way")
    _audit(user, f"DELIVERY_{status}", order)
    messages.success(request, "Delivery progress + recorded cash + earnings updated. No external live tracking + payment transfer + driver confirmation is claimed.")
    return redirect("kitchen:owner_order_detail", order_number=order.order_number)


@kitchen_login_required
@require_POST
def order_payment(request, order_number, payment_action):
    user = _owner_required(request)
    order = get_object_or_404(Order, order_number=order_number)
    payment = Payment.objects.filter(order=order).order_by("-created_at").first()
    if payment is None:
        payment = Payment.objects.create(order=order, amount=order.total, method=order.payment_method, status=Payment.Status.UNPAID)
    if payment_action == "paid":
        order.payment_status = Order.PaymentStatus.PAID
        payment.status = Payment.Status.PAID
        payment.paid_at = timezone.now()
        payment.reference = (request.POST.get("reference") or payment.reference)[:120]
        payment.provider = (request.POST.get("provider") or "Recorded offline payment")[:80]
    elif payment_action == "unpaid":
        order.payment_status = Order.PaymentStatus.UNPAID
        payment.status = Payment.Status.UNPAID
        payment.paid_at = None
    elif payment_action == "failed":
        order.payment_status = Order.PaymentStatus.FAILED
        payment.status = Payment.Status.FAILED
    elif payment_action == "refunded":
        order.payment_status = Order.PaymentStatus.REFUNDED
        payment.status = Payment.Status.REFUNDED
    elif payment_action == "partially_refunded":
        order.payment_status = Order.PaymentStatus.PARTIALLY_REFUNDED
        payment.status = Payment.Status.PARTIALLY_REFUNDED
    else:
        raise PermissionDenied
    order.save( update_fields=["payment_status", "updated_at"])
    payment.save()
    _audit(user, f"PAYMENT_{payment_action.upper()}", order)
    from .food_service import notify_order
    notify_order(order, f"Order {order.order_number} payment status: {order.get_payment_status_display()}. No external payment movement is implied.", reverse("kitchen:order_detail", args=[order.order_number]))
    messages.success(request, "Recorded payment status changed. No external payment provider was called.")
    return redirect("kitchen:owner_order_detail", order_number=order.order_number)


@kitchen_login_required
@require_POST
def order_refund(request, order_number):
    user = _owner_required(request)
    order = get_object_or_404(Order, order_number=order_number)
    try:
        amount = money(request.POST.get("amount") or order.total)
    except ArithmeticError:
        amount = Decimal("0.00")
    amount = min(order.total, max(Decimal("0.00"), amount))
    status = request.POST.get("status") or Refund.Status.REQUESTED
    if status not in Refund.Status.values:
        status = Refund.Status.REQUESTED
    refund = Refund.objects.create(order=order, amount=amount, reason=(request.POST.get("reason") or "")[:2000], status=status, requested_by=user, payment=order.payments.order_by("-created_at").first())
    if status == Refund.Status.REFUNDED:
        order.payment_status = Order.PaymentStatus.REFUNDED if amount == order.total else Order.PaymentStatus.PARTIALLY_REFUNDED
        order.save( update_fields=["payment_status", "updated_at"])
    _audit(user, "REFUND_RECORD", order, f"{amount}")
    messages.success(request, "Refund record added. No money movement or external refund success is claimed.")
    return redirect("kitchen:owner_order_detail", order_number=order.order_number)


@kitchen_login_required
@require_POST
def refund_request(request, order_number):
    user = current_user(request)
    order = get_object_or_404(Order, order_number=order_number, customer=user)
    amount = money(request.POST.get("amount") or order.total)
    refund = Refund.objects.create(order=order, amount=min(order.total, max(Decimal("0"), amount)), reason=(request.POST.get("reason") or "")[:2000], requested_by=user)
    messages.success(request, "Refund request recorded for review. No refund success is claimed.")
    return redirect("kitchen:order_detail", order_number=order.order_number)


@kitchen_login_required
def kitchen_ticket(request, order_number):
    _owner_required(request)
    order = get_object_or_404(Order.objects.prefetch_related("items"), order_number=order_number)
    return render(request, "kitchen/food_kitchen_ticket.html", {"order": order})


# ── Reviews + customer support ──
@kitchen_login_required
def reviews(request):
    _owner_required(request)
    reviews = FoodReview.objects.select_related("meal", "customer").order_by("-created_at")
    query = (request.GET.get("q") or "").strip()
    if query:
        reviews = reviews.filter(Q(comment__icontains=query) | Q(meal__name__icontains=query) | Q(customer__username__icontains=query))
    return render(request, "kitchen/food_owner_reviews.html", {"reviews": reviews[:100], "q": query})


@kitchen_login_required
@require_POST
def review_reply(request, pk):
    _owner_required(request)
    review = get_object_or_404(FoodReview, pk=pk)
    review.owner_reply = (request.POST.get("owner_reply") or "")[:3000]
    review.save( update_fields=["owner_reply", "updated_at"])
    return redirect("kitchen:owner_reviews")


@kitchen_login_required
@require_POST
def review_toggle(request, pk, field):
    _owner_required(request)
    review = get_object_or_404(FoodReview, pk=pk)
    if field not in {"visible", "reported"}:
        raise PermissionDenied
    attribute = "is_visible" if field == "visible" else "is_reported"
    setattr(review, attribute, not getattr(review, attribute))
    review.save( update_fields=[attribute, "updated_at"])
    return redirect("kitchen:owner_reviews")


@kitchen_login_required
def customers(request):
    _owner_required(request)
    query = (request.GET.get("q") or "").strip()
    customers = KitchenUser.objects.filter(role=KitchenUser.Role.CLIENT).annotate(order_count=Count("food_orders", distinct=True), review_count=Count("food_reviews", distinct=True)).order_by("-date_joined")
    if query:
        customers = customers.filter(Q(username__icontains=query) | Q(first_name__icontains=query) | Q(last_name__icontains=query) | Q(email__icontains=query) | Q(phone__icontains=query))
    rows = []
    for customer in customers[:100]:
        customer_orders = Order.objects.filter(customer=customer)
        customer.total_spending = customer_orders.filter(payment_status=Order.PaymentStatus.PAID).aggregate(total=Sum("total"))["total"] or Decimal("0.00")
        customer.order_value = customer_orders.aggregate(total=Sum("total"))["total"] or Decimal("0.00")
        customer.frequent = customer.order_count >= 3
        rows.append(customer)
    return render(request, "kitchen/food_owner_clients.html", {"customers": rows, "q": query})


@kitchen_login_required
def customer_detail(request, pk):
    _owner_required(request)
    customer = get_object_or_404(KitchenUser, pk=pk)
    orders = Order.objects.filter(customer=customer).prefetch_related("items").order_by("-created_at")[:50]
    reviews = FoodReview.objects.filter(customer=customer).select_related("meal")[:20]
    complaints = FoodContactMessage.objects.filter(customer=customer)[:20]
    return render(request, "kitchen/food_owner_client_detail.html", {"customer": customer, "orders": orders, "reviews": reviews, "complaints": complaints})


@kitchen_login_required
def support(request):
    _owner_required(request)
    messages_query = FoodContactMessage.objects.all()
    resolved = request.GET.get("resolved") or ""
    if resolved == "open":
        messages_query = messages_query.filter(is_resolved=False)
    elif resolved == "resolved":
        messages_query = messages_query.filter(is_resolved=True)
    return render(request, "kitchen/food_owner_support.html", {"messages": messages_query[:100], "resolved": resolved})


@kitchen_login_required
@require_POST
def support_reply(request, pk):
    _owner_required(request)
    message = get_object_or_404(FoodContactMessage, pk=pk)
    message.owner_response = (request.POST.get("owner_response") or "")[:3000]
    message.is_resolved = bool(request.POST.get("is_resolved"))
    message.save( update_fields=["owner_response", "is_resolved", "updated_at"])
    if message.customer_id:
        KitchenNotification.objects.create(user=message.customer, message=f"Support reply: {message.subject}", link=reverse("kitchen:food_support"))
    return redirect("kitchen:owner_support")


# ── Promotions + business content + settings ──
@kitchen_login_required
def promotions(request):
    _owner_required(request)
    return render(request, "kitchen/food_owner_promotions.html", {"discounts": Discount.objects.all(), "banners": FoodBanner.objects.all(), "promotional_meals": FoodItem.objects.filter(promotional_price__isnull=False)})


@kitchen_login_required
@require_POST
def discount_add(request):
    _owner_required(request)
    from django.utils.dateparse import parse_datetime

    code = (request.POST.get("code") or "").strip().upper()
    name = (request.POST.get("name") or code or "Kitchen offer").strip()
    kind = request.POST.get("kind") or Discount.Kind.PERCENTAGE
    if kind not in Discount.Kind.values:
        kind = Discount.Kind.PERCENTAGE
    try:
        value = max(Decimal("0"), Decimal(request.POST.get("value") or "0"))
        minimum_order = max(Decimal("0"), Decimal(request.POST.get("minimum_order") or "0"))
    except ArithmeticError:
        messages.error(request, "Discount numeric fields must be numbers.")
        return redirect("kitchen:owner_promotions")
    if kind == Discount.Kind.PERCENTAGE and value > 100:
        messages.error(request, "Percentage discounts can't exceed 100%.")
        return redirect("kitchen:owner_promotions")
    maximum_uses = request.POST.get("maximum_uses") or None
    try:
        maximum_uses = int(maximum_uses) if maximum_uses else None
    except ValueError:
        maximum_uses = None
    def parsed_datetime(name):
        raw = (request.POST.get(name) or "").strip()
        if not raw:
            return None
        value = parse_datetime(raw)
        if value and timezone.is_naive(value):
            value = timezone.make_aware(value)
        return value
    if not code:
        messages.error(request, "Discount code is required.")
    else:
        discount, created = Discount.objects.get_or_create(code=code, defaults={
            "name": name, "kind": kind, "value": value, "minimum_order": minimum_order, "maximum_uses": maximum_uses,
            "is_active": bool(request.POST.get("is_active", True)), "starts_at": parsed_datetime("starts_at"), "expires_at": parsed_datetime("expires_at"),
        })
        if not created:
            messages.info(request, "Discount code already exists.")
        else:
            messages.success(request, "Discount code created.")
    return redirect("kitchen:owner_promotions")


@kitchen_login_required
@require_POST
def discount_toggle(request, pk):
    _owner_required(request)
    discount = get_object_or_404(Discount, pk=pk)
    discount.is_active = not discount.is_active
    discount.save( update_fields=["is_active"])
    return redirect("kitchen:owner_promotions")


@kitchen_login_required
@require_POST
def discount_remove(request, pk):
    _owner_required(request)
    discount = get_object_or_404(Discount, pk=pk)
    discount.delete()
    return redirect("kitchen:owner_promotions")


@kitchen_login_required
@require_POST
def banner_add(request):
    _owner_required(request)
    from django.utils.dateparse import parse_datetime

    title = (request.POST.get("title") or "").strip()
    if title:
        def parsed_datetime(name):
            raw = (request.POST.get(name) or "").strip()
            if not raw:
                return None
            value = parse_datetime(raw)
            if value and timezone.is_naive(value):
                value = timezone.make_aware(value)
            return value
        FoodBanner.objects.create(
            title=title[:180], subtitle=(request.POST.get("subtitle") or "")[:2000], image=request.FILES.get("image"),
            link_url=(request.POST.get("link_url") or "")[:300], link_text=(request.POST.get("link_text") or "")[:80],
            is_active=bool(request.POST.get("is_active", True)), starts_at=parsed_datetime("starts_at"), expires_at=parsed_datetime("expires_at"),
        )
    return redirect("kitchen:owner_promotions")


@kitchen_login_required
@require_POST
def banner_remove(request, pk):
    _owner_required(request)
    banner = get_object_or_404(FoodBanner, pk=pk)
    banner.delete()
    return redirect("kitchen:owner_promotions")


@kitchen_login_required
def settings(request):
    _owner_required(request)
    settings_obj = FoodBusinessSettings.current()
    faqs = FoodFAQ.objects.all()
    return render(request, "kitchen/food_owner_settings.html", {"settings": settings_obj, "business": settings_obj, "faqs": faqs, "is_admin": is_admin(current_user(request))})


@kitchen_login_required
@require_POST
def settings_update(request):
    user = _owner_required(request)
    obj = FoodBusinessSettings.current()
    text_fields = ["business_name", "description", "contact_email", "contact_phone", "address", "operating_hours", "announcement", "delivery_zones", "privacy_policy", "terms_conditions", "refund_policy", "delivery_policy", "cancellation_policy", "food_hygiene", "food_allergen_information"]
    for field in text_fields:
        if field in request.POST:
            setattr(obj, field, request.POST.get(field, ""))
    for field in ["order_availability", "accepts_pickup", "accepts_delivery", "accepts_cash_on_delivery", "accepts_pay_on_pickup", "scheduled_ordering", "maintenance_mode"]:
        setattr(obj, field, bool(request.POST.get(field)))
    for field in ["tax_rate", "delivery_fee", "minimum_order"]:
        if field in request.POST:
            try:
                setattr(obj, field, max(Decimal("0"), Decimal(request.POST.get(field) or "0")))
            except ArithmeticError:
                messages.error(request, f"{field.replace('_', ' ')} must be numeric.")
    if request.POST.get("free_delivery_threshold", "") == "":
        obj.free_delivery_threshold = None
    elif "free_delivery_threshold" in request.POST:
        try:
            obj.free_delivery_threshold = max(Decimal("0"), Decimal(request.POST.get("free_delivery_threshold")))
        except ArithmeticError:
            messages.error(request, "Free-delivery threshold must be numeric.")
    if request.FILES.get("logo"):
        obj.logo = request.FILES["logo"]
    if request.FILES.get("photos"):
        obj.photos = request.FILES["photos"]
    obj.save()
    _audit(user, "BUSINESS_SETTINGS_UPDATE", obj)
    messages.success(request, "Business + ordering + policy + content settings saved.")
    return redirect("kitchen:owner_settings")


@kitchen_login_required
@require_POST
def faq_add(request):
    _owner_required(request)
    question = (request.POST.get("question") or "").strip()
    answer = (request.POST.get("answer") or "").strip()
    if question and answer:
        FoodFAQ.objects.create(question=question[:300], answer=answer, category=(request.POST.get("category") or "")[:120], is_active=bool(request.POST.get("is_active", True)))
    return redirect("kitchen:owner_settings")


@kitchen_login_required
@require_POST
def faq_remove(request, pk):
    _owner_required(request)
    faq = get_object_or_404(FoodFAQ, pk=pk)
    faq.delete()
    return redirect("kitchen:owner_settings")


@kitchen_login_required
def gallery_manage(request):
    _owner_required(request)
    from .food_models import FoodGalleryItem
    return render(request, "kitchen/food_gallery_manage.html", {"gallery": FoodGalleryItem.objects.select_related("meal").all()})


@kitchen_login_required
@require_POST
def gallery_add(request):
    _owner_required(request)
    from .food_models import FoodGalleryItem
    image = request.FILES.get("image")
    if image:
        FoodGalleryItem.objects.create(image=image, title=(request.POST.get("title") or "")[:180], caption=(request.POST.get("caption") or "")[:2000], meal_id=request.POST.get("meal") or None, is_active=bool(request.POST.get("is_active", True)))
    return redirect("kitchen:owner_gallery_manage")


@kitchen_login_required
def delivery_zones(request):
    _owner_required(request)
    from .food_forms import DeliveryZoneForm
    from .food_models import DeliveryZone
    form = DeliveryZoneForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        form.save(commit=False).save()
        messages.success(request, "Delivery zone + fees + minimum + free-delivery rules saved.")
        return redirect("kitchen:owner_delivery_zones")
    zones = DeliveryZone.objects.all()
    return render(request, "kitchen/food_delivery_zones.html", {"form": form, "zones": zones})


@kitchen_login_required
def delivery_zone_edit(request, pk):
    _owner_required(request)
    from .food_forms import DeliveryZoneForm
    from .food_models import DeliveryZone
    zone = get_object_or_404(DeliveryZone, pk=pk)
    form = DeliveryZoneForm(request.POST or None, instance=zone)
    if request.method == "POST" and form.is_valid():
        form.save(commit=False).save()
        return redirect("kitchen:owner_delivery_zones")
    return render(request, "kitchen/food_delivery_zones.html", {"form": form, "zones": DeliveryZone.objects.all(), "zone": zone})


@kitchen_login_required
@require_POST
def delivery_zone_remove(request, pk):
    _owner_required(request)
    from .food_models import DeliveryZone
    zone = get_object_or_404(DeliveryZone, pk=pk)
    if zone.orders.exists():
        zone.is_active = False
        zone.save( update_fields=["is_active"])
        messages.info(request, "Zone has orders; it was deactivated instead of removed.")
    else:
        zone.delete()
    return redirect("kitchen:owner_delivery_zones")


# ── Inventory + ingredients + recipes + suppliers ──
@kitchen_login_required
def inventory(request):
    _owner_required(request)
    query = (request.GET.get("q") or "").strip()
    ingredients = Ingredient.objects.annotate(movement_count=Count("stock_movements")).order_by("name")
    if query:
        ingredients = ingredients.filter(name__icontains=query)
    return render(request, "kitchen/food_inventory.html", {"ingredients": ingredients, "suppliers": Supplier.objects.all(), "low_stock": ingredients.filter(quantity__lte=F("reorder_level")), "q": query})


@kitchen_login_required
@require_POST
def inventory_add(request):
    _owner_required(request)
    name = (request.POST.get("name") or "").strip()
    if name:
        try:
            quantity = max(Decimal("0"), Decimal(request.POST.get("quantity") or "0"))
            reorder = max(Decimal("0"), Decimal(request.POST.get("reorder_level") or "0"))
            cost = max(Decimal("0"), Decimal(request.POST.get("unit_cost") or "0"))
        except ArithmeticError:
            messages.error(request, "Inventory numeric fields must be numbers.")
            return redirect("kitchen:owner_inventory")
        ingredient, created = Ingredient.objects.get_or_create(name=name[:160], defaults={"unit": (request.POST.get("unit") or "unit")[:30], "quantity": quantity, "reorder_level": reorder, "unit_cost": cost, "expiry_date": request.POST.get("expiry_date") or None})
        if not created:
            messages.info(request, "Ingredient already exists. Use a stock adjustment.")
    return redirect("kitchen:owner_inventory")


@kitchen_login_required
@require_POST
def inventory_adjust(request, pk):
    user = _owner_required(request)
    ingredient = get_object_or_404(Ingredient, pk=pk)
    try:
        amount = max(Decimal("0"), Decimal(request.POST.get("amount") or "0"))
    except ArithmeticError:
        messages.error(request, "Adjustment amount must be numeric.")
        return redirect("kitchen:owner_inventory")
    kind = request.POST.get("kind") or StockMovement.Kind.ADJUSTMENT
    if kind not in StockMovement.Kind.values:
        kind = StockMovement.Kind.ADJUSTMENT
    direction = request.POST.get("direction") or "add"
    if kind in (StockMovement.Kind.CONSUMPTION, StockMovement.Kind.WASTE, StockMovement.Kind.DAMAGE):
        direction = "subtract"
    elif kind == StockMovement.Kind.PURCHASE:
        direction = "add"
    delta = -amount if direction == "subtract" or request.POST.get("delta_direction") == "subtract" else amount
    if request.POST.get("amount_direction") == "subtract":
        delta = -amount
    Ingredient.objects.filter(pk=ingredient.pk).update(quantity=F("quantity") + delta)
    ingredient.refresh_from_db(using="default", fields=["quantity"])
    StockMovement.objects.create(ingredient=ingredient, kind=kind, quantity=amount, note=(request.POST.get("note") or "")[:2000], supplier_id=request.POST.get("supplier") or None, created_by=user)
    return redirect("kitchen:owner_inventory")


@kitchen_login_required
@require_POST
def inventory_remove(request, pk):
    _owner_required(request)
    ingredient = get_object_or_404(Ingredient, pk=pk)
    if ingredient.recipe_usage.exists() or ingredient.stock_movements.exists():
        ingredient.is_active = False
        ingredient.save( update_fields=["is_active"])
        messages.info(request, "Ingredient has history/recipes; it was deactivated instead of deleted.")
    else:
        ingredient.delete()
    return redirect("kitchen:owner_inventory")


@kitchen_login_required
def stock_movements(request):
    _owner_required(request)
    return render(request, "kitchen/food_stock_movements.html", {"movements": StockMovement.objects.select_related("ingredient", "supplier", "created_by")[:200]})


@kitchen_login_required
@require_POST
def supplier_add(request):
    _owner_required(request)
    name = (request.POST.get("name") or "").strip()
    if name:
        Supplier.objects.get_or_create(name=name[:180], defaults={"contact_name": (request.POST.get("contact_name") or "")[:150], "email": (request.POST.get("email") or "")[:254], "phone": (request.POST.get("phone") or "")[:30], "address": (request.POST.get("address") or "")[:2000], "notes": (request.POST.get("notes") or "")[:2000]})
    return redirect("kitchen:owner_inventory")


@kitchen_login_required
def recipe_manage(request, pk):
    _owner_required(request)
    meal = get_object_or_404(FoodItem, pk=pk)
    return render(request, "kitchen/food_recipe.html", {"meal": meal, "recipe": meal.recipe_ingredients.select_related("ingredient").all(), "ingredients": Ingredient.objects.filter(is_active=True)})


@kitchen_login_required
@require_POST
def recipe_add(request, pk):
    _owner_required(request)
    meal = get_object_or_404(FoodItem, pk=pk)
    ingredient_id = request.POST.get("ingredient")
    try:
        quantity = max(Decimal("0"), Decimal(request.POST.get("quantity") or "0"))
    except ArithmeticError:
        quantity = Decimal("0")
    if ingredient_id and quantity > 0:
        RecipeIngredient.objects.update_or_create(meal=meal, ingredient_id=ingredient_id, defaults={"quantity": quantity})
    return redirect("kitchen:owner_recipe", pk=meal.pk)


@kitchen_login_required
@require_POST
def recipe_remove(request, pk):
    _owner_required(request)
    recipe = get_object_or_404(RecipeIngredient, pk=pk)
    meal_pk = recipe.meal_id
    recipe.delete()
    return redirect("kitchen:owner_recipe", pk=meal_pk)
