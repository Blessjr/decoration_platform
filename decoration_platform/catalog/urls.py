from django.urls import path

from . import views

app_name = "catalog"
urlpatterns = [
    path("", views.service_list, name="services"),
    path("gallery/", views.gallery, name="gallery"),
    path("<int:pk>/", views.service_detail, name="detail"),
]
