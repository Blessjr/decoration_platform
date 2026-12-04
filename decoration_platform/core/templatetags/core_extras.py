from decimal import Decimal, InvalidOperation

from django import template
from django.conf import settings
from django.utils.html import format_html
from django.utils.safestring import SafeString, mark_safe

register = template.Library()


@register.simple_tag
def stars(rating):
    """Render a 1-5 star rating, screen-reader friendly."""
    try:
        r = max(0, min(5, int(round(float(rating)))))
    except (TypeError, ValueError):
        r = 0
    icon = '<svg class="icon icon--star" aria-hidden="true" focusable="false"><use href="#icon-star"></use></svg>'
    visible = ''.join(
        icon if index < r else f'<span class="off">{icon}</span>'
        for index in range(5)
    )
    return format_html(
        '<span class="stars" aria-hidden="true">{visible}</span>'
        '<span class="visually-hidden">{r} out of 5 stars</span>',
        visible=mark_safe(visible),
        r=r,
    )


@register.filter
def status_class(status):
    return {
        "PENDING": "warn", "ACCEPTED": "ok", "REJECTED": "bad",
        "COMPLETED": "info", "CANCELLED": "muted",
    }.get(status, "muted")


@register.filter
def get_item(d, key):
    return d.get(key)


@register.filter
def money(value):
    """Format a number as US-dollar currency: $1,234.56 style.

    Whole-dollar amounts render without cents. None renders an em dash.
    """
    if value is None or value == "":
        return mark_safe("&mdash;")
    try:
        number = Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError):
        return mark_safe("&mdash;")
    symbol = getattr(settings, "CURRENCY_SYMBOL", "$")
    currency_code = getattr(settings, "CURRENCY_CODE", "USD")
    # Round to cents for display; show cents only when non-zero.
    cents = number.quantize(Decimal("0.01"))
    if cents == cents.to_integral_value():
        formatted = f"{int(cents):,}"
    else:
        formatted = f"{cents:,.2f}"
    return format_html(
        '<span class="money"><span aria-hidden="true">{symbol}{formatted}</span>'
        '<span class="visually-hidden">{formatted} {currency_code}</span></span>',
        symbol=symbol, formatted=formatted, currency_code=currency_code,
    )


@register.filter
def phone_href(value) -> str:
    """Normalize a human phone number into a `tel:` href (keep leading +)."""
    raw = (value or "").strip()
    if not raw:
        return ""
    plus = raw.startswith("+")
    digits = "".join(ch for ch in raw if ch.isdigit())
    if not digits:
        return ""
    return f"tel:{'+' if plus else ''}{digits}"


@register.filter
def whatsapp_href(value) -> str:
    """Normalize a phone number into a wa.me link (digits + country code, no +)."""
    digits = "".join(ch for ch in (value or "") if ch.isdigit())
    return f"https://wa.me/{digits}" if digits else ""


@register.filter
def render_field(field) -> SafeString:
    """Render a bound form field with full ARIA wiring.

    Adds ``aria-invalid`` and ``aria-describedby`` pointing at the help text
    and error list ids, so screen-reader users get the same guidance.
    """
    attrs = {}
    describedby = []
    auto_id = field.auto_id or ""
    if field.help_text and auto_id:
        describedby.append(f"{auto_id}_helptext")
    if field.errors and auto_id:
        attrs["aria-invalid"] = "true"
        describedby.append(f"{auto_id}_errors")
    if describedby:
        attrs["aria-describedby"] = " ".join(describedby)
    if field.field.required:
        attrs["aria-required"] = "true"
    return field.as_widget(attrs=attrs)
