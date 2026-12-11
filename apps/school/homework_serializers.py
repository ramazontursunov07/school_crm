from rest_framework import serializers

from .models import (
    BellPeriod,
    Classroom,
    SchoolExam,
    SchoolExamKind,
    SchoolExamResultStatus,
    SchoolHomework,
    SchoolHomeworkStatus,
    SchoolLesson,
    SchoolStudent,
    TeachingAssignment,
)


class SchoolHomeworkSerializer(serializers.ModelSerializer):
    class_name = serializers.CharField(source="school_class.name", read_only=True)
    subject = serializers.IntegerField(source="assignment.subject_id", read_only=True)
    subject_name = serializers.CharField(source="assignment.subject.name", read_only=True)
    checked = serializers.IntegerField(read_only=True, default=None)

    class Meta:
        model = SchoolHomework
        fields = ["id", "school_class", "class_name", "assignment", "subject", "subject_name", "lesson", "title",
                  "description", "assigned_date", "due_date", "checked", "created_at"]
        read_only_fields = fields


class SchoolHomeworkCreateSerializer(serializers.Serializer):
    assignment = serializers.PrimaryKeyRelatedField(queryset=TeachingAssignment.objects.all())
    lesson = serializers.PrimaryKeyRelatedField(queryset=SchoolLesson.objects.all(), required=False, allow_null=True)
    title = serializers.CharField(max_length=200)
    description = serializers.CharField(max_length=4000, required=False, allow_blank=True, default="")
    assigned_date = serializers.DateField(required=False)
    due_date = serializers.DateField()

    def validate_title(self, v):
        v = v.strip()
        if not v:
            raise serializers.ValidationError("Sarlavhani kiriting.")
        return v


class SchoolHomeworkUpdateSerializer(serializers.Serializer):
    title = serializers.CharField(max_length=200, required=False)
    description = serializers.CharField(max_length=4000, required=False, allow_blank=True)
    due_date = serializers.DateField(required=False)


class SchoolHomeworkRecordSerializer(serializers.Serializer):
    student = serializers.PrimaryKeyRelatedField(queryset=SchoolStudent.objects.all())
    status = serializers.ChoiceField(choices=SchoolHomeworkStatus.choices)
    note = serializers.CharField(max_length=200, required=False, allow_blank=True, default="")
    value = serializers.DecimalField(max_digits=6, decimal_places=2, required=False, min_value=0)
    letter = serializers.CharField(max_length=2, required=False)


class SchoolHomeworkMarkSerializer(serializers.Serializer):
    records = SchoolHomeworkRecordSerializer(many=True, required=False)
    default_status = serializers.ChoiceField(choices=SchoolHomeworkStatus.choices, required=False)

    def validate(self, attrs):
        if not attrs.get("records") and not attrs.get("default_status"):
            raise serializers.ValidationError("records yoki default_status ni bering.")
        return attrs


class SchoolHomeworkResultItemSerializer(serializers.Serializer):
    student = serializers.IntegerField()
    student_name = serializers.CharField()
    status = serializers.CharField()
    note = serializers.CharField()
    grade = serializers.DecimalField(max_digits=6, decimal_places=2, allow_null=True)


class SchoolStudentHomeworkItemSerializer(serializers.Serializer):
    homework = SchoolHomeworkSerializer()
    status = serializers.CharField()
    note = serializers.CharField()
    grade = serializers.DecimalField(max_digits=6, decimal_places=2, allow_null=True)


class ExamSerializer(serializers.ModelSerializer):
    class_name = serializers.CharField(source="school_class.name", read_only=True)
    subject = serializers.IntegerField(source="assignment.subject_id", read_only=True)
    subject_name = serializers.CharField(source="assignment.subject.name", read_only=True)
    period_number = serializers.IntegerField(source="period.number", read_only=True, default=None)
    classroom_name = serializers.CharField(source="classroom.name", read_only=True, default=None)
    results_count = serializers.IntegerField(read_only=True, default=None)

    class Meta:
        model = SchoolExam
        fields = ["id", "school_class", "class_name", "assignment", "subject", "subject_name", "kind", "title", "date",
                  "period", "period_number", "classroom", "classroom_name", "duration_minutes", "results_count"]
        read_only_fields = fields


class ExamCreateSerializer(serializers.Serializer):
    assignment = serializers.PrimaryKeyRelatedField(queryset=TeachingAssignment.objects.all())
    kind = serializers.ChoiceField(choices=SchoolExamKind.choices, default=SchoolExamKind.TEST)
    title = serializers.CharField(max_length=200)
    date = serializers.DateField()
    period = serializers.PrimaryKeyRelatedField(queryset=BellPeriod.objects.all(), required=False, allow_null=True)
    classroom = serializers.PrimaryKeyRelatedField(queryset=Classroom.objects.all(), required=False, allow_null=True)
    duration_minutes = serializers.IntegerField(min_value=1, max_value=600, required=False, allow_null=True)

    def validate_title(self, v):
        v = v.strip()
        if not v:
            raise serializers.ValidationError("Sarlavhani kiriting.")
        return v


class ExamUpdateSerializer(serializers.Serializer):
    kind = serializers.ChoiceField(choices=SchoolExamKind.choices, required=False)
    title = serializers.CharField(max_length=200, required=False)
    date = serializers.DateField(required=False)
    period = serializers.PrimaryKeyRelatedField(queryset=BellPeriod.objects.all(), required=False, allow_null=True)
    classroom = serializers.PrimaryKeyRelatedField(queryset=Classroom.objects.all(), required=False, allow_null=True)
    duration_minutes = serializers.IntegerField(min_value=1, max_value=600, required=False, allow_null=True)


class ExamRecordSerializer(serializers.Serializer):
    student = serializers.PrimaryKeyRelatedField(queryset=SchoolStudent.objects.all())
    status = serializers.ChoiceField(choices=SchoolExamResultStatus.choices)
    value = serializers.DecimalField(max_digits=6, decimal_places=2, required=False, min_value=0)
    letter = serializers.CharField(max_length=2, required=False)
    comment = serializers.CharField(max_length=300, required=False, allow_blank=True, default="")


class ExamResultsSerializer(serializers.Serializer):
    records = ExamRecordSerializer(many=True, allow_empty=False)


class ExamResultItemSerializer(serializers.Serializer):
    student = serializers.IntegerField()
    student_name = serializers.CharField()
    status = serializers.CharField(allow_null=True)
    grade = serializers.DecimalField(max_digits=6, decimal_places=2, allow_null=True)
    label = serializers.CharField()
    comment = serializers.CharField()
    