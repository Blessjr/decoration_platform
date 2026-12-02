from django.urls import path

from . import views

app_name = "client_portal"
urlpatterns = [
    path("", views.dashboard, name="dashboard"),
    path("book/<int:service_id>/", views.booking_create, name="booking_create"),
    path("bookings/", views.booking_list, name="booking_list"),
    path("bookings/<int:pk>/", views.booking_detail, name="booking_detail"),
    path("bookings/<int:pk>/cancel/", views.booking_cancel, name="booking_cancel"),
    path("reviews/", views.my_reviews, name="my_reviews"),
    path("review/<int:service_id>/", views.review_create, name="review_create"),
]
