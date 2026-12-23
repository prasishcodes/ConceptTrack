from django.contrib import admin
from django.contrib.auth.admin import UserAdmin as BaseUserAdmin

from .models import User


@admin.register(User)
class UserAdmin(BaseUserAdmin):
    list_display = ("username", "first_name", "last_name", "role", "is_active", "is_simulated")
    list_filter = ("role", "is_active", "is_simulated")
    fieldsets = BaseUserAdmin.fieldsets + (("ConceptTrack", {"fields": ("role", "is_simulated")}),)
    add_fieldsets = BaseUserAdmin.add_fieldsets + (
        ("ConceptTrack", {"fields": ("role", "first_name", "last_name", "email")}),
    )
