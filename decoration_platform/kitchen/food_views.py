from decimal import Decimal
from uuid import uuid4

from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.core.mail import send_mail
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Avg, Count, F, Q
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from kitchen.auth import kitchen_login_required

from .food_forms import FoodContactForm, FoodReviewForm
from .food_models import (
    CustomerPreference,
    Discount,
    FoodBanner,
    FoodBusinessSettings,
    FoodCategory,
    FoodFAQ,
    FoodFavorite,
    FoodGalleryItem,
    FoodItem,
    FoodNewsletter,
    FoodReview,
    Invoice,
    Order,
    OrderItem,
    Payment,
    SavedAddress,
)
from .food_service import (
    CART_SESSION_KEY,
    ZERO,
    cart_lines,
    cart_totals,
    change_order_status,
    current_user,
    is_admin,
    money,
    notify_order,
    save_cart,
    find_discount,
)
from .models import KitchenNotification, KitchenUser


def _user(request):
    user = current_user(request)
    if user is None:
        raise PermissionDenied
    return user


def _public_meals():
    return FoodItem.objects.using("kitchen").filter(is_available=True).select_related("category").prefetch_related("extras", "variations")


def _ordered_meal_counts():
    rows = OrderItem.objects.using("kitchen").filter(order__status=Order.Status.COMPLETED, meal__isnull=False).values("meal").annotate(total=Count("id")).order_by("-total")
    return {row["meal"]: row["total"] for row in rows}


def home(request):
    now = timezone.now()
    meals = _public_meals()
    ordered_counts = _ordered_meal_counts()
    popular_ids = [meal_id for meal_id, _ in sorted(ordered_counts.items(), key=lambda row: row[1], reverse=True)[:8]]
    popular = list(meals.filter(pk__in=popular_ids)) if popular_ids else list(meals.filter(is_best_selling=True)[:8] or meals.filter(is_featured=True)[:8])
    banners = FoodBanner.objects.using("kitchen").filter(is_active=True).filter(Q(starts_at__isnull=True) | Q(starts_at__lte=now)).filter(Q(expires_at__isnull=True) | Q(expires_at__gte=now))[:4]
    recent_reviews = FoodReview.objects.using("kitchen").filter(is_visible=True).select_related("meal", "customer").order_by("-created_at")[:6]
    promotions = meals.filter(Q(promotional_price__isnull=False, promotional_price__lt=F("price")) | Q(is_featured=True))[:8]
    return render(request, "kitchen/food_home.html", {
        "business": FoodBusinessSettings.current(),
        "banners": banners,
        "categories": FoodCategory.objects.using("kitchen").filter(is_active=True)[:12],
        "featured": meals.filter(is_featured=True)[:8],
        "popular": popular,
        "chef_specials": meals.filter(is_chef_special=True)[:8],
        "best_selling": meals.filter(is_best_selling=True)[:8],
        "newly_added": meals.order_by("-created_at")[:8],
        "promotions": promotions,
        "recent_reviews": recent_reviews,
        "gallery": FoodGalleryItem.objects.using("kitchen").filter(is_active=True).select_related("meal")[:12],
        "faqs": FoodFAQ.objects.using("kitchen").filter(is_active=True)[:8],
    })


def menu(request):
    meals = _public_meals()
    q = (request.GET.get("q") or "").strip()
    category = (request.GET.get("category") or "").strip()
    dietary = (request.GET.get("dietary") or "").strip()
    min_price = (request.GET.get("min_price") or "").strip()
    max_price = (request.GET.get("max_price") or "").strip()
    sort = (request.GET.get("sort") or "").strip()
    availability = (request.GET.get("availability") or "").strip()
    if q:
        meals = meals.filter(Q(name__icontains=q) | Q(short_description__icontains=q) | Q(description__icontains=q) | Q(ingredients__icontains=q) | Q(category__name__icontains=q))
    if category:
        meals = meals.filter(category__slug=category)
    if dietary:
        meals = meals.filter(Q(dietary_preferences__icontains=dietary) | Q(allergens__icontains=dietary))
    if min_price:
        try:
            meals = meals.filter(price__gte=Decimal(min_price))
        except (ValueError, ArithmeticError):
            messages.error(request, "Minimum price must be a number.")
    if max_price:
        try:
            meals = meals.filter(price__lte=Decimal(max_price))
        except (ValueError, ArithmeticError):
            messages.error(request, "Maximum price must be a number.")
    if availability == "orderable":
        meals = meals.filter(is_sold_out=False, is_available=True)
    elif availability == "sold_out":
        meals = meals.filter(is_sold_out=True)
    ordered_counts = _ordered_meal_counts()
    if sort == "price_asc":
        meals = meals.order_by("price", "name")
    elif sort == "price_desc":
        meals = meals.order_by("-price", "name")
    elif sort == "newest":
        meals = meals.order_by("-created_at", "name")
    elif sort == "preparation":
        meals = meals.order_by("preparation_minutes", "name")
    elif sort == "popularity":
        meals = sorted(meals, key=lambda meal: ordered_counts.get(meal.pk, 0) + int(meal.is_best_selling), reverse=True)
    else:
        meals = meals.order_by("name")
    page = Paginator(meals, 24).get_page(request.GET.get("page"))
    return render(request, "kitchen/food_menu.html", {
        "meals": page,
        "page": page,
        "categories": FoodCategory.objects.using("kitchen").filter(is_active=True),
        "q": q,
        "category": category,
        "dietary": dietary,
        "min_price": min_price,
        "max_price": max_price,
        "sort": sort,
        "availability": availability,
        "suggested_dietary": ["vegetarian", "vegan", "halal", "gluten-free", "dairy-free", "nut-free"],
    })


