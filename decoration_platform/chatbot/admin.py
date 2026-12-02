from django.contrib import admin

from .models import FAQ, ChatMessage, ChatSession

admin.site.register(FAQ)
admin.site.register(ChatSession)
admin.site.register(ChatMessage)
