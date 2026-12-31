from decimal import Decimal

from rest_framework import serializers

from .models import Assessment, Homework, HomeworkStatus, Lesson, Material


class AssessmentSerializer(serializers.ModelSerializer):
    group_name = serializers.CharField(source="group.name", read_only=True)

    class Meta:
        model = Assessment
        fields = ["id", "group", "group_name", "title", "kind", "date", "max_score", "description", "created_at"]
        read_only_fields = ["id", "group", "group_name", "created_at"]
        extra_kwargs = {"max_score": {"min_value": Decimal("0.01"), "max_value": Decimal("9999")}}

    def validate_title(self, value):
        value = value.strip()
        if not value:
            raise serializers.ValidationError("Nomni kiriting.")
        return value


class AssessmentCreateSerializer(AssessmentSerializer):
    group = serializers.IntegerField(write_only=True)

    class Meta(AssessmentSerializer.Meta):
        read_only_fields = [f for f in AssessmentSerializer.Meta.read_only_fields if f != "group"]


class GradeRecordSerializer(serializers.Serializer):
    student = serializers.IntegerField()
    score = serializers.DecimalField(max_digits=6, decimal_places=2, allow_null=True, min_value=Decimal(0))
    comment = serializers.CharField(max_length=300, required=False, allow_blank=True, default="")


class GradeChangeSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    student = serializers.IntegerField(source="student_id")
    student_name = serializers.CharField(source="student.__str__")
    old_score = serializers.DecimalField(max_digits=6, decimal_places=2, allow_null=True)
    new_score = serializers.DecimalField(max_digits=6, decimal_places=2, allow_null=True)
    old_comment = serializers.CharField(allow_blank=True)
    new_comment = serializers.CharField(allow_blank=True)
    changed_by = serializers.IntegerField(source="changed_by_id", allow_null=True)
    changed_by_name = serializers.SerializerMethodField()
    changed_at = serializers.DateTimeField()

    def get_changed_by_name(self, obj) -> str | None:
        u = obj.changed_by
        return (u.get_full_name() or u.get_username()) if u else None


class GradeInputSerializer(serializers.Serializer):
    records = GradeRecordSerializer(many=True, allow_empty=False, max_length=500)


class GradeRosterItemSerializer(serializers.Serializer):
    student = serializers.IntegerField()
    name = serializers.CharField()
    score = serializers.DecimalField(max_digits=6, decimal_places=2, allow_null=True)
    percent = serializers.FloatField(allow_null=True)
    comment = serializers.CharField(allow_blank=True)


class AssessmentStatsSerializer(serializers.Serializer):
    students = serializers.IntegerField()
    graded = serializers.IntegerField()
    average = serializers.DecimalField(max_digits=8, decimal_places=2, allow_null=True)
    average_percent = serializers.FloatField(allow_null=True)
    min = serializers.DecimalField(max_digits=6, decimal_places=2, allow_null=True)
    max = serializers.DecimalField(max_digits=6, decimal_places=2, allow_null=True)


class GradeSheetSerializer(serializers.Serializer):
    assessment = AssessmentSerializer()
    stats = AssessmentStatsSerializer()
    records = GradeRosterItemSerializer(many=True)


class GradebookRowSerializer(serializers.Serializer):
    student = serializers.IntegerField()
    name = serializers.CharField()
    graded = serializers.IntegerField()
    average_percent = serializers.FloatField()


class StudentGradeSerializer(serializers.Serializer):
    assessment = serializers.IntegerField()
    title = serializers.CharField()
    kind = serializers.CharField()
    group = serializers.IntegerField()
    group_name = serializers.CharField()
    date = serializers.DateField()
    score = serializers.DecimalField(max_digits=6, decimal_places=2)
    max_score = serializers.DecimalField(max_digits=6, decimal_places=2)
    percent = serializers.FloatField()
    comment = serializers.CharField(allow_blank=True)