def category(request, slug):
    kitchen_category = get_object_or_404(FoodCategory, slug=slug, is_active=True)
    return render(request, "kitchen/food_category.html", {"kitchen_category": kitchen_category, "meals": _public_meals().filter(category=kitchen_category).order_by("name")})


def food_detail(request, slug):
    meal = get_object_or_404(FoodItem.objects.using("kitchen").select_related("category").prefetch_related("extras", "variations", "reviews"), slug=slug, is_available=True)
    reviews = meal.reviews.filter(is_visible=True).select_related("customer").order_by("-created_at")
    rating = reviews.aggregate(avg=Avg("rating"), count=Count("id"))
    favorite = bool(request.session.get("kitchen_user_id") and FoodFavorite.objects.using("kitchen").filter(customer=_user(request) if current_user(request) else 0, meal=meal).exists())
    return render(request, "kitchen/food_detail.html", {
        "meal": meal,
        "reviews": reviews[:30],
        "rating": rating,
        "extra_choices": meal.extras.filter(is_available=True).order_by("kind", "name"),
        "variations": meal.variations.filter(is_available=True),
        "is_favorite": favorite,
    })


@kitchen_login_required
@require_POST
def cart_add(request, slug):
    meal = get_object_or_404(FoodItem, slug=slug, is_available=True)
    if meal.is_sold_out:
        messages.error(request, "This meal is sold out.")
        return redirect("kitchen:food_detail", slug=meal.slug)
    try:
        quantity = max(1, min(99, int(request.POST.get("quantity", "1"))))
    except (TypeError, ValueError):
        quantity = 1
    extra_ids = []
    for value in request.POST.getlist("extra_ids"):
        try:
            extra_ids.append(int(value))
        except (TypeError, ValueError):
            continue
    spice_level = (request.POST.get("spice_level") or "").strip()
    if spice_level and meal.spice_choices and spice_level not in meal.spice_choices:
        spice_level = ""
    variation_id = request.POST.get("variation_id") or None
    if variation_id:
        try:
            variation_id = int(variation_id)
            if not meal.variations.filter(pk=variation_id, is_available=True).exists():
                variation_id = None
        except (TypeError, ValueError):
            variation_id = None
    entry = {
        "key": uuid4().hex,
        "meal_id": meal.pk,
        "quantity": quantity,
        "variation_id": variation_id,
        "extra_ids": extra_ids,
        "spice_level": spice_level,
        "instructions": (request.POST.get("instructions") or "")[:1000],
        "allergy_notes": (request.POST.get("allergy_notes") or "")[:1000],
        "dietary_requirements": (request.POST.get("dietary_requirements") or "")[:1000],
    }
    entries = list(request.session.get(CART_SESSION_KEY, []) or [])
    entries.append(entry)
    save_cart(request, entries)
    messages.success(request, f"{meal.name} added to your kitchen cart.")
    if request.POST.get("checkout"):
        return redirect("kitchen:checkout")
    if request.POST.get("view_cart"):
        return redirect("kitchen:cart")
    return redirect("kitchen:food_detail", slug=meal.slug)


@kitchen_login_required
def cart(request):
    discount_code = request.session.get("kitchen_food_discount", "")
    order_type = request.session.get("kitchen_food_order_type", "DELIVERY")
    delivery_zone_id = request.session.get("kitchen_food_delivery_zone", "")
    totals = cart_totals(request, discount_code=discount_code, order_type=order_type, delivery_zone_id=delivery_zone_id)
    return render(request, "kitchen/food_cart.html", {"totals": totals, "cart": totals["lines"], "discount_code": discount_code, "order_type": order_type, "delivery_zone": totals.get("delivery_zone")})


