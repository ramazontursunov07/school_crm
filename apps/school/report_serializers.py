from rest_framework import serializers

MONEY = {"max_digits": 16, "decimal_places": 2}


class PeriodSerializer(serializers.Serializer):
    # `from` Python kalit so'zi: javobda ham `from`, ham `to` bor
    to = serializers.DateField()

    def to_representation(self, instance):
        return {"from": str(instance["from"]), "to": str(instance["to"])}


class YearBriefSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    name = serializers.CharField()


class AttendanceTotalsSerializer(serializers.Serializer):
    present = serializers.IntegerField()
    absent = serializers.IntegerField()
    late = serializers.IntegerField()
    excused = serializers.IntegerField()
    total = serializers.IntegerField()
    rate = serializers.FloatField(allow_null=True)


class OverviewStudentsSerializer(serializers.Serializer):
    total = serializers.IntegerField()
    by_status = serializers.DictField(child=serializers.IntegerField())
    new_in_period = serializers.IntegerField()


class OverviewClassesSerializer(serializers.Serializer):
    count = serializers.IntegerField()
    enrolled = serializers.IntegerField()
    capacity = serializers.IntegerField()
    fill_percent = serializers.FloatField(allow_null=True)
    without_students = serializers.IntegerField()


class OverviewLessonsSerializer(serializers.Serializer):
    held = serializers.IntegerField()
    cancelled = serializers.IntegerField()
    scheduled = serializers.IntegerField()
    unclosed_past = serializers.IntegerField()


class OverviewFinanceSerializer(serializers.Serializer):
    income = serializers.DecimalField(**MONEY)
    expenses = serializers.DecimalField(**MONEY)
    salaries = serializers.DecimalField(**MONEY)
    net = serializers.DecimalField(**MONEY)
    receivable = serializers.DecimalField(**MONEY)
    debtors = serializers.IntegerField()


class SchoolOverviewSerializer(serializers.Serializer):
    period = PeriodSerializer()
    branch = serializers.IntegerField(allow_null=True)
    year = YearBriefSerializer(allow_null=True)
    students = OverviewStudentsSerializer()
    classes = OverviewClassesSerializer()
    lessons = OverviewLessonsSerializer()
    attendance = AttendanceTotalsSerializer()
    staff = serializers.DictField(child=serializers.IntegerField())
    finance = OverviewFinanceSerializer(required=False)  # faqat `finance.report` huquqi borlarga


class ClassReportRowSerializer(serializers.Serializer):
    school_class = serializers.IntegerField()
    name = serializers.CharField()
    branch = serializers.IntegerField(allow_null=True)
    homeroom_teacher = serializers.CharField(allow_null=True)
    students = serializers.IntegerField()
    capacity = serializers.IntegerField(allow_null=True)
    fill_percent = serializers.FloatField(allow_null=True)
    lessons_held = serializers.IntegerField()
    lessons_cancelled = serializers.IntegerField()
    attendance_rate = serializers.FloatField(allow_null=True)
    grades_count = serializers.IntegerField()
    average_grade = serializers.DecimalField(max_digits=8, decimal_places=2, allow_null=True)


class ClassesReportSerializer(serializers.Serializer):
    period = PeriodSerializer()
    classes = ClassReportRowSerializer(many=True)


class TeacherReportRowSerializer(serializers.Serializer):
    teacher = serializers.IntegerField()
    teacher_name = serializers.CharField()
    held = serializers.IntegerField()
    cancelled = serializers.IntegerField()
    unclosed_past = serializers.IntegerField()
    substituted_for_others = serializers.IntegerField()
    replaced_by_others = serializers.IntegerField()
    held_without_attendance = serializers.IntegerField()


class TeachersReportSerializer(serializers.Serializer):
    period = PeriodSerializer()
    teachers = TeacherReportRowSerializer(many=True)


class FinIncomeSerializer(serializers.Serializer):
    total = serializers.DecimalField(**MONEY)
    count = serializers.IntegerField()
    by_method = serializers.DictField(child=serializers.DecimalField(**MONEY))
    voided_total = serializers.DecimalField(**MONEY)


class FinExpensesSerializer(serializers.Serializer):
    total = serializers.DecimalField(**MONEY)
    by_category = serializers.DictField(child=serializers.DecimalField(**MONEY))


class FinMonthSerializer(serializers.Serializer):
    month = serializers.CharField()
    income = serializers.DecimalField(**MONEY)
    expenses = serializers.DecimalField(**MONEY)
    net = serializers.DecimalField(**MONEY)


class FinReceivableSerializer(serializers.Serializer):
    total = serializers.DecimalField(**MONEY)
    debtors = serializers.IntegerField()


class FinanceReportSerializer(serializers.Serializer):
    period = PeriodSerializer()
    branch = serializers.IntegerField(allow_null=True)
    income = FinIncomeSerializer()
    expenses = FinExpensesSerializer()
    salaries_paid = serializers.DecimalField(**MONEY)
    net = serializers.DecimalField(**MONEY)
    months = FinMonthSerializer(many=True)
    receivable = FinReceivableSerializer()
    