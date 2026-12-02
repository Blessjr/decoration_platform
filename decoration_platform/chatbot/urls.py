from django.urls import path

from . import views

app_name = "chatbot"
urlpatterns = [
    path("reply/", views.chat_reply, name="reply"),
    path("history/", views.chat_history, name="history"),
    path("manage/", views.manage, name="manage"),
    path("manage/faq/<int:pk>/edit/", views.faq_edit, name="faq_edit"),
    path("manage/faq/<int:pk>/delete/", views.faq_delete, name="faq_delete"),
    path("manage/conversations/", views.conversations, name="conversations"),
    path("manage/conversations/<int:pk>/", views.conversation_detail, name="conversation_detail"),
]
