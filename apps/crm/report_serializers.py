from rest_framework import serializers

MONEY = {"max_digits": 14, "decimal_places": 2}


class _Students(serializers.Serializer):
    active = serializers.IntegerField()
    paused = serializers.IntegerField()
    archived = serializers.IntegerField()
    new_in_period = serializers.IntegerField()


class _Groups(serializers.Serializer):
    active = serializers.IntegerField()
    planned = serializers.IntegerField()


class _Leads(serializers.Serializer):
    new_in_period = serializers.IntegerField()
    converted_in_period = serializers.IntegerField()
    open = serializers.IntegerField()


class _Attendance(serializers.Serializer):
    present = serializers.IntegerField()
    absent = serializers.IntegerField()
    late = serializers.IntegerField()
    excused = serializers.IntegerField()
    rate = serializers.FloatField(allow_null=True)


class _Finance(serializers.Serializer):
    income = serializers.DecimalField(**MONEY)
    refunded = serializers.DecimalField(**MONEY)
    expense = serializers.DecimalField(**MONEY)
    net = serializers.DecimalField(**MONEY)
    debt = serializers.DecimalField(**MONEY)


class OverviewSerializer(serializers.Serializer):
    period = serializers.DictField(child=serializers.CharField())
    branch = serializers.IntegerField(allow_null=True)
    students = _Students()
    groups = _Groups()
    leads = _Leads()
    attendance = _Attendance()
    finance = _Finance(allow_null=True)


class BranchRowSerializer(serializers.Serializer):
    branch = serializers.IntegerField(allow_null=True)
    name = serializers.CharField()
    active_students = serializers.IntegerField()
    active_groups = serializers.IntegerField()
    income = serializers.DecimalField(**MONEY)
    refunded = serializers.DecimalField(**MONEY)
    expense = serializers.DecimalField(**MONEY)
    net = serializers.DecimalField(**MONEY)


class BranchesReportSerializer(serializers.Serializer):
    period = serializers.DictField(child=serializers.CharField())
    branches = BranchRowSerializer(many=True)


class LeadFunnelSerializer(serializers.Serializer):
    period = serializers.DictField(child=serializers.CharField())
    total = serializers.IntegerField()
    by_status = serializers.DictField(child=serializers.IntegerField())
    by_source = serializers.DictField(child=serializers.IntegerField())
    conversion_rate = serializers.FloatField(allow_null=True)


class GroupRowSerializer(serializers.Serializer):
    group = serializers.IntegerField()
    name = serializers.CharField()
    status = serializers.CharField()
    course = serializers.CharField()
    teacher = serializers.CharField(allow_null=True)
    students = serializers.IntegerField()
    capacity = serializers.IntegerField(allow_null=True)
    fill_percent = serializers.FloatField(allow_null=True)
    attendance_rate = serializers.FloatField(allow_null=True)
    debt = serializers.DecimalField(allow_null=True, **MONEY)


class GroupsReportSerializer(serializers.Serializer):
    period = serializers.DictField(child=serializers.CharField())
    groups = GroupRowSerializer(many=True)
