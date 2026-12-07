from django.contrib import admin

from .models import Guardian, Lead, Student


@admin.register(Student)
class StudentAdmin(admin.ModelAdmin):
    list_display = ("__str__", "organization", "status", "phone", "created_at")
    list_filter = ("status",)
    search_fields = ("first_name", "last_name", "phone", "organization__name")


@admin.register(Guardian)
class GuardianAdmin(admin.ModelAdmin):
    list_display = ("full_name", "phone", "organization")
    search_fields = ("full_name", "phone")


@admin.register(Lead)
class LeadAdmin(admin.ModelAdmin):
    list_display = ("name", "phone", "organization", "source", "status", "created_at")
    list_filter = ("status", "source")
    search_fields = ("name", "phone", "organization__name")
    