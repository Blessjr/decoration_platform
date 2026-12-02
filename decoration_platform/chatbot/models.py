from django.conf import settings
from django.db import models


class FAQ(models.Model):
    """Questions/answers the owner teaches the chatbot. Used by the built-in engine AND given to the AI as context."""

    question = models.CharField(max_length=255)
    answer = models.TextField()
    keywords = models.CharField(max_length=255, blank=True, help_text="Optional extra words that should trigger this answer, comma separated.")
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "FAQ"
        verbose_name_plural = "FAQs"
        ordering = ("question",)

    def __str__(self):
        return self.question


class ChatSession(models.Model):
    session_key = models.CharField(max_length=64, db_index=True)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ("-created_at",)

    def __str__(self):
        return f"Chat #{self.pk} ({self.user or 'visitor'})"


class ChatMessage(models.Model):
    class Role(models.TextChoices):
        USER = "user", "Visitor"
        BOT = "bot", "Assistant"

    session = models.ForeignKey(ChatSession, on_delete=models.CASCADE, related_name="messages")
    role = models.CharField(max_length=4, choices=Role.choices)
    text = models.TextField()
    source = models.CharField(max_length=20, blank=True, help_text="faq / service / intent / ai / fallback")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ("created_at", "id")
