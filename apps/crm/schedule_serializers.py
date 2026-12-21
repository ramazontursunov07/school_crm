from rest_framework import serializers

from apps.organizations.models import Branch

from .models import (
    AttendanceStatus,
    Lesson,
    Room,
    ScheduleSlot,
)


class RoomSerializer(serializers.ModelSerializer):
    branch = serializers.PrimaryKeyRelatedField(queryset=Branch.objects.all(), required=False, allow_null=True)

    class Meta:
        model = Room
        fields = ["id", "name", "branch", "capacity", "is_active", "created_at"]
        read_only_fields = ["id", "created_at"]
        extra_kwargs = {"capacity": {"min_value": 1}}

    def validate_name(self, value):
        value = value.strip()
        if not value:
            raise serializers.ValidationError("Nomni kiriting.")
        return value


class SlotSerializer(serializers.ModelSerializer):
    room = serializers.PrimaryKeyRelatedField(queryset=Room.objects.all(), required=False, allow_null=True)
    weekday_display = serializers.CharField(source="get_weekday_display", read_only=True)

    class Meta:
        model = ScheduleSlot
        fields = ["id", "group", "weekday", "weekday_display", "start_time", "end_time", "room",
                  "is_active", "created_at"]
        read_only_fields = ["id", "group", "created_at"]


class GenerateSerializer(serializers.Serializer):
    # `from` Python'da zahiradagi so'z, shuning uchun `date_from`/`date_to`.
    date_from = serializers.DateField(source="from", required=True)
    date_to = serializers.DateField(source="to", required=True)


class LessonSerializer(serializers.ModelSerializer):
    room = serializers.PrimaryKeyRelatedField(queryset=Room.objects.all(), required=False, allow_null=True)
    group_name = serializers.CharField(source="group.name", read_only=True)
    room_name = serializers.SerializerMethodField()
    teacher = serializers.IntegerField(source="group.teacher_id", read_only=True)

    class Meta:
        model = Lesson
        fields = ["id", "group", "group_name", "teacher", "slot", "date", "start_time", "end_time",
                  "room", "room_name", "status", "topic", "cancel_reason", "created_at"]
        read_only_fields = ["id", "group", "group_name", "teacher", "slot", "status",
                            "cancel_reason", "created_at"]

    def get_room_name(self, lesson) -> str | None:
        return lesson.room.name if lesson.room_id else None


class LessonCreateSerializer(LessonSerializer):
    group = serializers.IntegerField(write_only=True)

    class Meta(LessonSerializer.Meta):
        read_only_fields = [f for f in LessonSerializer.Meta.read_only_fields if f != "group"]


class CancelSerializer(serializers.Serializer):
    reason = serializers.CharField(max_length=300, required=False, allow_blank=True, default="")


class AttendanceRecordSerializer(serializers.Serializer):
    student = serializers.IntegerField()
    status = serializers.ChoiceField(choices=AttendanceStatus.choices)
    note = serializers.CharField(max_length=300, required=False, allow_blank=True, default="")


class AttendanceInputSerializer(serializers.Serializer):
    records = AttendanceRecordSerializer(many=True, allow_empty=False, max_length=500)


class RosterItemSerializer(serializers.Serializer):
    student = serializers.IntegerField()
    name = serializers.CharField()
    status = serializers.CharField(allow_null=True)
    note = serializers.CharField(allow_blank=True)


class AttendanceChangeSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    student = serializers.IntegerField(source="student_id")
    student_name = serializers.CharField(source="student.__str__")
    old_status = serializers.CharField(allow_blank=True)
    new_status = serializers.CharField()
    old_note = serializers.CharField(allow_blank=True)
    new_note = serializers.CharField(allow_blank=True)
    changed_by = serializers.IntegerField(source="changed_by_id", allow_null=True)
    changed_by_name = serializers.SerializerMethodField()
    changed_at = serializers.DateTimeField()

    def get_changed_by_name(self, obj) -> str | None:
        u = obj.changed_by
        return (u.get_full_name() or u.get_username()) if u else None


class SummarySerializer(serializers.Serializer):
    present = serializers.IntegerField()
    absent = serializers.IntegerField()
    late = serializers.IntegerField()
    excused = serializers.IntegerField()
    rate = serializers.FloatField(allow_null=True)


class StudentSummarySerializer(SummarySerializer):
    student = serializers.IntegerField()
    name = serializers.CharField()


class GroupSummaryResponseSerializer(serializers.Serializer):
    period = serializers.DictField(child=serializers.CharField())
    lessons_held = serializers.IntegerField()
    totals = SummarySerializer()
    students = StudentSummarySerializer(many=True)


class StudentSummaryResponseSerializer(serializers.Serializer):
    period = serializers.DictField(child=serializers.CharField())
    totals = SummarySerializer()
