"""Function-calling tools for the AI assistant, with per-role permissions.

Safety guarantees (enforced here, not just in the prompt):
- No invented prices/availability: tools read the real database; pricing is returned verbatim.
- No auto-confirmation: `prepare_booking_request` returns a DRAFT only. Nothing creates/accepts/declines a booking.
- No auto-payment: there are no payment/refund tools at all.
- Per-role permissions: every tool declares which roles may use it; `execute_tool` re-checks.
- No cross-client data: client tools are scoped to the current user; owner tools need OWNER/ADMIN;
  superadmin tools need ADMIN/superuser; nothing returns another client's private data to a client.
"""

from __future__ import annotations

from django.db.models import Avg, Count, Sum
from django.utils import timezone

# --------------------------------------------------------------------------- roles
CLIENT = "CLIENT"
OWNER = "OWNER"
ADMIN = "ADMIN"


def _role(user) -> str:
    if user is None or not getattr(user, "is_authenticated", False):
        return "ANON"
    return getattr(user, "effective_role", None) or CLIENT


def _is_staff(user) -> bool:
    return _role(user) in (OWNER, ADMIN)


def _is_admin(user) -> bool:
    return _role(user) == ADMIN or getattr(user, "is_superuser", False)


# --------------------------------------------------------------------------- schema helpers
def _tool(name, description, props, required=None, roles=("ANON", CLIENT, OWNER, ADMIN)):
    return {
        "name": name,
        "description": description,
        "input_schema": {"type": "object", "properties": props, "required": required or []},
        "_roles": list(roles),
    }


def _p(desc, typ="string", **extra):
    return {"type": typ, "description": desc, **extra}