@kitchen_login_required
@require_POST
def cart_update(request, key):
    entries = list(request.session.get(CART_SESSION_KEY, []) or [])
    for entry in entries:
        if entry.get("key") == key:
            try:
                quantity = int(request.POST.get("quantity", "1"))
            except (TypeError, ValueError):
                quantity = 1
            if request.POST.get("remove") or quantity < 1:
                entries.remove(entry)
                messages.info(request, "Meal removed from cart.")
            else:
                entry["quantity"] = max(1, min(99, quantity))
                entry["instructions"] = (request.POST.get("instructions") or entry.get("instructions", ""))[:1000]
                entry["spice_level"] = (request.POST.get("spice_level") or entry.get("spice_level", ""))[:40]
                entry["allergy_notes"] = (request.POST.get("allergy_notes") or entry.get("allergy_notes", ""))[:1000]
                entry["dietary_requirements"] = (request.POST.get("dietary_requirements") or entry.get("dietary_requirements", ""))[:1000]
                if "extra_ids" in request.POST:
                    ids = []
                    for value in request.POST.getlist("extra_ids"):
                        try:
                            ids.append(int(value))
                        except (TypeError, ValueError):
                            pass
                    entry["extra_ids"] = ids
                if request.POST.get("variation_id"):
                    try:
                        entry["variation_id"] = int(request.POST.get("variation_id"))
                    except (TypeError, ValueError):
                        pass
            break
    save_cart(request, entries)
    return redirect("kitchen:cart")


@kitchen_login_required
@require_POST
def cart_remove(request, key):
    entries = [entry for entry in list(request.session.get(CART_SESSION_KEY, []) or []) if entry.get("key") != key]
    save_cart(request, entries)
    messages.info(request, "Meal removed from cart.")
    return redirect("kitchen:cart")


@kitchen_login_required
@require_POST
def cart_clear(request):
    save_cart(request, [])
    request.session.pop("kitchen_food_discount", None)
    messages.info(request, "Shopping cart cleared.")
    return redirect("kitchen:cart")


@kitchen_login_required
@require_POST
def cart_discount(request):
    code = (request.POST.get("discount_code") or "").strip()
    request.session["kitchen_food_discount"] = code
    if code:
        subtotal = cart_totals(request).get("subtotal", ZERO)
        discount, _ = find_discount(code, subtotal)
        if discount is None:
            messages.error(request, "Discount code isn't active, eligible, within its dates, or already at its usage limit.")
        else:
            messages.success(request, "Discount code applied.")
    return redirect("kitchen:cart")


