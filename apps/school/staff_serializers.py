from rest_framework import serializers

from .models import EmploymentType, StaffProfile


class SalaryBriefSerializer(serializers.Serializer):
    kind = serializers.CharField()
    amount = serializers.DecimalField(max_digits=14, decimal_places=2)
    percent = serializers.DecimalField(max_digits=5, decimal_places=2)
    effective_from = serializers.DateField()


class StaffRowSerializer(serializers.Serializer):
    user = serializers.IntegerField()
    name = serializers.CharField()
    email = serializers.CharField(allow_null=True)
    phone = serializers.CharField(allow_blank=True)
    role = serializers.CharField()
    role_label = serializers.CharField()
    is_active = serializers.BooleanField()
    branch = serializers.IntegerField(allow_null=True)
    branch_name = serializers.CharField(allow_null=True)
    position = serializers.CharField(allow_blank=True)
    employment_type = serializers.ChoiceField(choices=EmploymentType.choices)
    hired_on = serializers.DateField(allow_null=True)
    qualification = serializers.CharField(allow_blank=True)
    classes = serializers.IntegerField()
    subjects = serializers.IntegerField()
    hours_per_week = serializers.IntegerField()
    homeroom_classes = serializers.ListField(child=serializers.CharField())
    # Faqat ish haqini ko'rish huquqi borlarga (egasi, direktor, hisobchi)
    salary = SalaryBriefSerializer(required=False, allow_null=True)

    def to_representation(self, instance):
        data = super().to_representation(instance)
        if "salary" not in instance:  # DRF yo'q kalitni null qilib qo'yadi; huquqsiz rolga kalit umuman chiqmasin
            data.pop("salary", None)
        return data


class StaffDetailSerializer(StaffRowSerializer):
    note = serializers.CharField(allow_blank=True)
    updated_at = serializers.DateTimeField(allow_null=True)


class StaffProfileUpdateSerializer(serializers.ModelSerializer):
    class Meta:
        model = StaffProfile
        fields = ["position", "employment_type", "hired_on", "qualification", "note"]
        extra_kwargs = {f: {"required": False} for f in fields}

    def validate_hired_on(self, value):
        from django.utils import timezone

        if value and value > timezone.localdate():
            raise serializers.ValidationError("Qabul sanasi kelajakda bo'lmaydi.")
        return value


class DependencyAssignmentSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    class_name = serializers.CharField()
    subject_name = serializers.CharField()
    hours_per_week = serializers.IntegerField()


class StaffDependenciesSerializer(serializers.Serializer):
    year = serializers.IntegerField(allow_null=True)
    year_name = serializers.CharField(allow_null=True)
    assignments = DependencyAssignmentSerializer(many=True)
    homeroom_classes = serializers.ListField(child=serializers.CharField())
    timetable_entries = serializers.IntegerField()
    upcoming_lessons = serializers.IntegerField()
    clear = serializers.BooleanField()
    