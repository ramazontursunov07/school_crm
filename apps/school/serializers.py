from decimal import Decimal

from django.contrib.auth import get_user_model
from rest_framework import serializers

from apps.organizations.models import Branch

from .models import (
    COUNTRY_CHOICES,
    AcademicYear,
    CurriculumItem,
    GradeLevel,
    GradingScale,
    PeriodType,
    SchoolClass,
    SchoolSettings,
    Subject,
    TeachingAssignment,
    Term,
)

User = get_user_model()


class SettingsSerializer(serializers.ModelSerializer):
    # true bo'lsa, davlat andozasi qiymatlari (aniq berilmaganlari) qo'llanadi
    apply_preset = serializers.BooleanField(write_only=True, required=False, default=False)
    grading_scale_info = serializers.SerializerMethodField()

    class Meta:
        model = SchoolSettings
        fields = ["country", "grading_scale", "grading_scale_info", "pass_score", "period_type",
                  "school_week_days", "lesson_minutes", "currency", "notify_absence", "notify_debt", "apply_preset",
                  "updated_at"]
        read_only_fields = ["grading_scale_info", "updated_at"]
        extra_kwargs = {
            "pass_score": {"min_value": Decimal("0"), "max_value": Decimal("1000")},
            "school_week_days": {"min_value": 5, "max_value": 7},
            "lesson_minutes": {"min_value": 15, "max_value": 180},
        }

    def get_grading_scale_info(self, obj) -> dict:
        from .presets import SCALES

        return SCALES[obj.grading_scale]

    def validate_currency(self, value):
        value = value.strip().upper()
        if len(value) != 3 or not value.isalpha():
            raise serializers.ValidationError("Valyuta kodi 3 harfdan iborat bo'lishi kerak (masalan UZS).")
        return value


class PresetSerializer(serializers.Serializer):
    country = serializers.CharField()
    label = serializers.CharField()
    grading_scale = serializers.ChoiceField(choices=GradingScale.choices)
    pass_score = serializers.DecimalField(max_digits=5, decimal_places=2)
    period_type = serializers.ChoiceField(choices=PeriodType.choices)
    school_week_days = serializers.IntegerField()
    lesson_minutes = serializers.IntegerField()
    currency = serializers.CharField()


class ScaleSerializer(serializers.Serializer):
    code = serializers.CharField()
    label = serializers.CharField()
    kind = serializers.CharField()
    min = serializers.FloatField(required=False)
    max = serializers.FloatField(required=False)
    step = serializers.FloatField(required=False)
    letters = serializers.DictField(child=serializers.FloatField(), required=False)
    default_pass = serializers.FloatField()


class PresetsResponseSerializer(serializers.Serializer):
    countries = PresetSerializer(many=True)
    scales = ScaleSerializer(many=True)


class YearSerializer(serializers.ModelSerializer):
    class Meta:
        model = AcademicYear
        fields = ["id", "name", "start_date", "end_date", "is_current", "created_at"]
        read_only_fields = ["id", "is_current", "created_at"]

    def validate_name(self, value):
        value = value.strip()
        if not value:
            raise serializers.ValidationError("Nomni kiriting.")
        return value


class TermSerializer(serializers.ModelSerializer):
    class Meta:
        model = Term
        fields = ["id", "year", "number", "name", "start_date", "end_date"]
        read_only_fields = ["id", "year"]
        extra_kwargs = {"number": {"min_value": 1, "max_value": 6}}

    def validate_name(self, value):
        value = value.strip()
        if not value:
            raise serializers.ValidationError("Nomni kiriting.")
        return value


class LevelSerializer(serializers.ModelSerializer):
    class Meta:
        model = GradeLevel
        fields = ["id", "name", "ordinal"]
        read_only_fields = ["id"]
        extra_kwargs = {"ordinal": {"min_value": 0, "max_value": 20}}

    def validate_name(self, value):
        value = value.strip()
        if not value:
            raise serializers.ValidationError("Nomni kiriting.")
        return value