@kitchen_login_required
def checkout(request):
    user = _user(request)
    if not cart_lines(request):
        messages.error(request, "Add meals to your cart before checkout.")
        return redirect("kitchen:menu")
    saved_addresses = SavedAddress.objects.using("kitchen").filter(customer=user)
    saved_address = saved_addresses.filter(is_default=True).first() or saved_addresses.first()
    initial = {
        "customer_name": user.display_name,
        "customer_email": user.email,
        "customer_phone": user.phone,
        "order_type": request.session.get("kitchen_food_order_type", "DELIVERY"),
        "payment_method": "CASH_ON_DELIVERY",
        "discount_code": request.session.get("kitchen_food_discount", ""),
    }
    if saved_address:
        initial.update({
            "address_line1": saved_address.address_line1,
            "address_line2": saved_address.address_line2,
            "city": saved_address.city,
            "state": saved_address.state,
            "postal_code": saved_address.postal_code,
            "country": saved_address.country,
            "delivery_instructions": saved_address.instructions,
            "customer_phone": saved_address.phone or user.phone,
        })
    from .food_forms import FoodCheckoutForm
    form = FoodCheckoutForm(request.POST or None, initial=initial)
    if request.method == "POST" and form.is_valid():
        data = form.cleaned_data
        order_type = data["order_type"]
        business = FoodBusinessSettings.current()
        payment_method = data["payment_method"]
        if not business.order_availability:
            form.add_error(None, "Ordering is temporarily unavailable.")
        if order_type == "DELIVERY" and not business.accepts_delivery:
            form.add_error("order_type", "Delivery isn't available.")
        if order_type == "PICKUP" and not business.accepts_pickup:
            form.add_error("order_type", "Collection / pickup isn't available.")
        if payment_method == "CASH_ON_DELIVERY" and (order_type != "DELIVERY" or not business.accepts_cash_on_delivery):
            form.add_error("payment_method", "Cash on delivery isn't available for this order.")
        if payment_method == "PAY_ON_PICKUP" and (order_type != "PICKUP" or not business.accepts_pay_on_pickup):
            form.add_error("payment_method", "Payment on pickup isn't available for this order.")
        if payment_method not in (Order.PaymentMethod.CASH_ON_DELIVERY, Order.PaymentMethod.PAY_ON_PICKUP):
            form.add_error("payment_method", "Only enabled offline payment methods can be selected.")
        if data.get("scheduled_for") and not business.scheduled_ordering:
            form.add_error("scheduled_for", "Scheduled ordering isn't enabled.")
        discount_code = (data.get("discount_code") or "").strip()
        totals = cart_totals(request, discount_code=discount_code, order_type=order_type, delivery_zone_id=data.get("delivery_zone"))
        if totals["subtotal"] < totals["minimum_order"]:
            form.add_error(None, f"Minimum order for this selection is {money(totals['minimum_order']):.2f}; current subtotal is {totals['subtotal']:.2f}.")
        if data.get("discount_code") and totals["discount"] == 0:
            form.add_error("discount_code", "Discount code isn't active, eligible, within its dates, or already at its usage limit.")
        address_parts = [data.get("address_line1", ""), data.get("address_line2", ""), data.get("city", ""), data.get("state", ""), data.get("postal_code", ""), data.get("country", "")]
        selected_address = saved_addresses.filter(pk=data.get("saved_address")).first() if data.get("saved_address") else None
        if selected_address and order_type == "DELIVERY":
            address_parts = [selected_address.address_line1, selected_address.address_line2, selected_address.city, selected_address.state, selected_address.postal_code, selected_address.country]
            if not data.get("delivery_instructions") and selected_address.instructions:
                data["delivery_instructions"] = selected_address.instructions
            if not data.get("customer_phone") and selected_address.phone:
                data["customer_phone"] = selected_address.phone
            if not data.get("customer_name") and selected_address.recipient_name:
                data["customer_name"] = selected_address.recipient_name
        delivery_address = ", ".join(str(part).strip() for part in address_parts if part and str(part).strip()) if order_type == "DELIVERY" else ""
        if not form.errors:
            order = Order(
                customer=user,
                customer_name=data["customer_name"],
                customer_email=data.get("customer_email") or user.email,
                customer_phone=data.get("customer_phone") or user.phone,
                order_type=order_type,
                status=Order.Status.PENDING,
                payment_status=Order.PaymentStatus.UNPAID,
                payment_method=payment_method,
                subtotal=totals["subtotal"],
                delivery_fee=totals["delivery_fee"],
                tax=totals["tax"],
                discount=totals["discount"],
                total=totals["total"],
                discount_code=discount_code,
                discount_applied=totals["discount_obj"],
                delivery_zone=totals["delivery_zone"] if order_type == "DELIVERY" else None,
                delivery_address=delivery_address,
                delivery_instructions=data.get("delivery_instructions", ""),
                delivery_speed=(data.get("delivery_speed") or "standard")[:40],
                scheduled_for=data.get("scheduled_for"),
            )
            with transaction.atomic(using="kitchen"):
                from .food_service import create_order_records
                create_order_records(order, totals["lines"], user=user)
                Payment.objects.using("kitchen").create(order=order, amount=order.total, method=payment_method, status=Payment.Status.UNPAID, reference="", provider="")
                Invoice.objects.using("kitchen").create(order=order, invoice_number=f"IMK-INV{order.pk:06d}", notes="Order invoice; payment status is separately recorded. No payment success is inferred.")
                discount = totals["discount_obj"]
                if discount and totals["discount"] > 0:
                    Discount.objects.using("kitchen").filter(pk=discount.pk).update(uses=F("uses") + 1)
                if request.POST.get("save_address") and order_type == "DELIVERY":
                    SavedAddress.objects.using("kitchen").create(
                        customer=user,
                        recipient_name=data["customer_name"],
                        phone=data.get("customer_phone", ""),
                        address_line1=data.get("address_line1", ""),
                        address_line2=data.get("address_line2", ""),
                        city=data.get("city", ""),
                        state=data.get("state", ""),
                        postal_code=data.get("postal_code", ""),
                        country=data.get("country", ""),
                        instructions=data.get("delivery_instructions", ""),
                    )
            notify_order(order, f"New kitchen food order {order.order_number}. Payment method: {order.get_payment_method_display()}; payment isn't confirmed.", reverse("kitchen:owner_order_detail", args=[order.order_number]))
            save_cart(request, [])
            request.session.pop("kitchen_food_discount", None)
            request.session["kitchen_last_food_order"] = order.order_number
            messages.success(request, f"Order {order.order_number} placed. Payment hasn't been confirmed.")
            return redirect("kitchen:order_confirmation", order_number=order.order_number)
    delivery_zones = []
    from .food_models import DeliveryZone
    delivery_zones = DeliveryZone.objects.using("kitchen").filter(is_active=True)
    return render(request, "kitchen/food_checkout.html", {"form": form, "totals": cart_totals(request, discount_code=request.POST.get("discount_code", request.session.get("kitchen_food_discount", "")) if request.method == "POST" else request.session.get("kitchen_food_discount", ""), order_type=request.POST.get("order_type", "DELIVERY") if request.method == "POST" else "DELIVERY", delivery_zone_id=request.POST.get("delivery_zone") if request.method == "POST" else None), "delivery_zones": delivery_zones, "saved_addresses": saved_addresses, "business": FoodBusinessSettings.current()})


