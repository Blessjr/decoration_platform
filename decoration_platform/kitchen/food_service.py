from decimal import Decimal, ROUND_HALF_UP
from uuid import uuid4

from django.db import transaction
from django.db.models import Q
from django.urls import reverse
from django.utils import timezone

from .food_models import Discount, FoodBusinessSettings, FoodExtra, FoodItem, FoodVariation, OrderStatusHistory
from .models import KitchenNotification


CART_SESSION_KEY = "kitchen_food_cart"
CENT = Decimal("0.01")
ZERO = Decimal("0.00")


def money(value):
    return Decimal(value or ZERO).quantize(CENT, rounding=ROUND_HALF_UP)


def current_user(request):
    from .auth import kitchen_user
    return kitchen_user(request)


def is_admin(user):
    return bool(user and (getattr(user, "is_superuser", False) or getattr(user, "effective_role", "") == "ADMIN"))


def is_owner(user):
    return bool(user and (is_admin(user) or getattr(user, "effective_role", "") == "OWNER"))


def notify(user, message, link="", notification_type="ORDER"):
    if user is None:
        return None
    return KitchenNotification.objects.using("kitchen").create(user=user, message=message[:240], link=link[:200])


def notify_order(order, message, link=None):
    link = link or reverse("kitchen:order_detail", args=[order.order_number])
    if order.customer_id:
        notify(order.customer, message, link)
    staff = []
    try:
        from .models import KitchenUser
        staff = list(KitchenUser.objects.using("kitchen").filter(is_active=True, role__in=["OWNER", "ADMIN"]))
    except Exception:
        staff = []
    for member in staff:
        if order.customer_id != member.pk:
            notify(member, message, reverse("kitchen:owner_order_detail", args=[order.order_number]) if is_owner(member) else link)


def cart_entries(request):
    raw = request.session.get(CART_SESSION_KEY, [])
    if not isinstance(raw, list):
        return []
    return [entry for entry in raw if isinstance(entry, dict)]


def save_cart(request, entries):
    request.session[CART_SESSION_KEY] = entries
    request.session.modified = True


def cart_count(request):
    total = 0
    for entry in cart_entries(request):
        try:
            total += max(1, int(entry.get("quantity", 1)))
        except (TypeError, ValueError):
            total += 1
    return total


def _ids(value):
    if not isinstance(value, list):
        return []
    result = []
    for item in value:
        try:
            result.append(int(item))
        except (TypeError, ValueError):
            continue
    return result


def cart_lines(request):
    lines = []
    valid_entries = []
    session_changed = False
    for entry in cart_entries(request):
        try:
            meal_id = int(entry.get("meal_id"))
            quantity = max(1, min(99, int(entry.get("quantity", 1))))
        except (TypeError, ValueError):
            session_changed = True
            continue
        meal = FoodItem.objects.using("kitchen").filter(pk=meal_id).select_related("category").prefetch_related("extras", "variations").first()
        if meal is None or not meal.orderable:
            session_changed = True
            continue
        variation = None
        variation_id = entry.get("variation_id")
        if variation_id:
            try:
                variation = meal.variations.filter(pk=int(variation_id), is_available=True).first()
            except (TypeError, ValueError):
                variation = None
        extra_ids = _ids(entry.get("extra_ids", []))
        available_extras = list(meal.extras.filter(is_available=True, pk__in=extra_ids).order_by("kind", "name"))
        selected_extra_ids = [extra.pk for extra in available_extras]
        session_changed = session_changed or selected_extra_ids != extra_ids
        extra_total = sum((extra.price for extra in available_extras), ZERO)
        variation_adjustment = variation.price_adjustment if variation else ZERO
        unit_price = max(ZERO, money(meal.current_price + variation_adjustment + extra_total))
        instructions = str(entry.get("instructions", ""))[:1000]
        customization = {
            "variation": variation.name if variation else "",
            "extras": [{"name": extra.name, "kind": extra.kind, "price": str(money(extra.price))} for extra in available_extras],
            "spice_level": str(entry.get("spice_level", ""))[:40],
            "allergy_notes": str(entry.get("allergy_notes", ""))[:1000],
            "dietary_requirements": str(entry.get("dietary_requirements", ""))[:1000],
            "side_dishes": [extra.name for extra in available_extras if extra.kind == FoodExtra.Kind.SIDE],
        }
        line = {
            "key": str(entry.get("key") or uuid4().hex),
            "meal": meal,
            "meal_id": meal.pk,
            "meal_name": meal.name,
            "category_name": meal.category.name,
            "quantity": quantity,
            "unit_price": unit_price,
            "variation_id": variation.pk if variation else None,
            "variation_name": variation.name if variation else "",
            "extra_ids": selected_extra_ids,
            "available_extras": available_extras,
            "extras": customization["extras"],
            "spice_level": customization["spice_level"],
            "instructions": instructions,
            "allergy_notes": customization["allergy_notes"],
            "dietary_requirements": customization["dietary_requirements"],
            "customization": customization,
            "line_total": money(unit_price * quantity),
        }
        lines.append(line)
        normalized = dict(entry)
        normalized.update({"meal_id": meal.pk, "quantity": quantity, "extra_ids": selected_extra_ids, "key": line["key"]})
        if variation is None:
            normalized.pop("variation_id", None)
        valid_entries.append(normalized)
    if session_changed or len(valid_entries) != len(cart_entries(request)):
        save_cart(request, valid_entries)
    return lines


