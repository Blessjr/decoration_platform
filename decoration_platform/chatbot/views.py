import json
from datetime import timedelta

from django.contrib import messages
from django.db.models import Count, Exists, OuterRef
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.conf import settings
from django.utils import timezone
from django.utils.html import strip_tags
from django.views.decorators.http import require_POST

from core.decorators import role_required
from core.models import SiteSettings

from . import engine
from .forms import FAQForm
from .models import FAQ, ChatMessage, ChatSession


def _get_session(request):
    if not request.session.session_key:
        request.session.create()
    sid = request.session.get("chat_session_id")
    chat = ChatSession.objects.filter(pk=sid).first() if sid else None
    if chat is None:
        chat = ChatSession.objects.create(
            session_key=request.session.session_key,
            user=request.user if request.user.is_authenticated else None)
        request.session["chat_session_id"] = chat.pk
    elif request.user.is_authenticated and chat.user_id is None:
        chat.user = request.user
        chat.save(update_fields=["user"])
    return chat


@require_POST
def chat_reply(request):
    """JSON endpoint used by the floating chat widget. CSRF is enforced by Django's middleware."""
    if not SiteSettings.load().chatbot_enabled:
        return JsonResponse({"reply": "The assistant is currently unavailable."}, status=503)
    try:
        payload = json.loads(request.body or "{}")
        question = strip_tags(str(payload.get("message", ""))).strip()[:500]
        image = payload.get("image")  # optional data: URL or {media_type,data}
    except (json.JSONDecodeError, TypeError, ValueError):
        return JsonResponse({"reply": "Please enter a valid question."}, status=400)
    if not question:
        return JsonResponse({"reply": "Please type a question."}, status=400)

    chat = _get_session(request)
    recent = ChatMessage.objects.filter(session=chat, role="user",
                                        created_at__gte=timezone.now() - timedelta(minutes=1)).count()
    if recent >= settings.CHATBOT_RATE_LIMIT_PER_MINUTE:
        return JsonResponse({"reply": "You're sending messages very quickly — please wait a moment."}, status=429)

    history = list(chat.messages.order_by("-created_at", "-id")[:8])[::-1]
    ChatMessage.objects.create(session=chat, role="user", text=question)
    result = engine.answer(question, history, user=(request.user if request.user.is_authenticated else None), image=image)
    ChatMessage.objects.create(session=chat, role="bot", text=result["reply"], source=result["source"])
    return JsonResponse({"reply": result["reply"], "links": result["links"], "source": result["source"]})


def chat_history(request):
    """Previous messages of this browser session so the widget can restore the conversation."""
    sid = request.session.get("chat_session_id")
    msgs = ChatMessage.objects.filter(session_id=sid).order_by("created_at", "id")[:40] if sid else []
    return JsonResponse({"messages": [{"role": m.role, "text": m.text} for m in msgs]})


# ----------------------------------------------------------------- management (owner + admin)
def _base_template(request):
    return "owner_portal/base.html" if request.user.effective_role == "OWNER" else "admin_portal/base.html"


@role_required("OWNER", "ADMIN")
def manage(request):
    form = FAQForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "FAQ added. The chatbot can use it immediately.")
        return redirect("chatbot:manage")
    return render(request, "chatbot/manage.html", {
        "form": form, "faqs": FAQ.objects.all(), "base_template": _base_template(request), "active": "chatbot",
        "ai_enabled": bool(settings.ANTHROPIC_API_KEY or settings.OPENAI_API_KEY),
        "chat_count": ChatSession.objects.count(),
    })


@role_required("OWNER", "ADMIN")
def faq_edit(request, pk):
    faq = get_object_or_404(FAQ, pk=pk)
    form = FAQForm(request.POST or None, instance=faq)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "FAQ updated.")
        return redirect("chatbot:manage")
    return render(request, "chatbot/faq_edit.html", {"form": form, "faq": faq,
                                                     "base_template": _base_template(request), "active": "chatbot"})


@role_required("OWNER", "ADMIN")
@require_POST
def faq_delete(request, pk):
    get_object_or_404(FAQ, pk=pk).delete()
    messages.success(request, "FAQ deleted.")
    return redirect("chatbot:manage")


@role_required("OWNER", "ADMIN")
def conversations(request):
    # Filter in SQL (Exists) and count in SQL (annotate) instead of loading
    # every message for 100 sessions and filtering in Python.
    chats = (
        ChatSession.objects.select_related("user")
        .annotate(
            message_count=Count("messages"),
            has_messages=Exists(ChatMessage.objects.filter(session=OuterRef("pk"))),
        )
        .filter(has_messages=True)
        .order_by("-created_at")[:100]
    )
    return render(request, "chatbot/conversations.html", {"chats": chats, "base_template": _base_template(request),
                                                           "active": "chatbot"})


@role_required("OWNER", "ADMIN")
def conversation_detail(request, pk):
    chat = get_object_or_404(ChatSession, pk=pk)
    return render(request, "chatbot/conversation_detail.html", {"chat": chat, "messages_list": chat.messages.all(),
                                                                "base_template": _base_template(request), "active": "chatbot"})
