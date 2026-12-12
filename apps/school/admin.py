from django.contrib import admin

from .models import (
    AcademicYear,
    Admission,
    BellPeriod,
    Classroom,
    ClassEnrollment,
    CurriculumItem,
    GradeLevel,
    Holiday,
    SchoolAttendance,
    SchoolClass,
    SchoolExam,
    SchoolGrade,
    SchoolHomework,
    SchoolLesson,
    SchoolSettings,
    SchoolStudent,
    StaffProfile,
    Subject,
    TeachingAssignment,
    Term,
    TimetableEntry,
)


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


@admin.register(Subject)
class SubjectAdmin(admin.ModelAdmin):
    list_display = ("name", "organization", "is_active")
    search_fields = ("name", "organization__name")


@admin.register(CurriculumItem)
class CurriculumItemAdmin(admin.ModelAdmin):
    list_display = ("level", "subject", "hours_per_week", "organization")


@admin.register(TeachingAssignment)
class TeachingAssignmentAdmin(admin.ModelAdmin):
    list_display = ("school_class", "subject", "teacher", "organization")


@admin.register(SchoolStudent)
class SchoolStudentAdmin(admin.ModelAdmin):
    list_display = ("full_name", "organization", "status", "birth_date")
    list_filter = ("status",)
    search_fields = ("first_name", "last_name", "phone", "organization__name")


@admin.register(ClassEnrollment)
class ClassEnrollmentAdmin(admin.ModelAdmin):
    list_display = ("student", "school_class", "status", "joined_on", "left_on")
    list_filter = ("status",)


@admin.register(Admission)
class AdmissionAdmin(admin.ModelAdmin):
    list_display = ("last_name", "first_name", "organization", "year", "level", "status")
    list_filter = ("status",)
    search_fields = ("first_name", "last_name", "guardian_phone", "organization__name")


@admin.register(Classroom)
class ClassroomAdmin(admin.ModelAdmin):
    list_display = ("name", "organization", "kind", "capacity", "is_active")
    search_fields = ("name", "organization__name")


@admin.register(BellPeriod)
class BellPeriodAdmin(admin.ModelAdmin):
    list_display = ("organization", "number", "start_time", "end_time")


@admin.register(TimetableEntry)
class TimetableEntryAdmin(admin.ModelAdmin):
    list_display = ("school_class", "assignment", "weekday", "period", "classroom")


@admin.register(Holiday)
class HolidayAdmin(admin.ModelAdmin):
    list_display = ("name", "organization", "kind", "start_date", "end_date")


@admin.register(SchoolLesson)
class SchoolLessonAdmin(admin.ModelAdmin):
    list_display = ("school_class", "assignment", "date", "period", "status")
    list_filter = ("status",)


@admin.register(SchoolAttendance)
class SchoolAttendanceAdmin(admin.ModelAdmin):
    list_display = ("lesson", "student", "status")


@admin.register(SchoolGrade)
class SchoolGradeAdmin(admin.ModelAdmin):
    list_display = ("student", "assignment", "kind", "value", "date")


@admin.register(SchoolHomework)
class SchoolHomeworkAdmin(admin.ModelAdmin):
    list_display = ("title", "school_class", "due_date")


@admin.register(SchoolExam)
class SchoolExamAdmin(admin.ModelAdmin):
    list_display = ("title", "school_class", "kind", "date")


@admin.register(StaffProfile)
class StaffProfileAdmin(admin.ModelAdmin):
    list_display = ("user", "organization", "position", "employment_type", "hired_on")
    search_fields = ("user__username", "position", "organization__name")
    raw_id_fields = ("user",)