# --------------------------------------------------------------------------- tool catalog
def tool_catalog():
    """Anthropic-style tool schemas. `_roles` is stripped before sending to the provider."""
    S = []
    # ---- available to everyone ----
    S.append(_tool("list_services", "List active decoration services/packages with REAL prices from the database.", {
        "category": _p("Optional category name to filter."), "query": _p("Optional text search."),
    }))
    S.append(_tool("get_service", "Get full details + REAL price for one service by id.", {"id": _p("Service id.", "integer")}, ["id"]))
    S.append(_tool("get_business_info", "Business name, tagline, contact details, address, socials.", {}))
    S.append(_tool("get_faq", "Search owner-written FAQs.", {"query": _p("Optional keyword.")}))
    S.append(_tool("check_availability", "Check if the business already has an accepted booking on a date. Returns real data; does NOT reserve anything.", {
        "date": _p("Date YYYY-MM-DD."), "service_id": _p("Optional service id.", "integer"),
    }, ["date"]))
    S.append(_tool("check_price", "Return the real starting price for a service. Never invents prices; 'price on request' if none.", {
        "service_id": _p("Service id.", "integer"),
    }, ["service_id"]))
    S.append(_tool("get_reviews", "Public visible reviews + average rating.", {"service_id": _p("Optional service id.", "integer")}))

    # ---- client ----
    S.append(_tool("prepare_booking_request", "Draft a booking request for the user to REVIEW and submit themselves. Does NOT create or confirm a booking.", {
        "service_id": _p("Service id.", "integer"), "event_date": _p("YYYY-MM-DD."),
        "event_time": _p("Optional HH:MM."), "event_type": _p("Optional type of decoration."),
        "event_location": _p("Location."), "guest_count": _p("Optional.", "integer"),
        "budget": _p("Optional budget number.", "number"), "notes": _p("Optional notes."),
    }, ["service_id", "event_date", "event_location"], roles=(CLIENT, OWNER, ADMIN)))
    S.append(_tool("list_my_bookings", "The current client's bookings.", {"status": _p("Optional status filter.")}, roles=(CLIENT,)))
    S.append(_tool("get_my_booking", "One of the current client's bookings by id.", {"id": _p("Booking id.", "integer")}, ["id"], roles=(CLIENT,)))
    S.append(_tool("my_reviews", "Reviews the current client has written.", {}, roles=(CLIENT,)))
    S.append(_tool("my_open_reviews", "Completed bookings of the current client not yet reviewed.", {}, roles=(CLIENT,)))
    S.append(_tool("my_messages", "The current client's message conversations.", {}, roles=(CLIENT, OWNER, ADMIN)))

    # ---- owner ----
    S.append(_tool("owner_overview", "Owner KPIs: counts by status, revenue, reviews.", {}, roles=(OWNER, ADMIN)))
    S.append(_tool("owner_pending_bookings", "Pending requests awaiting owner decision.", {}, roles=(OWNER, ADMIN)))
    S.append(_tool("owner_upcoming", "Accepted upcoming bookings.", {"days": _p("Lookahead days.", "integer")}, roles=(OWNER, ADMIN)))
    S.append(_tool("owner_recent_bookings", "Most recent bookings.", {"limit": _p("Max.", "integer")}, roles=(OWNER, ADMIN)))
    S.append(_tool("list_clients", "Registered clients (name/username/email/bookings). Owner-only.", {}, roles=(OWNER, ADMIN)))
    S.append(_tool("revenue_summary", "Quoted revenue on completed bookings + totals.", {}, roles=(OWNER, ADMIN)))
    S.append(_tool("popular_services", "Most-booked services.", {}, roles=(OWNER, ADMIN)))
    S.append(_tool("draft_reply", "Draft a polite reply to a client. Does NOT send anything.", {"booking_id": _p("Booking id.", "integer"), "tone": _p("Optional tone.")}, ["booking_id"], roles=(OWNER, ADMIN)))

    # ---- superadmin ----
    S.append(_tool("platform_overview", "Platform-wide counts: users, owners, bookings, reviews, messages.", {}, roles=(ADMIN,)))
    S.append(_tool("list_users", "All users + roles + active state. Superadmin-only.", {"role": _p("Optional role."), "query": _p("Optional search.")}, roles=(ADMIN,)))
    S.append(_tool("list_owners", "Business-owner accounts. Superadmin-only.", {}, roles=(ADMIN,)))
    S.append(_tool("platform_recent_activity", "Recent bookings/registrations/reviews. Superadmin-only.", {}, roles=(ADMIN,)))
    S.append(_tool("platform_reports", "Booking + revenue + review aggregates. Superadmin-only.", {}, roles=(ADMIN,)))
    S.append(_tool("audit_log", "Recent sensitive admin actions. Superadmin-only.", {}, roles=(ADMIN,)))
    return S


def _strip_roles(tool):
    return {k: v for k, v in tool.items() if k != "_roles"}


def anthropic_tools(user):
    return [_strip_roles(t) for t in tool_catalog() if _role(user) in t["_roles"]]


def openai_tools(user):
    return [{"type": "function", "function": _strip_roles(t)} for t in tool_catalog() if _role(user) in t["_roles"]]


def _permitted(name, user) -> bool:
    for t in tool_catalog():
        if t["name"] == name:
            return _role(user) in t["_roles"]
    return False


# --------------------------------------------------------------------------- execution
def execute_tool(name, args, user):
    """Execute a permitted tool. Returns a JSON-serializable dict. Never raises."""
    try:
        if not _permitted(name, user):
            return {"error": "not permitted for your role"}
        args = args or {}
        return _dispatch(name, args, user)
    except Exception as exc:  # noqa: BLE001
        return {"error": f"tool failed: {exc}"}