@kitchen_login_required
def client_dashboard(request):
    user = _user(request)
    all_orders = Order.objects.using("kitchen").filter(customer=user).prefetch_related("items").order_by("-created_at", "-id")
    active_statuses = [Order.Status.PENDING, Order.Status.ACCEPTED, Order.Status.CONFIRMED, Order.Status.PREPARING, Order.Status.READY, Order.Status.READY_FOR_PICKUP, Order.Status.DISPATCHED]
    favorites = FoodFavorite.objects.using("kitchen").filter(customer=user).select_related("meal", "meal__category")[:8]
    recent_order_items = OrderItem.objects.using("kitchen").filter(order__customer=user, order__status=Order.Status.COMPLETED, meal__isnull=False).select_related("meal").order_by("-created_at")[:20]
    recently_ordered_ids = list(all_orders.values_list("items__meal", flat=True).distinct()[:8])
    recommended = _public_meals().filter(is_featured=True, is_sold_out=False).exclude(pk__in=[pk for pk in recently_ordered_ids if pk])[:8]
    order_again = all_orders.filter(status=Order.Status.COMPLETED)[:5]
    return render(request, "kitchen/food_client_dashboard.html", {
        "stats": {
            "total": all_orders.count(),
            "pending": all_orders.filter(status=Order.Status.PENDING).count(),
            "active": all_orders.filter(status__in=active_statuses).count(),
            "completed": all_orders.filter(status=Order.Status.COMPLETED).count(),
            "cancelled": all_orders.filter(status__in=[Order.Status.CANCELLED, Order.Status.REJECTED]).count(),
            "favorites": FoodFavorite.objects.using("kitchen").filter(customer=user).count(),
            "reviews": FoodReview.objects.using("kitchen").filter(customer=user).count(),
            "notifications": KitchenNotification.objects.using("kitchen").filter(user=user, is_read=False).count(),
        },
        "recent_orders": all_orders[:8],
        "order_again": order_again,
        "recently_ordered": recent_order_items[:8],
        "recommended": recommended,
        "favorites": favorites,
        "promotions": _public_meals().filter(Q(promotional_price__isnull=False, promotional_price__lt=F("price")) | Q(is_featured=True))[:4],
        "notifications": KitchenNotification.objects.using("kitchen").filter(user=user).order_by("-created_at", "-id")[:5],
        "preferences": CustomerPreference.objects.using("kitchen").filter(customer=user).first(),
        "user": user,
        "active": "dashboard",
    })


@kitchen_login_required
def order_confirmation(request, order_number):
    order = get_object_or_404(Order.objects.using("kitchen").prefetch_related("items"), order_number=order_number)
    if order.customer_id != _user(request).pk and request.session.get("kitchen_last_food_order") != order_number:
        raise PermissionDenied
    return render(request, "kitchen/food_order_confirmation.html", {"order": order})


@kitchen_login_required
def order_detail(request, order_number):
    order = get_object_or_404(Order.objects.using("kitchen").select_related("customer", "delivery_zone", "assigned_staff").prefetch_related("items", "status_history", "payments", "invoice", "refunds", "reviews"), order_number=order_number)
    if order.customer_id != _user(request).pk and not is_admin(_user(request)):
        raise PermissionDenied
    return render(request, "kitchen/food_order_detail.html", {"order": order, "can_review": order.status == Order.Status.COMPLETED})


@kitchen_login_required
def client_orders(request):
    user = _user(request)
    orders = Order.objects.using("kitchen").filter(customer=user).prefetch_related("items")
    status = (request.GET.get("status") or "").strip()
    query = (request.GET.get("q") or "").strip()
    if status in Order.Status.values:
        orders = orders.filter(status=status)
    if query:
        orders = orders.filter(Q(order_number__icontains=query) | Q(items__meal_name__icontains=query)).distinct()
    bookings = orders
    total = Order.objects.using("kitchen").filter(customer=user).count()
    stats = {
        "total": total,
        "pending": Order.objects.using("kitchen").filter(customer=user, status=Order.Status.PENDING).count(),
        "active": Order.objects.using("kitchen").filter(customer=user, status__in=[Order.Status.ACCEPTED, Order.Status.CONFIRMED, Order.Status.PREPARING, Order.Status.READY, Order.Status.READY_FOR_PICKUP, Order.Status.DISPATCHED]).count(),
        "completed": Order.objects.using("kitchen").filter(customer=user, status=Order.Status.COMPLETED).count(),
        "cancelled": Order.objects.using("kitchen").filter(customer=user, status__in=[Order.Status.CANCELLED, Order.Status.REJECTED]).count(),
    }
    return render(request, "kitchen/food_client_orders.html", {"orders": orders[:100], "stats": stats, "statuses": Order.Status.choices, "status": status, "q": query, "bookings": bookings})


@kitchen_login_required
def order_again(request, order_number):
    order = get_object_or_404(Order.objects.using("kitchen").prefetch_related("items__meal"), order_number=order_number, customer=_user(request))
    restored = []
    for item in order.items.all():
        meal = item.meal
        if meal is None or not meal.orderable:
            messages.info(request, f"{item.meal_name} isn't currently orderable; it wasn't restored.")
            continue
        customization = item.customization or {}
        extra_names = {extra.get("name") for extra in customization.get("extras", []) if isinstance(extra, dict)}
        extra_ids = list(meal.extras.filter(name__in=extra_names, is_available=True).values_list("pk", flat=True)) if extra_names else []
        variation = meal.variations.filter(name=customization.get("variation", ""), is_available=True).first()
        restored.append({"key": uuid4().hex, "meal_id": meal.pk, "quantity": item.quantity, "variation_id": variation.pk if variation else None, "extra_ids": extra_ids, "spice_level": customization.get("spice_level", ""), "instructions": item.instructions, "allergy_notes": customization.get("allergy_notes", ""), "dietary_requirements": customization.get("dietary_requirements", "")})
    if restored:
        current = list(request.session.get(CART_SESSION_KEY, []) or [])
        current.extend(restored)
        save_cart(request, current)
        messages.success(request, "Available meals + customization restored to cart. Prices will be recalculated.")
    return redirect("kitchen:cart")


