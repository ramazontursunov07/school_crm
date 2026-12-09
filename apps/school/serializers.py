from django.contrib.auth import get_user_model
from rest_framework import serializers

from apps.organizations.models import Branch

from .models import AcademicYear, SchoolClass, Term

User = get_user_model()


class TermSerializer(serializers.ModelSerializer):
    class Meta:
        model = Term
        fields = ["id", "number", "name", "starts_on", "ends_on"]
        read_only_fields = ["id"]
        extra_kwargs = {"number": {"min_value": 1, "max_value": 6}}

    def validate_name(self, value):
        value = value.strip()
        if not value:
            raise serializers.ValidationError("Nomni kiriting.")
        return value

    def validate(self, attrs):
        if self.instance is not None and "number" in attrs and attrs["number"] != self.instance.number:
            raise serializers.ValidationError({"number": "Tartib raqamini o'zgartirib bo'lmaydi."})
        return attrs


class AcademicYearSerializer(serializers.ModelSerializer):
    terms = TermSerializer(many=True, read_only=True)
    classes_count = serializers.SerializerMethodField()

    class Meta:
        model = AcademicYear
        fields = ["id", "name", "starts_on", "ends_on", "is_current", "terms", "classes_count", "created_at"]
        read_only_fields = ["id", "is_current", "terms", "classes_count", "created_at"]

    def get_classes_count(self, year) -> int:
        return year.classes.count()

    def validate_name(self, value):
        value = value.strip()
        if len(value) < 2:
            raise serializers.ValidationError("Nomni kiriting (masalan, 2026-2027).")
        return value


class SchoolClassSerializer(serializers.ModelSerializer):
    academic_year = serializers.PrimaryKeyRelatedField(queryset=AcademicYear.objects.all())
    branch = serializers.PrimaryKeyRelatedField(queryset=Branch.objects.all(), required=False, allow_null=True)
    homeroom_teacher = serializers.PrimaryKeyRelatedField(
        queryset=User.objects.all(), required=False, allow_null=True
    )
    title = serializers.CharField(read_only=True)
    academic_year_name = serializers.CharField(source="academic_year.name", read_only=True)
    homeroom_teacher_name = serializers.SerializerMethodField()

    class Meta:
        model = SchoolClass
        fields = [
            "id", "title", "academic_year", "academic_year_name", "grade", "section", "branch",
            "homeroom_teacher", "homeroom_teacher_name", "capacity", "is_active", "created_at",
        ]
        read_only_fields = ["id", "title", "academic_year_name", "homeroom_teacher_name", "created_at"]
        # DRF cheklovlardan avtomatik validatorlar qo'shib, sinf rahbarini majburiy qilib qo'yadi.
        # Takrorlanishni xizmat qatlami o'zi tekshiradi (`409 class_exists` / `homeroom_busy`).
        validators = []
        extra_kwargs = {
            "grade": {"min_value": 0, "max_value": 12},
            "capacity": {"min_value": 1, "max_value": 100},
        }

    def get_homeroom_teacher_name(self, school_class) -> str:
        teacher = school_class.homeroom_teacher
        return (teacher.get_full_name() or teacher.get_username()) if teacher else ""

    def validate_section(self, value):
        value = value.strip()
        if not value:
            raise serializers.ValidationError("Harfni kiriting (masalan, A).")
        return value

    def validate(self, attrs):
        if self.instance is not None:
            if "academic_year" in attrs and attrs["academic_year"].pk != self.instance.academic_year_id:
                raise serializers.ValidationError({"academic_year": "O'quv yilini o'zgartirib bo'lmaydi."})
            attrs.pop("academic_year", None)
        return attrs
