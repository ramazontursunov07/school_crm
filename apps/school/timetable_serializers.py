from datetime import time

from rest_framework import serializers

from apps.organizations.models import Branch

from .models import BellPeriod, Classroom, Holiday, TeachingAssignment, TimetableEntry
from .timetable import WEEKDAY_NAMES


class ClassroomSerializer(serializers.ModelSerializer):
    branch = serializers.PrimaryKeyRelatedField(queryset=Branch.objects.all(), required=False, allow_null=True)

    class Meta:
        model = Classroom
        fields = ["id", "name", "kind", "branch", "capacity", "is_active", "created_at"]
        read_only_fields = ["id", "created_at"]
        extra_kwargs = {"capacity": {"min_value": 1, "max_value": 2000}}

    def validate_name(self, value):
        value = value.strip()
        if not value:
            raise serializers.ValidationError("Xona nomini kiriting.")
        return value


class BellPeriodSerializer(serializers.ModelSerializer):
    class Meta:
        model = BellPeriod
        fields = ["id", "number", "start_time", "end_time"]
        read_only_fields = ["id"]
        extra_kwargs = {"number": {"min_value": 1, "max_value": 12}}


class BellGenerateSerializer(serializers.Serializer):
    first_start = serializers.TimeField(default=time(8, 0))
    count = serializers.IntegerField(min_value=1, max_value=12, default=6)
    break_minutes = serializers.IntegerField(min_value=0, max_value=60, default=10)
    long_break_after = serializers.IntegerField(min_value=1, max_value=11, required=False, allow_null=True)
    long_break_minutes = serializers.IntegerField(min_value=0, max_value=90, required=False, allow_null=True)


class TimetableEntrySerializer(serializers.ModelSerializer):
    assignment = serializers.PrimaryKeyRelatedField(queryset=TeachingAssignment.objects.all())
    period = serializers.PrimaryKeyRelatedField(queryset=BellPeriod.objects.all())
    classroom = serializers.PrimaryKeyRelatedField(queryset=Classroom.objects.all(), required=False, allow_null=True)
    weekday = serializers.IntegerField(min_value=0, max_value=6)
    weekday_name = serializers.SerializerMethodField()
    class_name = serializers.CharField(source="school_class.name", read_only=True)
    subject = serializers.IntegerField(source="assignment.subject_id", read_only=True)
    subject_name = serializers.CharField(source="assignment.subject.name", read_only=True)
    teacher = serializers.IntegerField(source="assignment.teacher_id", read_only=True)
    teacher_name = serializers.SerializerMethodField()
    period_number = serializers.IntegerField(source="period.number", read_only=True)
    start_time = serializers.TimeField(source="period.start_time", read_only=True)
    end_time = serializers.TimeField(source="period.end_time", read_only=True)
    classroom_name = serializers.CharField(source="classroom.name", read_only=True, default=None)

    class Meta:
        model = TimetableEntry
        fields = ["id", "year", "school_class", "class_name", "assignment", "subject", "subject_name", "teacher",
                  "teacher_name", "weekday", "weekday_name", "period", "period_number", "start_time", "end_time",
                  "classroom", "classroom_name"]
        read_only_fields = ["id", "year", "school_class"]

    def get_weekday_name(self, obj) -> str:
        return WEEKDAY_NAMES[obj.weekday]

    def get_teacher_name(self, obj) -> str:
        t = obj.assignment.teacher
        return t.get_full_name().strip() or t.username


class TimetableMoveSerializer(serializers.Serializer):
    weekday = serializers.IntegerField(min_value=0, max_value=6, required=False)
    period = serializers.PrimaryKeyRelatedField(queryset=BellPeriod.objects.all(), required=False)
    classroom = serializers.PrimaryKeyRelatedField(queryset=Classroom.objects.all(), required=False, allow_null=True)


class WeekDaySerializer(serializers.Serializer):
    weekday = serializers.IntegerField()
    name = serializers.CharField()
    entries = TimetableEntrySerializer(many=True)


class WeekResponseSerializer(serializers.Serializer):
    year = serializers.IntegerField(allow_null=True)
    days = WeekDaySerializer(many=True)


class HolidaySerializer(serializers.ModelSerializer):
    class Meta:
        model = Holiday
        fields = ["id", "name", "kind", "start_date", "end_date"]
        read_only_fields = ["id"]

    def validate_name(self, value):
        value = value.strip()
        if not value:
            raise serializers.ValidationError("Nomini kiriting.")
        return value

    def validate(self, attrs):
        start, end = attrs.get("start_date"), attrs.get("end_date")
        if start and end and end < start:
            raise serializers.ValidationError({"end_date": "Tugash sanasi boshlanishdan oldin bo'lmaydi."})
        return attrs


class ScheduleDaySerializer(serializers.Serializer):
    date = serializers.DateField()
    weekday = serializers.IntegerField()
    holiday = HolidaySerializer(allow_null=True)
    off_reason = serializers.CharField(allow_null=True)
    lessons = TimetableEntrySerializer(many=True)


class CoverageSubjectSerializer(serializers.Serializer):
    assignment = serializers.IntegerField()
    subject = serializers.IntegerField()
    subject_name = serializers.CharField()
    required_hours = serializers.IntegerField()
    scheduled_hours = serializers.IntegerField()
    missing_hours = serializers.IntegerField()


class CoverageSerializer(serializers.Serializer):
    school_class = serializers.IntegerField()
    class_name = serializers.CharField()
    required_hours = serializers.IntegerField()
    scheduled_hours = serializers.IntegerField()
    missing_hours = serializers.IntegerField()
    unassigned_hours = serializers.IntegerField()
    complete = serializers.BooleanField()
    subjects = CoverageSubjectSerializer(many=True)
    