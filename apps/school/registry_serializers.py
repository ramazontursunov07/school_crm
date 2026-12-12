from django.contrib.auth import get_user_model
from rest_framework import serializers

from apps.crm.models import LeadSource, Relation
from apps.organizations.models import Branch

from .models import (
    AcademicYear,
    Admission,
    AdmissionStatus,
    ClassEnrollment,
    EnrollmentStatus,
    Gender,
    GradeLevel,
    SchoolClass,
    SchoolStudent,
    SchoolStudentGuardian,
)

User = get_user_model()


def _strip(value):
    return value.strip()


class SchoolStudentGuardianSerializer(serializers.ModelSerializer):
    guardian = serializers.IntegerField(source="guardian_id", read_only=True)
    full_name = serializers.CharField(source="guardian.full_name", read_only=True)
    phone = serializers.CharField(source="guardian.phone", read_only=True)

    class Meta:
        model = SchoolStudentGuardian
        fields = ["guardian", "full_name", "phone", "relation", "is_primary"]
        read_only_fields = fields


class SchoolStudentSerializer(serializers.ModelSerializer):
    branch = serializers.PrimaryKeyRelatedField(queryset=Branch.objects.all(), required=False, allow_null=True)
    # Faqat yaratishda: shu zahoti sinfga joylash.
    school_class = serializers.PrimaryKeyRelatedField(queryset=SchoolClass.objects.all(), required=False, write_only=True)
    full_name = serializers.CharField(read_only=True)
    guardians = SchoolStudentGuardianSerializer(source="guardian_links", many=True, read_only=True)
    current_class = serializers.SerializerMethodField()
    joined_on = serializers.DateField(required=False)

    class Meta:
        model = SchoolStudent
        fields = [
            "id", "first_name", "last_name", "middle_name", "full_name", "birth_date", "gender", "phone",
            "address", "branch", "status", "joined_on", "note", "school_class", "guardians",
            "current_class", "created_at",
        ]
        read_only_fields = ["id", "full_name", "guardians", "current_class", "created_at"]
        extra_kwargs = {"gender": {"required": False}, "status": {"required": False}}

    def get_current_class(self, student) -> dict | None:
        for enrollment in student.enrollments.all():
            if enrollment.status == EnrollmentStatus.ACTIVE:
                school_class = enrollment.school_class
                return {"id": school_class.pk, "name": school_class.name,
                        "year": school_class.year_id}
        return None

    def validate_first_name(self, value):
        value = _strip(value)
        if not value:
            raise serializers.ValidationError("Ismni kiriting.")
        return value

    def validate_last_name(self, value):
        value = _strip(value)
        if not value:
            raise serializers.ValidationError("Familiyani kiriting.")
        return value

    def validate(self, attrs):
        if self.instance is None:
            attrs["status"] = "active"  # yaratishda holat majburan "o'qiydi"
        elif "school_class" in attrs:
            raise serializers.ValidationError({"school_class": "Sinfga joylash uchun `enroll` ishlating."})
        return attrs


class SchoolEnrollmentSerializer(serializers.ModelSerializer):
    student = serializers.IntegerField(source="student_id", read_only=True)
    school_class = serializers.IntegerField(source="school_class_id", read_only=True)
    class_name = serializers.CharField(source="school_class.name", read_only=True)
    year = serializers.IntegerField(source="year_id", read_only=True)

    class Meta:
        model = ClassEnrollment
        fields = ["id", "student", "school_class", "class_name", "year", "status",
                  "joined_on", "left_on", "left_reason"]
        read_only_fields = fields


class SchoolEnrollInputSerializer(serializers.Serializer):
    school_class = serializers.PrimaryKeyRelatedField(queryset=SchoolClass.objects.all())
    date = serializers.DateField(required=False, allow_null=True)


class GuardianInputSerializer(serializers.Serializer):
    full_name = serializers.CharField(max_length=200)
    phone = serializers.CharField(max_length=20)
    relation = serializers.ChoiceField(choices=Relation.choices, default=Relation.OTHER)
    is_primary = serializers.BooleanField(default=False)

    def validate_full_name(self, value):
        value = _strip(value)
        if len(value) < 2:
            raise serializers.ValidationError("F.I.O. ni kiriting.")
        return value


class AdmissionSerializer(serializers.ModelSerializer):
    year_name = serializers.CharField(source="year.name", read_only=True)
    level_name = serializers.CharField(source="level.name", read_only=True)
    year = serializers.PrimaryKeyRelatedField(queryset=AcademicYear.objects.all())
    level = serializers.PrimaryKeyRelatedField(queryset=GradeLevel.objects.all())
    assigned_to = serializers.PrimaryKeyRelatedField(queryset=User.objects.all(), required=False, allow_null=True)
    source = serializers.ChoiceField(choices=LeadSource.choices, default=LeadSource.OTHER)
    guardian_relation = serializers.ChoiceField(choices=Relation.choices, default=Relation.OTHER)

    class Meta:
        model = Admission
        fields = [
            "id", "year", "year_name", "level", "level_name", "first_name", "last_name", "middle_name",
            "birth_date", "gender", "guardian_name", "guardian_phone", "guardian_relation", "source", "note",
            "status", "interview_at", "decision_note", "assigned_to", "student", "application", "created_at",
        ]
        read_only_fields = ["id", "year_name", "level_name", "status", "interview_at", "decision_note", "student", "application", "created_at"]
        validators = []  # takror ariza `409 duplicate_admission` sifatida xizmatda tekshiriladi
        extra_kwargs = {"gender": {"required": False}}

    def validate(self, attrs):
        for field in ("first_name", "last_name", "guardian_name"):
            if field in attrs:
                attrs[field] = attrs[field].strip()
                if not attrs[field]:
                    raise serializers.ValidationError({field: "Bo'sh bo'lmasin."})
        return attrs


class AdmissionStatusInputSerializer(serializers.Serializer):
    status = serializers.ChoiceField(choices=AdmissionStatus.choices)
    note = serializers.CharField(max_length=500, required=False, allow_blank=True, default="")
    interview_at = serializers.DateTimeField(required=False, allow_null=True)


class AdmissionEnrollSerializer(serializers.Serializer):
    school_class = serializers.PrimaryKeyRelatedField(queryset=SchoolClass.objects.all())
    joined_on = serializers.DateField(required=False, allow_null=True)


class ApplicationAdmissionSerializer(serializers.Serializer):
    """Marketplace arizasidan qabul arizasi: ariza faqat ota-ona ismi, telefoni va xabarni beradi."""

    year = serializers.PrimaryKeyRelatedField(queryset=AcademicYear.objects.all())
    level = serializers.PrimaryKeyRelatedField(queryset=GradeLevel.objects.all())
    first_name = serializers.CharField(max_length=100)
    last_name = serializers.CharField(max_length=100)
    middle_name = serializers.CharField(max_length=100, required=False, allow_blank=True)
    birth_date = serializers.DateField()
    gender = serializers.ChoiceField(choices=Gender.choices, required=False)
    guardian_name = serializers.CharField(max_length=200, required=False, allow_blank=True)
    guardian_relation = serializers.ChoiceField(choices=Relation.choices, default=Relation.OTHER)