def _dispatch(name, args, user):
    from bookings.models import Booking, Review
    from catalog.models import Service, ServiceCategory
    from chatbot.models import FAQ
    from core.models import SiteSettings

    role = _role(user)

    if name == "list_services":
        qs = Service.objects.filter(is_active=True).select_related("category")
        if args.get("category"):
            qs = qs.filter(category__name__icontains=args["category"])
        if args.get("query"):
            from django.db.models import Q
            q = args["query"]
            qs = qs.filter(Q(name__icontains=q) | Q(description__icontains=q))
        return {"services": [_service_brief(s) for s in qs[:50]]}

    if name == "get_service":
        s = Service.objects.filter(pk=args.get("id"), is_active=True).select_related("category").first()
        return _service_brief(s) if s else {"error": "service not found"}

    if name == "check_price":
        s = Service.objects.filter(pk=args.get("service_id"), is_active=True).first()
        if not s:
            return {"error": "service not found"}
        if s.starting_price is None:
            return {"service_id": s.pk, "name": s.name, "price": None, "display": "price on request"}
        return {"service_id": s.pk, "name": s.name, "price": str(s.starting_price),
                "currency": __import__("django.conf", fromlist=["settings"]).settings.CURRENCY_CODE,
                "display": f"from {s.starting_price}", "note": "real starting price; final quote after reviewing event"}

    if name == "get_business_info":
        s = SiteSettings.load()
        return {"site_name": s.site_name, "tagline": s.tagline, "about": s.about_text,
                "contact_phone": s.contact_phone, "contact_email": s.contact_email, "address": s.address,
                "whatsapp": s.whatsapp, "facebook": s.facebook_url, "instagram": s.instagram_url, "tiktok": s.tiktok_url}

    if name == "get_faq":
        qs = FAQ.objects.filter(is_active=True)
        if args.get("query"):
            from django.db.models import Q
            q = args["query"]
            qs = qs.filter(Q(question__icontains=q) | Q(answer__icontains=q) | Q(keywords__icontains=q))
        return {"faqs": [{"question": f.question, "answer": f.answer} for f in qs[:30]]}

    if name == "check_availability":
        from datetime import date
        try:
            d = date.fromisoformat(args["date"])
        except (ValueError, KeyError, TypeError):
            return {"error": "invalid date, use YYYY-MM-DD"}
        qs = Booking.objects.filter(status=Booking.Status.ACCEPTED, event_date=d)
        if args.get("service_id"):
            qs = qs.filter(service_id=args["service_id"])
        return {"date": d.isoformat(), "accepted_bookings_that_day": qs.count(),
                "has_conflict": qs.exists(), "note": "informational only; availability not reserved"}

    if name == "get_reviews":
        qs = Review.objects.filter(is_visible=True)
        if args.get("service_id"):
            qs = qs.filter(service_id=args["service_id"])
        agg = qs.aggregate(avg=Avg("rating"), n=Count("id"))
        return {"average": round(agg["avg"] or 0, 2), "count": agg["n"] or 0,
                "reviews": [{"rating": r.rating, "comment": r.comment[:300], "verified": r.is_verified} for r in qs[:15]]}

    if name == "prepare_booking_request":
        s = Service.objects.filter(pk=args.get("service_id"), is_active=True).first()
        if not s:
            return {"error": "service not found"}
        draft = {
            "service_id": s.pk, "service_name": s.name,
            "event_date": args.get("event_date"), "event_time": args.get("event_time"),
            "event_type": args.get("event_type") or "", "event_location": args.get("event_location"),
            "guest_count": args.get("guest_count"), "budget": args.get("budget"), "notes": args.get("notes") or "",
        }
        return {"draft": draft,
                "next_steps": "Review this draft and submit it yourself on the booking form. NOTHING has been created, confirmed, or charged.",
                "submit_url": f"/client/book/{s.pk}/" if s else None,
                "starting_price": (str(s.starting_price) if s.starting_price is not None else None)}

    # client-scoped
    if role == CLIENT:
        from bookings.models import Review as _R
        if name == "list_my_bookings":
            qs = Booking.objects.filter(client=user).select_related("service")
            if args.get("status"):
                qs = qs.filter(status=args["status"])
            return {"bookings": [_booking_brief(b) for b in qs[:50]]}
        if name == "get_my_booking":
            b = Booking.objects.filter(pk=args.get("id"), client=user).select_related("service").first()
            return _booking_brief(b) if b else {"error": "not found"}
        if name == "my_reviews":
            return {"reviews": [{"service": r.service.name, "rating": r.rating, "comment": r.comment[:200],
                                 "verified": r.is_verified} for r in _R.objects.filter(client=user).select_related("service")[:50]]}
        if name == "my_open_reviews":
            done = Booking.objects.filter(client=user, status=Booking.Status.COMPLETED).select_related("service")
            reviewed = set(_R.objects.filter(client=user).values_list("service_id", flat=True))
            return {"to_review": [{"service_id": b.service_id, "service": b.service.name, "reference": b.reference}
                                  for b in done if b.service_id not in reviewed][:50]}

    if name == "my_messages":
        from messaging.models import Conversation
        qs = Conversation.objects.filter(client=user) if role == CLIENT else Conversation.objects.all()
        return {"conversations": [{"id": c.pk, "subject": c.subject, "updated": c.updated_at.isoformat()} for c in qs[:30]]}

    # ---- owner ----
    if _is_staff(user):
        if name == "owner_overview":
            counts = {s: Booking.objects.filter(status=s).count() for s in Booking.Status.values}
            rev = Booking.objects.filter(status=Booking.Status.COMPLETED).aggregate(t=Sum("quoted_price"))["t"]
            rv = Review.objects.filter(is_visible=True).aggregate(avg=Avg("rating"), n=Count("id"))
            return {"bookings": counts, "total": sum(counts.values()), "revenue_completed": str(rev or 0),
                    "reviews": {"average": round(rv["avg"] or 0, 2), "count": rv["n"] or 0},
                    "services": Service.objects.filter(is_active=True).count()}
        if name == "owner_pending_bookings":
            return {"bookings": [_booking_brief(b) for b in Booking.objects.filter(status=Booking.Status.PENDING).select_related("client", "service")[:30]]}
        if name == "owner_upcoming":
            days = int(args.get("days") or 14)
            from datetime import timedelta
            end = timezone.localdate() + timedelta(days=days)
            qs = Booking.objects.filter(status=Booking.Status.ACCEPTED, event_date__gte=timezone.localdate(), event_date__lte=end).select_related("client", "service").order_by("event_date")
            return {"bookings": [_booking_brief(b) for b in qs[:30]]}
        if name == "owner_recent_bookings":
            limit = int(args.get("limit") or 10)
            return {"bookings": [_booking_brief(b) for b in Booking.objects.select_related("client", "service")[:max(1, min(50, limit))]]}
        if name == "list_clients":
            from accounts.models import User
            users = User.objects.filter(role=User.Role.CLIENT).annotate(n=Count("bookings")).order_by("-n", "username")[:100]
            return {"clients": [{"username": u.username, "name": u.display_name, "email": u.email, "bookings": u.n, "active": u.is_active} for u in users]}
        if name == "revenue_summary":
            completed = Booking.objects.filter(status=Booking.Status.COMPLETED)
            return {"completed": completed.count(), "revenue": str(completed.aggregate(t=Sum("quoted_price"))["t"] or 0),
                    "currency": __import__("django.conf", fromlist=["settings"]).settings.CURRENCY_CODE,
                    "pending": Booking.objects.filter(status=Booking.Status.PENDING).count()}
        if name == "popular_services":
            rows = Service.objects.annotate(n=Count("bookings")).order_by("-n")[:10]
            return {"services": [{"id": s.pk, "name": s.name, "bookings": s.n} for s in rows]}
        if name == "draft_reply":
            b = Booking.objects.filter(pk=args.get("booking_id")).select_related("client", "service").first()
            if not b:
                return {"error": "booking not found"}
            return {"booking": _booking_brief(b),
                    "draft": f"Dear {b.client.display_name}, thank you for your booking request for {b.service.name} on {b.event_date:%B %d, %Y}. ...",
                    "next_steps": "Review and send this yourself. NOTHING has been sent."}

    # ---- superadmin ----
    if _is_admin(user):
        from accounts.models import User
        from chatbot.models import ChatMessage, ChatSession
        from messaging.models import Conversation, Message
        if name == "platform_overview":
            return {"users": User.objects.count(), "clients": User.objects.filter(role=CLIENT).count(),
                    "owners": User.objects.filter(role=OWNER).count(), "admins": User.objects.filter(role=ADMIN).count(),
                    "bookings": Booking.objects.count(), "reviews": Review.objects.count(),
                    "conversations": Conversation.objects.count(), "messages": Message.objects.count(),
                    "chat_sessions": ChatSession.objects.count(), "chat_messages": ChatMessage.objects.count()}
        if name == "list_users":
            qs = User.objects.all()
            if args.get("role"):
                qs = qs.filter(role=args["role"])
            if args.get("query"):
                from django.db.models import Q
                q = args["query"]
                qs = qs.filter(Q(username__icontains=q) | Q(email__icontains=q) | Q(first_name__icontains=q) | Q(last_name__icontains=q))
            return {"users": [{"username": u.username, "name": u.display_name, "email": u.email, "role": u.effective_role,
                               "superuser": u.is_superuser, "active": u.is_active} for u in qs[:100]]}
        if name == "list_owners":
            return {"owners": [{"username": u.username, "name": u.display_name, "email": u.email, "active": u.is_active}
                               for u in User.objects.filter(role=OWNER)[:100]]}
        if name == "platform_recent_activity":
            return {"recent_bookings": [_booking_brief(b) for b in Booking.objects.select_related("client", "service")[:10]],
                    "recent_users": [{"username": u.username, "role": u.effective_role, "joined": u.date_joined.isoformat()} for u in User.objects.order_by("-date_joined")[:10]],
                    "recent_reviews": [{"rating": r.rating, "service": r.service.name} for r in Review.objects.select_related("service")[:10]]}
        if name == "platform_reports":
            completed = Booking.objects.filter(status=Booking.Status.COMPLETED)
            return {"bookings_total": Booking.objects.count(), "completed": completed.count(),
                    "revenue": str(completed.aggregate(t=Sum("quoted_price"))["t"] or 0),
                    "new_users": User.objects.count(), "reviews": Review.objects.count(),
                    "status_breakdown": {s: Booking.objects.filter(status=s).count() for s in Booking.Status.values}}
        if name == "audit_log":
            from core.models import AuditLog
            return {"entries": [{"time": a.created_at.isoformat(), "actor": a.actor_label, "action": a.action, "summary": a.summary}
                                for a in AuditLog.objects.all()[:30]]}

    return {"error": "unknown or not permitted tool"}


def _service_brief(s):
    return {"id": s.pk, "name": s.name, "category": s.category.name if s.category else None,
            "short_description": s.short_description, "description": s.description[:400],
            "starting_price": (str(s.starting_price) if s.starting_price is not None else None),
            "price_display": (f"from {s.starting_price}" if s.starting_price is not None else "price on request"),
            "duration_note": s.duration_note}


def _booking_brief(b):
    return {"id": b.pk, "reference": b.reference, "client": b.client.display_name, "service": b.service.name,
            "event_date": b.event_date.isoformat(), "event_time": (b.event_time.isoformat() if b.event_time else None),
            "event_type": b.event_type, "location": b.event_location, "guest_count": b.guest_count,
            "budget": (str(b.budget) if b.budget is not None else None), "status": b.status,
            "quoted_price": (str(b.quoted_price) if b.quoted_price is not None else None),
            "owner_response": b.owner_response[:200]}
