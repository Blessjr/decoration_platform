from django.urls import path

from . import views

app_name = "admin_portal"
urlpatterns = [
    path("", views.dashboard, name="dashboard"),
    path("users/", views.user_list, name="user_list"),
    path("users/new/", views.user_create, name="user_create"),
    path("users/<int:pk>/toggle/", views.user_toggle_active, name="user_toggle"),
    path("users/<int:pk>/role/", views.user_set_role, name="user_set_role"),
    path("users/<int:pk>/delete/", views.user_delete, name="user_delete"),
    path("bookings/", views.booking_list, name="booking_list"),
    path("reviews/", views.review_list, name="review_list"),
    path("reviews/<int:pk>/toggle/", views.review_toggle, name="review_toggle"),
    path("reviews/<int:pk>/delete/", views.review_delete, name="review_delete"),
    path("audit/", views.audit_log, name="audit_log"),
]