@kitchen_login_required
@require_POST
def order_cancel(request, order_number):
    order = get_object_or_404(Order, order_number=order_number, customer=_user(request))
    if order.status not in (Order.Status.PENDING, Order.Status.ACCEPTED, Order.Status.CONFIRMED):
        messages.error(request, "This order can no longer be cancelled from your account. Contact kitchen support.")
    else:
        change_order_status(order, Order.Status.CANCELLED, user=_user(request), note=(request.POST.get("reason") or "Cancelled by customer")[:500])
        messages.success(request, "Order cancellation recorded.")
    return redirect("kitchen:order_detail", order_number=order.order_number)


@kitchen_login_required
@require_POST
def favorite_toggle(request, slug):
    user = _user(request)
    meal = get_object_or_404(FoodItem, slug=slug, is_available=True)
    favorite = FoodFavorite.objects.using("kitchen").filter(customer=user, meal=meal).first()
    if favorite:
        favorite.delete(using="kitchen")
        messages.info(request, "Removed from favourites.")
    else:
        FoodFavorite.objects.using("kitchen").create(customer=user, meal=meal)
        messages.success(request, "Added to favourites.")
    return redirect(request.POST.get("next") or reverse("kitchen:food_detail", args=[meal.slug]))


@kitchen_login_required
def favorites(request):
    favorites = FoodFavorite.objects.using("kitchen").filter(customer=_user(request)).select_related("meal", "meal__category")
    return render(request, "kitchen/food_favorites.html", {"favorites": favorites})


@kitchen_login_required
@require_POST
def favorite_quick_add(request, slug):
    meal = get_object_or_404(FoodItem, slug=slug, is_available=True, is_sold_out=False)
    entries = list(request.session.get(CART_SESSION_KEY, []) or [])
    entries.append({"key": uuid4().hex, "meal_id": meal.pk, "quantity": 1, "extra_ids": [], "instructions": ""})
    save_cart(request, entries)
    messages.success(request, f"{meal.name} added to cart.")
    return redirect("kitchen:cart")


@kitchen_login_required
def reviews(request):
    reviews = FoodReview.objects.using("kitchen").filter(customer=_user(request)).select_related("meal", "order").order_by("-created_at")
    return render(request, "kitchen/food_reviews.html", {"reviews": reviews})


@kitchen_login_required
@require_POST
def review_create(request, slug):
    user = _user(request)
    meal = get_object_or_404(FoodItem, slug=slug, is_available=True)
    order_number = (request.POST.get("order_number") or "").strip()
    order = Order.objects.using("kitchen").filter(order_number=order_number, customer=user, status=Order.Status.COMPLETED, items__meal=meal).first() if order_number else None
    if order is None:
        order = Order.objects.using("kitchen").filter(customer=user, status=Order.Status.COMPLETED, items__meal=meal).order_by("-created_at").first()
    if order is None:
        messages.error(request, "A review requires a completed kitchen order containing this meal.")
        return redirect("kitchen:food_detail", slug=meal.slug)
    if FoodReview.objects.using("kitchen").filter(meal=meal, customer=user, order=order).exists():
        messages.info(request, "You already reviewed this meal for that order.")
        return redirect("kitchen:food_detail", slug=meal.slug)
    form = FoodReviewForm(request.POST, request.FILES)
    if not form.is_valid():
        messages.error(request, "Please provide a rating from 1 to 5; review photo must be a valid image.")
        return redirect("kitchen:food_detail", slug=meal.slug)
    review = FoodReview(meal=meal, customer=user, order=order, rating=form.cleaned_data["rating"], comment=form.cleaned_data.get("comment", ""), photo=form.cleaned_data.get("photo"), delivery_rating=form.cleaned_data.get("delivery_rating"), is_verified_purchase=True)
    review.save(using="kitchen")
    messages.success(request, "Review shared. It can be reported + moderated.")
    return redirect("kitchen:food_detail", slug=meal.slug)


@kitchen_login_required
@require_POST
def review_edit(request, pk):
    user = _user(request)
    review = get_object_or_404(FoodReview, pk=pk, customer=user)
    form = FoodReviewForm(request.POST, request.FILES, initial={"rating": review.rating, "comment": review.comment, "delivery_rating": review.delivery_rating})
    if form.is_valid():
        review.rating = form.cleaned_data["rating"]
        review.comment = form.cleaned_data.get("comment", "")
        review.delivery_rating = form.cleaned_data.get("delivery_rating")
        if form.cleaned_data.get("photo"):
            review.photo = form.cleaned_data["photo"]
        review.save(using="kitchen")
        messages.success(request, "Review updated.")
    else:
        messages.error(request, "Review update failed validation.")
    return redirect("kitchen:food_reviews")


