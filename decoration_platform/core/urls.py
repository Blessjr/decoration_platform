from django.urls import path

from . import views

app_name = "core"
urlpatterns = [
    path("", views.home, name="home"),
    path("about/", views.about, name="about"),
    path("terms/", views.terms, name="terms"),
    path("privacy/", views.privacy, name="privacy"),
    path("cookies/", views.cookies, name="cookies"),
    path("retention/", views.retention, name="retention"),
    path("contact/", views.contact, name="contact"),
    path("reviews/", views.reviews, name="reviews"),



    path("robots.txt", views.robots, name="robots"),
    path("notifications/", views.notifications, name="notifications"),
    path("notifications/clear/", views.notifications_clear, name="notifications_clear"),
]
