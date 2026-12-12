from rest_framework import serializers

from .models import SchoolAccessKind


class SchoolAccessCodeCreateSerializer(serializers.Serializer):
    kind = serializers.ChoiceField(choices=SchoolAccessKind.choices)


class SchoolAccessCodeSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    kind = serializers.CharField()
    expires_at = serializers.DateTimeField()
    created_at = serializers.DateTimeField()
    code = serializers.CharField(required=False, help_text="Faqat yaratilgan javobda ko'rinadi.")


class SchoolAccessLinkSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    kind = serializers.CharField()
    user = serializers.IntegerField(source="user_id")
    user_name = serializers.SerializerMethodField()
    created_at = serializers.DateTimeField()

    def get_user_name(self, obj) -> str:
        return obj.user.get_full_name().strip() or obj.user.username


class SchoolAccessOverviewSerializer(serializers.Serializer):
    links = SchoolAccessLinkSerializer(many=True)
    codes = SchoolAccessCodeSerializer(many=True)


class SchoolClaimSerializer(serializers.Serializer):
    code = serializers.CharField(max_length=32)


class SchoolMyStudentSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    name = serializers.CharField()
    organization = serializers.IntegerField()
    organization_name = serializers.CharField()
    status = serializers.CharField()
    school_class = serializers.IntegerField(allow_null=True)
    class_name = serializers.CharField(allow_null=True)
    access = serializers.CharField(help_text="student | guardian | family")
    can_see_tuition = serializers.BooleanField()


class SchoolMyAttendanceSerializer(serializers.Serializer):
    date = serializers.DateField()
    subject_name = serializers.CharField()
    period_number = serializers.IntegerField()
    status = serializers.CharField()
    note = serializers.CharField()
    