@kitchen_login_required
@require_POST
def review_report(request, pk):
    review = get_object_or_404(FoodReview, pk=pk, is_visible=True)
    review.is_reported = True
    review.save(using="kitchen", update_fields=["is_reported", "updated_at"])
    messages.success(request, "Review reported for moderation.")
    return redirect(request.POST.get("next") or reverse("kitchen:food_detail", args=[review.meal.slug]))


@kitchen_login_required
def notifications(request):
    items = KitchenNotification.objects.using("kitchen").filter(user=_user(request)).order_by("-created_at", "-id")[:100]
    return render(request, "kitchen/food_notifications.html", {"notifications": items})


@kitchen_login_required
@require_POST
def notification_read(request, pk):
    notification = get_object_or_404(KitchenNotification, pk=pk, user=_user(request))
    notification.is_read = True
    notification.save(using="kitchen", update_fields=["is_read"])
    return redirect("kitchen:food_notifications")


@kitchen_login_required
@require_POST
def notifications_read_all(request):
    KitchenNotification.objects.using("kitchen").filter(user=_user(request), is_read=False).update(is_read=True)
    return redirect("kitchen:food_notifications")


@kitchen_login_required
def profile(request):
    user = _user(request)
    preference, _ = CustomerPreference.objects.using("kitchen").get_or_create(customer=user)
    return render(request, "kitchen/food_profile.html", {"kitchen_profile": user, "preferences": preference, "addresses": SavedAddress.objects.using("kitchen").filter(customer=user)})


@kitchen_login_required
@require_POST
def profile_update(request):
    user = _user(request)
    user.first_name = (request.POST.get("first_name") or "")[:150]
    user.last_name = (request.POST.get("last_name") or "")[:150]
    user.email = (request.POST.get("email") or user.email).strip()[:254]
    user.phone = (request.POST.get("phone") or "")[:30]
    if request.FILES.get("avatar"):
        user.avatar = request.FILES["avatar"]
    user.save(using="kitchen", update_fields=["first_name", "last_name", "email", "phone", "avatar"])
    preference, _ = CustomerPreference.objects.using("kitchen").get_or_create(customer=user)
    preference.notify_order_updates = bool(request.POST.get("notify_order_updates"))
    preference.notify_email = bool(request.POST.get("notify_email"))
    preference.notify_sms = bool(request.POST.get("notify_sms"))
    preference.notify_promotions = bool(request.POST.get("notify_promotions"))
    preference.dietary_preferences = (request.POST.get("dietary_preferences") or "")[:2000]
    preference.allergies = (request.POST.get("allergies") or "")[:2000]
    preference.save(using="kitchen")
    try:
        from .sync import sync_to_decoration
        sync_to_decoration(user, source="kitchen")
    except Exception:
        pass
    messages.success(request, "Profile + notification preferences updated.")
    return redirect("kitchen:food_profile")


@kitchen_login_required
@require_POST
def address_add(request):
    user = _user(request)
    address_line1 = (request.POST.get("address_line1") or "").strip()
    if not address_line1:
        messages.error(request, "Address line 1 is required.")
    else:
        if request.POST.get("is_default"):
            SavedAddress.objects.using("kitchen").filter(customer=user).update(is_default=False)
        SavedAddress.objects.using("kitchen").create(
            customer=user,
            label=(request.POST.get("label") or "Home")[:80],
            recipient_name=(request.POST.get("recipient_name") or user.display_name)[:150],
            phone=(request.POST.get("phone") or user.phone)[:30],
            address_line1=address_line1[:255],
            address_line2=(request.POST.get("address_line2") or "")[:255],
            city=(request.POST.get("city") or "")[:120],
            state=(request.POST.get("state") or "")[:120],
            postal_code=(request.POST.get("postal_code") or "")[:30],
            country=(request.POST.get("country") or "")[:120],
            instructions=(request.POST.get("instructions") or "")[:1000],
            is_default=bool(request.POST.get("is_default")),
        )
        messages.success(request, "Saved address added.")
    return redirect("kitchen:food_profile")


@kitchen_login_required
@require_POST
def address_remove(request, pk):
    address = get_object_or_404(SavedAddress, pk=pk, customer=_user(request))
    address.delete(using="kitchen")
    messages.info(request, "Saved address removed.")
    return redirect("kitchen:food_profile")


@kitchen_login_required
def support(request):
    user = _user(request)
    form = FoodContactForm(request.POST or None, initial={"name": user.display_name, "email": user.email, "phone": user.phone})
    if request.method == "POST" and form.is_valid():
        data = form.cleaned_data
        from .food_models import FoodContactMessage
        message = FoodContactMessage.objects.using("kitchen").create(customer=user, **data)
        notify_order_link = reverse("kitchen:owner_support") if request.session.get("kitchen_user_id") else ""
        for member in KitchenUser.objects.using("kitchen").filter(is_active=True, role__in=["OWNER", "ADMIN"]):
            KitchenNotification.objects.using("kitchen").create(user=member, message=f"Support request: {message.subject}", link=reverse("kitchen:owner_support"))
        messages.success(request, f"Support request sent. Reference {message.pk}.")
        return redirect("kitchen:food_support")
    return render(request, "kitchen/food_support.html", {"form": form})