class ClassSerializer(serializers.ModelSerializer):
    year = serializers.PrimaryKeyRelatedField(queryset=AcademicYear.objects.all())
    level = serializers.PrimaryKeyRelatedField(queryset=GradeLevel.objects.all())
    branch = serializers.PrimaryKeyRelatedField(queryset=Branch.objects.all(), required=False, allow_null=True)
    homeroom_teacher = serializers.PrimaryKeyRelatedField(queryset=User.objects.all(), required=False, allow_null=True)
    name = serializers.CharField(read_only=True)
    homeroom_teacher_name = serializers.SerializerMethodField()
    students_count = serializers.SerializerMethodField()
    free_slots = serializers.SerializerMethodField()

    class Meta:
        model = SchoolClass
        fields = ["id", "name", "year", "level", "section", "branch", "homeroom_teacher",
                  "homeroom_teacher_name", "capacity", "students_count", "free_slots", "is_active", "created_at"]
        read_only_fields = ["id", "name", "homeroom_teacher_name", "students_count", "free_slots", "created_at"]
        extra_kwargs = {"capacity": {"min_value": 1, "max_value": 500}}

    def _count(self, obj) -> int:
        n = getattr(obj, "students_count", None)
        if n is None:
            n = obj.enrollments.filter(status="active").count()
        return n

    def get_students_count(self, obj) -> int:
        return self._count(obj)

    def get_free_slots(self, obj) -> int | None:
        return None if obj.capacity is None else max(obj.capacity - self._count(obj), 0)

    def get_homeroom_teacher_name(self, obj) -> str | None:
        t = obj.homeroom_teacher
        return (t.get_full_name().strip() or t.username) if t else None

    def validate_section(self, value):
        value = value.strip()
        if not value:
            raise serializers.ValidationError("Sinf harfini/raqamini kiriting (masalan A).")
        return value


def _person(user) -> str | None:
    return (user.get_full_name().strip() or user.username) if user else None


class SubjectSerializer(serializers.ModelSerializer):
    class Meta:
        model = Subject
        fields = ["id", "name", "short_name", "is_active", "created_at"]
        read_only_fields = ["id", "created_at"]

    def validate_name(self, value):
        value = value.strip()
        if not value:
            raise serializers.ValidationError("Fan nomini kiriting.")
        return value

    def validate_short_name(self, value):
        return value.strip()


class CurriculumItemSerializer(serializers.ModelSerializer):
    subject = serializers.PrimaryKeyRelatedField(queryset=Subject.objects.all())
    subject_name = serializers.CharField(source="subject.name", read_only=True)

    class Meta:
        model = CurriculumItem
        fields = ["id", "level", "subject", "subject_name", "hours_per_week"]
        read_only_fields = ["id", "level", "subject_name"]
        extra_kwargs = {"hours_per_week": {"min_value": 1, "max_value": 40}}
        validators = []


class CurriculumUpdateSerializer(serializers.Serializer):
    hours_per_week = serializers.IntegerField(min_value=1, max_value=40)


class AssignmentSerializer(serializers.ModelSerializer):
    subject = serializers.PrimaryKeyRelatedField(queryset=Subject.objects.all())
    teacher = serializers.PrimaryKeyRelatedField(queryset=User.objects.all())
    subject_name = serializers.CharField(source="subject.name", read_only=True)
    teacher_name = serializers.SerializerMethodField()
    class_name = serializers.CharField(source="school_class.name", read_only=True)

    class Meta:
        model = TeachingAssignment
        fields = ["id", "school_class", "class_name", "subject", "subject_name", "teacher", "teacher_name", "created_at"]
        read_only_fields = ["id", "school_class", "class_name", "subject_name", "teacher_name", "created_at"]
        validators = []

    def get_teacher_name(self, obj) -> str | None:
        return _person(obj.teacher)


class AssignmentTeacherSerializer(serializers.Serializer):
    teacher = serializers.PrimaryKeyRelatedField(queryset=User.objects.all())


class ClassPlanRowSerializer(serializers.Serializer):
    curriculum_id = serializers.IntegerField()
    subject = serializers.IntegerField()
    subject_name = serializers.CharField()
    hours_per_week = serializers.IntegerField()
    assignment_id = serializers.IntegerField(allow_null=True)
    teacher = serializers.IntegerField(allow_null=True)
    teacher_name = serializers.CharField(allow_null=True)


class ClassPlanSerializer(serializers.Serializer):
    total_hours = serializers.IntegerField()
    unassigned = serializers.IntegerField()
    items = ClassPlanRowSerializer(many=True)


class TeacherLoadSerializer(serializers.Serializer):
    teacher = serializers.IntegerField()
    teacher_name = serializers.CharField()
    classes = serializers.IntegerField()
    subjects = serializers.IntegerField()
    hours_per_week = serializers.IntegerField()
