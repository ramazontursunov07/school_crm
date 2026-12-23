from django.contrib.auth import get_user_model
from rest_framework import serializers

from apps.organizations.models import Branch

from . import services
from .models import Guardian, Lead, LeadStatus, Relation, Student, StudentGuardian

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


# --- Kurslar, guruhlar, qabul ---------------------------------------------------

from .models import Course, Enrollment, Group  # noqa: E402


class CourseSerializer(serializers.ModelSerializer):
    class Meta:
        model = Course
        fields = ["id", "name", "description", "price_monthly", "currency", "branch", "is_active", "created_at"]
        read_only_fields = ["id", "currency", "created_at"]
        extra_kwargs = {"branch": {"required": False, "allow_null": True}}

    def validate_name(self, value):
        value = value.strip()
        if len(value) < 2:
            raise serializers.ValidationError("Nomni kiriting.")
        return value

    def validate_price_monthly(self, value):
        if value < 0:
            raise serializers.ValidationError("Narx manfiy bo'lishi mumkin emas.")
        return value


class GroupSerializer(serializers.ModelSerializer):
    course = serializers.PrimaryKeyRelatedField(queryset=Course.objects.all())
    branch = serializers.PrimaryKeyRelatedField(queryset=Branch.objects.all(), required=False, allow_null=True)
    teacher = serializers.PrimaryKeyRelatedField(queryset=User.objects.all(), required=False, allow_null=True)
    course_name = serializers.CharField(source="course.name", read_only=True)
    teacher_name = serializers.SerializerMethodField()
    students_count = serializers.SerializerMethodField()
    free_slots = serializers.SerializerMethodField()
    effective_price = serializers.DecimalField(max_digits=14, decimal_places=2, read_only=True)

    class Meta:
        model = Group
        fields = ["id", "name", "course", "course_name", "branch", "teacher", "teacher_name",
                  "capacity", "price_monthly", "effective_price", "start_date", "end_date", "status",
                  "students_count", "free_slots", "created_at", "updated_at"]
        read_only_fields = ["id", "created_at", "updated_at"]
        extra_kwargs = {
            "capacity": {"min_value": 1},
            "price_monthly": {"min_value": 0},
        }

    def get_teacher_name(self, group) -> str | None:
        if group.teacher is None:
            return None
        return group.teacher.get_full_name().strip() or group.teacher.username

    def get_students_count(self, group) -> int:
        return getattr(group, "students_count", 0)

    def get_free_slots(self, group) -> int | None:
        if group.capacity is None:
            return None
        return max(group.capacity - getattr(group, "students_count", 0), 0)

    def validate_name(self, value):
        value = value.strip()
        if len(value) < 2:
            raise serializers.ValidationError("Nomni kiriting.")
        return value

    def validate(self, attrs):
        start = attrs.get("start_date", getattr(self.instance, "start_date", None))
        end = attrs.get("end_date", getattr(self.instance, "end_date", None))
        if start and end and end < start:
            raise serializers.ValidationError({"end_date": "Tugash sanasi boshlanishdan oldin bo'lmaydi."})
        return attrs


class EnrollmentSerializer(serializers.ModelSerializer):
    student_name = serializers.CharField(source="student.__str__", read_only=True)
    student_phone = serializers.CharField(source="student.phone", read_only=True)
    group_name = serializers.CharField(source="group.name", read_only=True)
    effective_price = serializers.DecimalField(max_digits=14, decimal_places=2, read_only=True)

    class Meta:
        model = Enrollment
        fields = ["id", "group", "group_name", "student", "student_name", "student_phone", "status",
                  "joined_at", "left_at", "left_reason", "price_monthly", "effective_price", "transferred_from"]
        read_only_fields = fields


class EnrollInputSerializer(serializers.Serializer):
    student = serializers.IntegerField()
    joined_at = serializers.DateField(required=False)
    price_monthly = serializers.DecimalField(max_digits=14, decimal_places=2, required=False,
                                             allow_null=True, min_value=0)


class TransferInputSerializer(serializers.Serializer):
    to_group = serializers.IntegerField()
    reason = serializers.CharField(max_length=300, required=False, allow_blank=True, default="")
    joined_at = serializers.DateField(required=False)
    price_monthly = serializers.DecimalField(max_digits=14, decimal_places=2, required=False,
                                             allow_null=True, min_value=0)


class LeaveInputSerializer(serializers.Serializer):
    reason = serializers.CharField(max_length=300, required=False, allow_blank=True, default="")
