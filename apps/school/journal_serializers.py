from django.contrib.auth import get_user_model
from rest_framework import serializers

from .models import (
    BellPeriod,
    Classroom,
    SchoolAttendanceStatus,
    SchoolGrade,
    SchoolGradeKind,
    SchoolLesson,
    SchoolStudent,
    Term,
    TeachingAssignment,
)

User = get_user_model()


def _uname(u):
    return (u.get_full_name().strip() or u.username) if u else None


class SchoolLessonSerializer(serializers.ModelSerializer):
    class_name = serializers.CharField(source="school_class.name", read_only=True)
    subject = serializers.IntegerField(source="assignment.subject_id", read_only=True)
    subject_name = serializers.CharField(source="assignment.subject.name", read_only=True)
    teacher_name = serializers.SerializerMethodField()
    is_substitute = serializers.SerializerMethodField()
    period_number = serializers.IntegerField(source="period.number", read_only=True)
    start_time = serializers.TimeField(source="period.start_time", read_only=True)
    end_time = serializers.TimeField(source="period.end_time", read_only=True)
    classroom_name = serializers.CharField(source="classroom.name", read_only=True, default=None)
    attendance_marked = serializers.IntegerField(read_only=True, default=None)

    class Meta:
        model = SchoolLesson
        fields = ["id", "school_class", "class_name", "assignment", "subject", "subject_name", "date", "period",
                  "period_number", "start_time", "end_time", "classroom", "classroom_name", "teacher",
                  "teacher_name", "is_substitute", "status", "topic", "cancel_reason", "attendance_marked"]
        read_only_fields = fields

    def get_teacher_name(self, obj) -> str | None:
        return _uname(obj.teacher)

    def get_is_substitute(self, obj) -> bool:
        return obj.teacher_id != obj.assignment.teacher_id


class SchoolLessonCreateSerializer(serializers.Serializer):
    assignment = serializers.PrimaryKeyRelatedField(queryset=TeachingAssignment.objects.all())
    date = serializers.DateField()
    period = serializers.PrimaryKeyRelatedField(queryset=BellPeriod.objects.all())
    classroom = serializers.PrimaryKeyRelatedField(queryset=Classroom.objects.all(), required=False, allow_null=True)
    topic = serializers.CharField(max_length=300, required=False, allow_blank=True, default="")


class SchoolLessonUpdateSerializer(serializers.Serializer):
    topic = serializers.CharField(max_length=300, required=False, allow_blank=True)
    status = serializers.ChoiceField(choices=[("scheduled", "scheduled"), ("held", "held"),
                                              ("cancelled", "cancelled")], required=False)
    cancel_reason = serializers.CharField(max_length=300, required=False, allow_blank=True)
    classroom = serializers.PrimaryKeyRelatedField(queryset=Classroom.objects.all(), required=False, allow_null=True)
    teacher = serializers.PrimaryKeyRelatedField(queryset=User.objects.all(), required=False, allow_null=True)


class SchoolLessonGenerateSerializer(serializers.Serializer):
    from_date = serializers.DateField()
    to_date = serializers.DateField()
    school_class = serializers.IntegerField(required=False, allow_null=True)


class CreatedCountSerializer(serializers.Serializer):
    created = serializers.IntegerField()


class SchoolAttendanceRecordSerializer(serializers.Serializer):
    student = serializers.PrimaryKeyRelatedField(queryset=SchoolStudent.objects.all())
    status = serializers.ChoiceField(choices=SchoolAttendanceStatus.choices)
    note = serializers.CharField(max_length=200, required=False, allow_blank=True, default="")


class SchoolAttendanceMarkSerializer(serializers.Serializer):
    records = SchoolAttendanceRecordSerializer(many=True, required=False)
    default_status = serializers.ChoiceField(choices=SchoolAttendanceStatus.choices, required=False)

    def validate(self, attrs):
        if not attrs.get("records") and not attrs.get("default_status"):
            raise serializers.ValidationError("records yoki default_status ni bering.")
        return attrs


class SchoolGradeChangeSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    grade = serializers.IntegerField(source="grade_id", allow_null=True)
    student = serializers.IntegerField(source="student_id")
    student_name = serializers.CharField(source="student.full_name")
    assignment = serializers.IntegerField(source="assignment_id")
    subject_name = serializers.CharField(source="assignment.subject.name")
    action = serializers.CharField()
    old_value = serializers.DecimalField(max_digits=6, decimal_places=2, allow_null=True)
    new_value = serializers.DecimalField(max_digits=6, decimal_places=2, allow_null=True)
    old_label = serializers.CharField(allow_blank=True)
    new_label = serializers.CharField(allow_blank=True)
    old_comment = serializers.CharField(allow_blank=True)
    new_comment = serializers.CharField(allow_blank=True)
    changed_by = serializers.IntegerField(source="changed_by_id", allow_null=True)
    changed_by_name = serializers.SerializerMethodField()
    changed_at = serializers.DateTimeField()

    def get_changed_by_name(self, obj) -> str | None:
        u = obj.changed_by
        return (u.get_full_name() or u.get_username()) if u else None


class SchoolAttendanceChangeSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    student = serializers.IntegerField(source="student_id")
    student_name = serializers.CharField(source="student.full_name")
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


class SchoolRosterItemSerializer(serializers.Serializer):
    student = serializers.IntegerField()
    student_name = serializers.CharField()
    status = serializers.CharField(allow_null=True)
    note = serializers.CharField()


class AttendanceSummarySerializer(serializers.Serializer):
    student = serializers.IntegerField()
    student_name = serializers.CharField()
    present = serializers.IntegerField()
    absent = serializers.IntegerField()
    late = serializers.IntegerField()
    excused = serializers.IntegerField()
    total = serializers.IntegerField()
    attendance_rate = serializers.FloatField(allow_null=True)


class GradeSerializer(serializers.ModelSerializer):
    student_name = serializers.CharField(source="student.full_name", read_only=True)
    subject_name = serializers.CharField(source="assignment.subject.name", read_only=True)
    graded_by_name = serializers.SerializerMethodField()

    class Meta:
        model = SchoolGrade
        fields = ["id", "student", "student_name", "assignment", "subject_name", "school_class_id", "lesson", "term",
                  "kind", "date", "value", "label", "comment", "graded_by_name", "created_at"]
        read_only_fields = fields

    school_class_id = serializers.IntegerField(source="assignment.school_class_id", read_only=True)

    def get_graded_by_name(self, obj) -> str | None:
        return _uname(obj.graded_by)


class GradeCreateSerializer(serializers.Serializer):
    student = serializers.PrimaryKeyRelatedField(queryset=SchoolStudent.objects.all())
    assignment = serializers.PrimaryKeyRelatedField(queryset=TeachingAssignment.objects.all())
    kind = serializers.ChoiceField(choices=SchoolGradeKind.choices, default=SchoolGradeKind.LESSON)
    date = serializers.DateField()
    value = serializers.DecimalField(max_digits=6, decimal_places=2, required=False, min_value=0)
    letter = serializers.CharField(max_length=2, required=False)
    term = serializers.PrimaryKeyRelatedField(queryset=Term.objects.all(), required=False, allow_null=True)
    lesson = serializers.PrimaryKeyRelatedField(queryset=SchoolLesson.objects.all(), required=False, allow_null=True)
    comment = serializers.CharField(max_length=300, required=False, allow_blank=True, default="")


class GradeUpdateSerializer(serializers.Serializer):
    value = serializers.DecimalField(max_digits=6, decimal_places=2, required=False, min_value=0)
    letter = serializers.CharField(max_length=2, required=False)
    comment = serializers.CharField(max_length=300, required=False, allow_blank=True)


class JournalGradeSerializer(serializers.ModelSerializer):
    class Meta:
        model = SchoolGrade
        fields = ["id", "kind", "date", "value", "label", "comment", "lesson", "term"]
        read_only_fields = fields


class JournalLessonSerializer(serializers.ModelSerializer):
    period_number = serializers.IntegerField(source="period.number", read_only=True)

    class Meta:
        model = SchoolLesson
        fields = ["id", "date", "period_number", "status", "topic", "teacher"]
        read_only_fields = fields


class JournalRowSerializer(serializers.Serializer):
    student = serializers.IntegerField()
    student_name = serializers.CharField()
    attendance = serializers.DictField(child=serializers.CharField(), help_text="dars id -> holat")
    grades = JournalGradeSerializer(many=True)
    average = serializers.DecimalField(max_digits=6, decimal_places=2, allow_null=True)


class JournalSerializer(serializers.Serializer):
    lessons = JournalLessonSerializer(many=True)
    students = JournalRowSerializer(many=True)


class ReportSubjectSerializer(serializers.Serializer):
    assignment = serializers.IntegerField()
    subject = serializers.IntegerField()
    subject_name = serializers.CharField()
    grades = JournalGradeSerializer(many=True)
    average = serializers.DecimalField(max_digits=6, decimal_places=2, allow_null=True)
    term_finals = JournalGradeSerializer(many=True)
    year_final = JournalGradeSerializer(allow_null=True)


class ReportAttendanceSerializer(serializers.Serializer):
    present = serializers.IntegerField()
    absent = serializers.IntegerField()
    late = serializers.IntegerField()
    excused = serializers.IntegerField()


class StudentReportSerializer(serializers.Serializer):
    school_class = serializers.IntegerField(allow_null=True)
    class_name = serializers.CharField(allow_null=True)
    subjects = ReportSubjectSerializer(many=True)
    attendance = ReportAttendanceSerializer()