def contact(request):
    form = FoodContactForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        from .food_models import FoodContactMessage
        data = form.cleaned_data
        message = FoodContactMessage.objects.using("kitchen").create(customer=current_user(request), **data)
        messages.success(request, f"Message sent. Reference {message.pk}.")
        return redirect("kitchen:food_contact")
    return render(request, "kitchen/food_contact.html", {"form": form, "business": FoodBusinessSettings.current()})


def newsletter_subscribe(request):
    if request.method != "POST":
        return redirect("kitchen:landing")
    email = (request.POST.get("email") or "").strip().lower()
    from django.core.validators import validate_email
    from django.core.exceptions import ValidationError
    try:
        validate_email(email)
    except ValidationError:
        messages.error(request, "Enter a valid email address.")
    else:
        FoodNewsletter.objects.using("kitchen").get_or_create(email=email, defaults={"name": (request.POST.get("name") or "")[:180]})
        messages.success(request, "Subscribed. No promotional email can be sent unless campaign delivery is separately enabled.")
    return redirect(request.POST.get("next") or reverse("kitchen:landing"))


def about(request):
    return render(request, "kitchen/food_about.html", {"business": FoodBusinessSettings.current()})


def faq(request):
    return render(request, "kitchen/food_faq.html", {"faqs": FoodFAQ.objects.using("kitchen").filter(is_active=True)})


def special_offers(request):
    meals = _public_meals().filter(Q(promotional_price__isnull=False, promotional_price__lt=F("price")) | Q(is_featured=True))
    discounts = Discount.objects.using("kitchen").filter(is_active=True)
    banners = FoodBanner.objects.using("kitchen").filter(is_active=True)
    return render(request, "kitchen/food_special_offers.html", {"meals": meals, "discounts": discounts, "banners": banners})


def food_gallery(request):
    return render(request, "kitchen/food_gallery.html", {"gallery": FoodGalleryItem.objects.using("kitchen").filter(is_active=True), "meals_with_images": _public_meals().exclude(image="").filter(image__isnull=False)})


def _policy(request, title, body, name):
    return render(request, "kitchen/food_policy.html", {"title": title, "body": body or "No separate kitchen policy has been published yet. Review applicable legal + safety requirements; nothing is invented.", "name": name})


def privacy_policy(request):
    return _policy(request, "Privacy Policy", FoodBusinessSettings.current().privacy_policy, "privacy")


def terms_conditions(request):
    return _policy(request, "Terms and Conditions", FoodBusinessSettings.current().terms_conditions, "terms")


def refund_policy(request):
    return _policy(request, "Refund Policy", FoodBusinessSettings.current().refund_policy, "refund")


def delivery_policy(request):
    return _policy(request, "Delivery Policy", FoodBusinessSettings.current().delivery_policy, "delivery")


def cancellation_policy(request):
    return _policy(request, "Cancellation Policy", FoodBusinessSettings.current().cancellation_policy, "cancellation")


def cookie_policy(request):
    return _policy(request, "Cookie Policy", "Essential session + security cookies are used. No advertising + tracking cookies are added. Consent automation isn't enabled where not required.", "cookie")


def order_receipt(request, order_number):
    order = _order_for_receipt(request, order_number)
    return render(request, "kitchen/food_receipt.html", {"order": order, "title": "Order receipt", "document_type": "RECEIPT"})


def invoice(request, order_number):
    order = _order_for_receipt(request, order_number)
    invoice_record, _ = Invoice.objects.using("kitchen").get_or_create(order=order, defaults={"invoice_number": f"IMK-INV{order.pk:06d}", "notes": "No payment success inferred."})
    return render(request, "kitchen/food_receipt.html", {"order": order, "invoice": invoice_record, "title": "Invoice", "document_type": "INVOICE"})


def _order_for_receipt(request, order_number):
    order = get_object_or_404(Order.objects.using("kitchen").prefetch_related("items", "payments").select_related("customer"), order_number=order_number)
    user = current_user(request)
    if not user:
        raise PermissionDenied
    if order.customer_id != user.pk and not is_admin(user):
        raise PermissionDenied
    return order


def receipt_download(request, order_number):
    return _receipt_download(request, order_number, attachment=True)


def _receipt_download(request, order_number, attachment=False):
    response = order_receipt(request, order_number)
    if attachment:
        response["Content-Disposition"] = f'attachment; filename="{order_number}-receipt.html"'
    return response


def invoice_download(request, order_number):
    response = invoice(request, order_number)
    response["Content-Disposition"] = f'attachment; filename="{order_number}-invoice.html"'
    return response


def kitchen_ticket(request, order_number):
    order = get_object_or_404(Order.objects.using("kitchen").prefetch_related("items"), order_number=order_number)
    user = current_user(request)
    if not is_owner(user):
        raise PermissionDenied
    return render(request, "kitchen/food_kitchen_ticket.html", {"order": order})