class HomeworkSerializer(serializers.ModelSerializer):
    group_name = serializers.CharField(source="group.name", read_only=True)
    lesson = serializers.PrimaryKeyRelatedField(queryset=Lesson.objects.all(), required=False, allow_null=True)

    class Meta:
        model = Homework
        fields = ["id", "group", "group_name", "lesson", "title", "description", "assigned_date",
                  "due_date", "max_score", "created_at"]
        read_only_fields = ["id", "group", "group_name", "created_at"]
        extra_kwargs = {"max_score": {"min_value": Decimal("0.01"), "max_value": Decimal("9999")}}

    def validate_title(self, value):
        value = value.strip()
        if not value:
            raise serializers.ValidationError("Sarlavhani kiriting.")
        return value

    def validate(self, attrs):
        inst = self.instance
        start = attrs.get("assigned_date", inst.assigned_date if inst else None)
        end = attrs.get("due_date", inst.due_date if inst else None)
        if start and end and end < start:
            raise serializers.ValidationError({"due_date": "Muddat berilgan sanadan oldin bo'lmaydi."})
        return attrs


class HomeworkCreateSerializer(HomeworkSerializer):
    group = serializers.IntegerField(write_only=True)

    class Meta(HomeworkSerializer.Meta):
        read_only_fields = [f for f in HomeworkSerializer.Meta.read_only_fields if f != "group"]


class HomeworkRecordSerializer(serializers.Serializer):
    student = serializers.IntegerField()
    status = serializers.ChoiceField(choices=HomeworkStatus.choices)
    score = serializers.DecimalField(max_digits=6, decimal_places=2, required=False, allow_null=True,
                                     min_value=Decimal(0), default=None)
    comment = serializers.CharField(max_length=300, required=False, allow_blank=True, default="")


class HomeworkInputSerializer(serializers.Serializer):
    records = HomeworkRecordSerializer(many=True, allow_empty=False, max_length=500)


class HomeworkRosterItemSerializer(serializers.Serializer):
    student = serializers.IntegerField()
    name = serializers.CharField()
    status = serializers.CharField(allow_null=True)
    score = serializers.DecimalField(max_digits=6, decimal_places=2, allow_null=True)
    comment = serializers.CharField(allow_blank=True)


class HomeworkSheetSerializer(serializers.Serializer):
    homework = HomeworkSerializer()
    done = serializers.IntegerField()
    partial = serializers.IntegerField()
    not_done = serializers.IntegerField()
    unchecked = serializers.IntegerField()
    records = HomeworkRosterItemSerializer(many=True)


def _http_only(value):
    if not value.lower().startswith(("http://", "https://")):
        raise serializers.ValidationError("Havola http:// yoki https:// bilan boshlanishi kerak.")


class MaterialSerializer(serializers.ModelSerializer):
    group_name = serializers.CharField(source="group.name", read_only=True)
    has_file = serializers.SerializerMethodField()
    link = serializers.URLField(max_length=500, required=False, allow_blank=True, validators=[_http_only])

    class Meta:
        model = Material
        fields = ["id", "group", "group_name", "title", "description", "link", "has_file", "file_name",
                  "file_size", "created_at"]
        read_only_fields = ["id", "group", "group_name", "has_file", "file_name", "file_size", "created_at"]

    def get_has_file(self, obj) -> bool:
        return bool(obj.file_path)

    def validate_title(self, value):
        value = value.strip()
        if not value:
            raise serializers.ValidationError("Sarlavhani kiriting.")
        return value


class MaterialCreateSerializer(MaterialSerializer):
    group = serializers.IntegerField(write_only=True)
    file = serializers.FileField(write_only=True, required=False, allow_empty_file=False)

    class Meta(MaterialSerializer.Meta):
        fields = MaterialSerializer.Meta.fields + ["file"]
        read_only_fields = [f for f in MaterialSerializer.Meta.read_only_fields if f != "group"]

    def validate(self, attrs):
        if not attrs.get("link") and not attrs.get("file"):
            raise serializers.ValidationError({"link": "Havola yoki fayl yuboring."})
        return attrs
