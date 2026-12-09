from django.contrib import admin

from .models import AcademicYear, SchoolClass, Term


class TermInline(admin.TabularInline):
    model = Term
    extra = 0


@admin.register(AcademicYear)
class AcademicYearAdmin(admin.ModelAdmin):
    list_display = ("name", "organization", "starts_on", "ends_on", "is_current")
    list_filter = ("is_current",)
    search_fields = ("name", "organization__name")
    inlines = [TermInline]


@admin.register(SchoolClass)
class SchoolClassAdmin(admin.ModelAdmin):
    list_display = ("title", "organization", "academic_year", "homeroom_teacher", "capacity", "is_active")
    list_filter = ("is_active", "grade")
    search_fields = ("section", "organization__name")
    