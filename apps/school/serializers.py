from decimal import Decimal

from django.contrib.auth import get_user_model
from rest_framework import serializers

from apps.organizations.models import Branch

from .models import COUNTRY_CHOICES, AcademicYear, GradeLevel, GradingScale, PeriodType, SchoolClass, SchoolSettings, Term

User = get_user_model()


class SettingsSerializer(serializers.ModelSerializer):
    # true bo'lsa, davlat andozasi qiymatlari (aniq berilmaganlari) qo'llanadi
    apply_preset = serializers.BooleanField(write_only=True, required=False, default=False)
    grading_scale_info = serializers.SerializerMethodField()

    class Meta:
        model = SchoolSettings
        fields = ["country", "grading_scale", "grading_scale_info", "pass_score", "period_type",
                  "school_week_days", "lesson_minutes", "currency", "apply_preset", "updated_at"]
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

    class Meta:
        model = SchoolClass
        fields = ["id", "name", "year", "level", "section", "branch", "homeroom_teacher",
                  "homeroom_teacher_name", "capacity", "is_active", "created_at"]
        read_only_fields = ["id", "name", "homeroom_teacher_name", "created_at"]
        extra_kwargs = {"capacity": {"min_value": 1, "max_value": 500}}

    def get_homeroom_teacher_name(self, obj) -> str | None:
        t = obj.homeroom_teacher
        return (t.get_full_name().strip() or t.username) if t else None

    def validate_section(self, value):
        value = value.strip()
        if not value:
            raise serializers.ValidationError("Sinf harfini/raqamini kiriting (masalan A).")
        return value