def find_discount(code, subtotal, discount_code=""):
    code = (code or "").strip()
    if not code:
        return None, ZERO
    discount = Discount.objects.using("kitchen").filter(code__iexact=code).first()
    if discount is None or not discount.is_usable(subtotal):
        return None, ZERO
    if discount.kind == Discount.Kind.PERCENTAGE:
        amount = money(subtotal * discount.value / Decimal("100.00"))
    else:
        amount = money(discount.value)
    return discount, min(subtotal, max(ZERO, amount))


def cart_totals(request, discount_code="", order_type="DELIVERY", delivery_zone_id=None, discount_obj=None):
    lines = cart_lines(request)
    subtotal = money(sum((line["line_total"] for line in lines), ZERO))
    settings = FoodBusinessSettings.current()
    if discount_obj is not None:
        discount_amount = ZERO
        if discount_obj.is_usable(subtotal):
            if discount_obj.kind == Discount.Kind.PERCENTAGE:
                discount_amount = money(subtotal * discount_obj.value / Decimal("100.00"))
            else:
                discount_amount = money(discount_obj.value)
            discount_amount = min(subtotal, max(ZERO, discount_amount))
    else:
        discount_obj, discount_amount = find_discount(discount_code, subtotal)
    delivery_fee = ZERO
    delivery_zone = None
    if order_type == "DELIVERY":
        from .food_models import DeliveryZone
        if delivery_zone_id:
            try:
                delivery_zone = DeliveryZone.objects.using("kitchen").filter(pk=int(delivery_zone_id), is_active=True).first()
            except (TypeError, ValueError):
                delivery_zone = None
        if delivery_zone is not None:
            delivery_fee = money(delivery_zone.fee)
            if delivery_zone.free_delivery_threshold is not None and subtotal - discount_amount >= delivery_zone.free_delivery_threshold:
                delivery_fee = ZERO
        else:
            delivery_fee = money(settings.delivery_fee)
            if settings.free_delivery_threshold is not None and subtotal - discount_amount >= settings.free_delivery_threshold:
                delivery_fee = ZERO
    taxable = max(ZERO, subtotal - discount_amount + delivery_fee)
    tax_rate = money(settings.tax_rate) / Decimal("100.00")
    tax = money(taxable * tax_rate)
    total = money(max(ZERO, subtotal - discount_amount + delivery_fee + tax))
    return {
        "lines": lines,
        "subtotal": subtotal,
        "discount": money(discount_amount),
        "delivery_fee": money(delivery_fee),
        "tax": tax,
        "total": total,
        "discount_obj": discount_obj,
        "delivery_zone": delivery_zone,
        "minimum_order": money(delivery_zone.minimum_order if delivery_zone and order_type == "DELIVERY" else settings.minimum_order),
    }


def change_order_status(order, status, user=None, note="", payment_status=None, save_fields=None):
    from .food_models import Order
    valid_statuses = set(Order.Status.values)
    if status not in valid_statuses:
        raise ValueError("Invalid kitchen order status.")
    order.status = status
    if payment_status:
        order.payment_status = payment_status
    if status in (Order.Status.CANCELLED, Order.Status.REJECTED):
        order.cancellation_reason = note or order.cancellation_reason
    order.save(using="kitchen", update_fields=(save_fields or ["status", "payment_status", "cancellation_reason", "updated_at"]))
    OrderStatusHistory.objects.using("kitchen").create(order=order, status=status, note=note, changed_by=user)
    label = order.get_status_display()
    notify_order(order, f"Order {order.order_number}: {label}. {note}".strip(), reverse("kitchen:order_detail", args=[order.order_number]))
    return order


def create_order_records(order, lines, user=None, note=""):
    from .food_models import Order, OrderItem
    with transaction.atomic(using="kitchen"):
        order.save(using="kitchen")
        if not order.order_number:
            order.order_number = f"IMK{order.pk:06d}"
            order.save(using="kitchen", update_fields=["order_number", "updated_at"])
        for line in lines:
            OrderItem.objects.using("kitchen").create(
                order=order,
                meal=line["meal"],
                meal_name=line["meal_name"],
                category_name=line["category_name"],
                unit_price=money(line["unit_price"]),
                quantity=line["quantity"],
                customization=line["customization"],
                instructions=line["instructions"],
                line_total=money(line["line_total"]),
            )
        OrderStatusHistory.objects.using("kitchen").create(order=order, status=order.status, note=note or "Order placed", changed_by=user)
    return order
