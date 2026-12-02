from django.contrib import admin
from django.contrib.auth.admin import UserAdmin

from .models import User


@admin.register(User)
class CustomUserAdmin(UserAdmin):
    list_display = ("username", "email", "role", "is_active", "date_joined")
    list_filter = ("role", "is_active")
    fieldsets = tuple(UserAdmin.fieldsets or ()) + (("Platform", {"fields": ("role", "phone", "avatar")}),) # type: ignore
    add_fieldsets = tuple(UserAdmin.add_fieldsets or ()) + (("Platform", {"fields": ("role", "email", "phone")}),)
