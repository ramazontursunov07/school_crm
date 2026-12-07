from django.contrib import admin

from .models import Course, Enrollment, Group, Guardian, Lead, Student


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


@admin.register(Course)
class CourseAdmin(admin.ModelAdmin):
    list_display = ("name", "organization", "price_monthly", "is_active")
    list_filter = ("is_active",)
    search_fields = ("name", "organization__name")


@admin.register(Group)
class GroupAdmin(admin.ModelAdmin):
    list_display = ("name", "organization", "course", "teacher", "status")
    list_filter = ("status",)
    search_fields = ("name", "organization__name")


@admin.register(Enrollment)
class EnrollmentAdmin(admin.ModelAdmin):
    list_display = ("student", "group", "status", "joined_at", "left_at")
    list_filter = ("status",)
    