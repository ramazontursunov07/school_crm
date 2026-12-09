from django.contrib import admin

from .models import AcademicYear, GradeLevel, SchoolClass, SchoolSettings, Term


@admin.register(SchoolSettings)
class SchoolSettingsAdmin(admin.ModelAdmin):
    list_display = ("organization", "country", "grading_scale", "period_type")


@admin.register(AcademicYear)
class AcademicYearAdmin(admin.ModelAdmin):
    list_display = ("name", "organization", "start_date", "end_date", "is_current")
    search_fields = ("name", "organization__name")


@admin.register(Term)
class TermAdmin(admin.ModelAdmin):
    list_display = ("name", "year", "start_date", "end_date")


@admin.register(GradeLevel)
class GradeLevelAdmin(admin.ModelAdmin):
    list_display = ("name", "organization", "ordinal")


@admin.register(SchoolClass)
class SchoolClassAdmin(admin.ModelAdmin):
    list_display = ("__str__", "organization", "year", "homeroom_teacher", "is_active")
    search_fields = ("section", "organization__name")
