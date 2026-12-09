from django.contrib import admin

from .models import (
    Assessment, Attendance, Course, Enrollment, Grade, Group, Guardian, Homework, HomeworkResult, Lead,
    Lesson, Material, Room, ScheduleSlot, Student, TuitionPayment, Expense, SalaryScheme, SalarySheet, SalaryPayment,
)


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


@admin.register(Room)
class RoomAdmin(admin.ModelAdmin):
    list_display = ("name", "organization", "capacity", "is_active")


@admin.register(ScheduleSlot)
class ScheduleSlotAdmin(admin.ModelAdmin):
    list_display = ("group", "weekday", "start_time", "end_time", "room", "is_active")


@admin.register(Lesson)
class LessonAdmin(admin.ModelAdmin):
    list_display = ("group", "date", "start_time", "end_time", "room", "status")
    list_filter = ("status",)


@admin.register(Attendance)
class AttendanceAdmin(admin.ModelAdmin):
    list_display = ("lesson", "student", "status", "marked_by", "marked_at")
    list_filter = ("status",)


@admin.register(Assessment)
class AssessmentAdmin(admin.ModelAdmin):
    list_display = ("title", "group", "kind", "date", "max_score")
    list_filter = ("kind",)
    search_fields = ("title", "group__name")


@admin.register(Grade)
class GradeAdmin(admin.ModelAdmin):
    list_display = ("assessment", "student", "score", "graded_at")
    search_fields = ("student__first_name", "student__last_name", "assessment__title")


@admin.register(Homework)
class HomeworkAdmin(admin.ModelAdmin):
    list_display = ("title", "group", "assigned_date", "due_date")
    search_fields = ("title", "group__name")


@admin.register(HomeworkResult)
class HomeworkResultAdmin(admin.ModelAdmin):
    list_display = ("homework", "student", "status", "score")


@admin.register(Material)
class MaterialAdmin(admin.ModelAdmin):
    list_display = ("title", "group", "file_name", "created_at")
    search_fields = ("title", "group__name")


@admin.register(TuitionPayment)
class TuitionPaymentAdmin(admin.ModelAdmin):
    list_display = ("id", "organization", "student", "group", "amount", "method", "paid_at", "status")
    list_filter = ("status", "method")
    search_fields = ("student__first_name", "student__last_name", "organization__name")


@admin.register(Expense)
class ExpenseAdmin(admin.ModelAdmin):
    list_display = ("id", "organization", "category", "amount", "spent_at", "status")
    list_filter = ("status", "category")
    search_fields = ("description", "organization__name")


@admin.register(SalaryScheme)
class SalarySchemeAdmin(admin.ModelAdmin):
    list_display = ("organization", "user", "kind", "amount", "percent", "effective_from")
    list_filter = ("kind",)


@admin.register(SalarySheet)
class SalarySheetAdmin(admin.ModelAdmin):
    list_display = ("organization", "user", "month", "total", "status")
    list_filter = ("status",)


@admin.register(SalaryPayment)
class SalaryPaymentAdmin(admin.ModelAdmin):
    list_display = ("organization", "user", "kind", "amount", "paid_at", "status")
    list_filter = ("kind", "status")
