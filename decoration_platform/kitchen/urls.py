from django.urls import path

from . import views

app_name = "kitchen"
urlpatterns = [
    path("", views.landing, name="landing"),
    path("login/", views.KitchenLoginView.as_view(), name="kitchen_login"),
    path("spaces/", views.kitchen_list, name="list"),
    path("spaces/<int:pk>/", views.kitchen_detail, name="detail"),
    path("spaces/<int:pk>/book/", views.kitchen_booking_create, name="booking_create"),
    path("spaces/<int:pk>/review/", views.kitchen_review_create, name="review_create"),
    path("spaces/<int:pk>/favorite/", views.toggle_favorite, name="toggle_favorite"),
    path("spaces/<int:pk>/media/", views.owner_kitchen_media_upload, name="media_upload"),
    # client
    path("client/", views.client_dashboard, name="client_dashboard"),
    path("client/bookings/", views.client_bookings, name="client_bookings"),
    path("client/bookings/<int:pk>/", views.client_booking_detail, name="client_booking_detail"),
    path("client/bookings/<int:pk>/cancel/", views.kitchen_booking_cancel, name="booking_cancel"),
    path("client/favorites/", views.client_favorites, name="client_favorites"),
    path("client/reviews/", views.client_reviews, name="client_reviews"),
    # owner / professional cook
    path("owner/", views.owner_dashboard, name="owner_dashboard"),
    path("owner/kitchens/", views.owner_kitchens, name="owner_kitchens"),
    path("owner/kitchens/new/", views.owner_kitchen_form, name="owner_kitchen_create"),
    path("owner/kitchens/<int:pk>/edit/", views.owner_kitchen_form, name="owner_kitchen_edit"),
    path("owner/kitchens/<int:pk>/delete/", views.owner_kitchen_delete, name="owner_kitchen_delete"),
    path("owner/kitchens/<int:pk>/toggle/", views.owner_kitchen_toggle, name="owner_kitchen_toggle"),
    path("owner/kitchens/<int:pk>/unavailable/", views.owner_kitchen_unavailable, name="owner_kitchen_unavailable"),
    path("owner/bookings/", views.owner_bookings, name="owner_bookings"),
    path("owner/bookings/<int:pk>/", views.owner_booking_detail, name="owner_booking_detail"),
    path("owner/bookings/<int:pk>/<str:action>/", views.owner_booking_action, name="owner_booking_action"),
    path("owner/clients/", views.owner_clients, name="owner_clients"),
    path("owner/reviews/", views.owner_reviews, name="owner_reviews"),
    path("owner/reviews/<int:pk>/toggle/", views.owner_review_toggle, name="owner_review_toggle"),
    path("owner/reviews/<int:pk>/reply/", views.owner_review_reply, name="owner_review_reply"),
    # admin
    path("admin/", views.admin_dashboard, name="admin_dashboard"),
]
