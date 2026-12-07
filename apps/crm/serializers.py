from django.contrib.auth import get_user_model
from rest_framework import serializers

from apps.organizations.models import Branch

from . import services
from .models import Guardian, Lead, LeadStatus, Relation, Student, StudentGuardian, StudentStatus

User = get_user_model()


class StudentGuardianSerializer(serializers.ModelSerializer):
    id = serializers.IntegerField(source="guardian_id", read_only=True)
    full_name = serializers.CharField(source="guardian.full_name", read_only=True)
    phone = serializers.CharField(source="guardian.phone", read_only=True)

    class Meta:
        model = StudentGuardian
        fields = ["id", "full_name", "phone", "relation", "is_primary"]
        read_only_fields = fields


class StudentSerializer(serializers.ModelSerializer):
    branch = serializers.PrimaryKeyRelatedField(
        queryset=Branch.objects.all(), required=False, allow_null=True
    )
    guardians = StudentGuardianSerializer(source="guardian_links", many=True, read_only=True)

    class Meta:
        model = Student
        fields = ["id", "first_name", "last_name", "birth_date", "phone", "branch", "status",
                  "note", "guardians", "created_at", "updated_at"]
        read_only_fields = ["id", "guardians", "created_at", "updated_at"]

    def validate_first_name(self, value):
        value = value.strip()
        if not value:
            raise serializers.ValidationError("Ismni kiriting.")
        return value

    def validate_phone(self, value):
        return services.normalize_phone(value) if value else ""

    def validate_birth_date(self, value):
        from django.utils import timezone

        if value and value > timezone.localdate():
            raise serializers.ValidationError("Tug'ilgan sana kelajakda bo'lishi mumkin emas.")
        return value


class GuardianSerializer(serializers.ModelSerializer):
    students = serializers.SerializerMethodField()

    class Meta:
        model = Guardian
        fields = ["id", "full_name", "phone", "note", "students", "created_at"]
        read_only_fields = ["id", "students", "created_at"]

    def get_students(self, guardian) -> list[int]:
        return [link.student_id for link in guardian.student_links.all()]


class LinkGuardianSerializer(serializers.Serializer):
    guardian = serializers.IntegerField()
    relation = serializers.ChoiceField(choices=Relation.choices, default=Relation.OTHER)
    is_primary = serializers.BooleanField(default=False)


class LeadSerializer(serializers.ModelSerializer):
    branch = serializers.PrimaryKeyRelatedField(
        queryset=Branch.objects.all(), required=False, allow_null=True
    )
    assigned_to = serializers.PrimaryKeyRelatedField(
        queryset=User.objects.all(), required=False, allow_null=True
    )

    class Meta:
        model = Lead
        fields = ["id", "name", "phone", "source", "interest", "note", "status", "lost_reason",
                  "branch", "assigned_to", "application", "student", "created_at", "updated_at"]
        read_only_fields = ["id", "application", "student", "created_at", "updated_at"]
        extra_kwargs = {"status": {"required": False}}

    def validate_status(self, value):
        if value == LeadStatus.CONVERTED:
            raise serializers.ValidationError("Mijozni aylantirish uchun 'convert' amalidan foydalaning.")
        return value

    def validate_name(self, value):
        value = value.strip()
        if len(value) < 2:
            raise serializers.ValidationError("Ismni kiriting.")
        return value


class ConvertLeadSerializer(serializers.Serializer):
    first_name = serializers.CharField(max_length=100, required=False)
    last_name = serializers.CharField(max_length=100, required=False, allow_blank=True)
    branch = serializers.PrimaryKeyRelatedField(
        queryset=Branch.objects.all(), required=False, allow_null=True
    )
    