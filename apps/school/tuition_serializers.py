from rest_framework import serializers

from .models import (
    AcademicYear,
    GradeLevel,
    SchoolContract,
    SchoolPayment,
    SchoolPaymentMethod,
    SchoolStudent,
    TuitionFee,
)


class SchoolFeeSerializer(serializers.ModelSerializer):
    level_name = serializers.CharField(source="level.name", read_only=True)

    class Meta:
        model = TuitionFee
        fields = ["id", "year", "level", "level_name", "monthly_amount", "created_at"]
        read_only_fields = fields


class SchoolFeeInputSerializer(serializers.Serializer):
    year = serializers.PrimaryKeyRelatedField(queryset=AcademicYear.objects.all())
    level = serializers.PrimaryKeyRelatedField(queryset=GradeLevel.objects.all())
    monthly_amount = serializers.DecimalField(max_digits=14, decimal_places=2)


class SchoolContractSerializer(serializers.ModelSerializer):
    student_name = serializers.CharField(source="student.full_name", read_only=True)
    effective_amount = serializers.SerializerMethodField()

    class Meta:
        model = SchoolContract
        fields = ["id", "number", "student", "student_name", "year", "payer_name", "payer_phone", "monthly_amount",
                  "discount_percent", "effective_amount", "start_month", "end_month", "status", "signed_on",
                  "terminated_on", "termination_reason", "note", "created_at"]
        read_only_fields = fields

    def get_effective_amount(self, obj) -> str:
        from .tuition import effective_amount

        return str(effective_amount(obj))


class SchoolContractCreateSerializer(serializers.Serializer):
    student = serializers.PrimaryKeyRelatedField(queryset=SchoolStudent.objects.all())
    year = serializers.PrimaryKeyRelatedField(queryset=AcademicYear.objects.all())
    number = serializers.CharField(max_length=30, required=False, allow_blank=True)
    payer_name = serializers.CharField(max_length=200, required=False, allow_blank=True, default="")
    payer_phone = serializers.CharField(max_length=30, required=False, allow_blank=True, default="")
    monthly_amount = serializers.DecimalField(max_digits=14, decimal_places=2, required=False)
    discount_percent = serializers.DecimalField(max_digits=5, decimal_places=2, required=False, default=0)
    start_month = serializers.DateField(required=False)
    end_month = serializers.DateField(required=False)
    signed_on = serializers.DateField(required=False)
    note = serializers.CharField(max_length=300, required=False, allow_blank=True, default="")


class SchoolContractUpdateSerializer(serializers.Serializer):
    payer_name = serializers.CharField(max_length=200, required=False, allow_blank=True)
    payer_phone = serializers.CharField(max_length=30, required=False, allow_blank=True)
    monthly_amount = serializers.DecimalField(max_digits=14, decimal_places=2, required=False)
    discount_percent = serializers.DecimalField(max_digits=5, decimal_places=2, required=False)
    start_month = serializers.DateField(required=False)
    end_month = serializers.DateField(required=False)
    note = serializers.CharField(max_length=300, required=False, allow_blank=True)


class SchoolContractTerminateSerializer(serializers.Serializer):
    terminated_on = serializers.DateField(required=False)
    reason = serializers.CharField(max_length=300, required=False, allow_blank=True, default="")


class SchoolPaymentSerializer(serializers.ModelSerializer):
    student_name = serializers.CharField(source="student.full_name", read_only=True)
    contract_number = serializers.CharField(source="contract.number", read_only=True)

    class Meta:
        model = SchoolPayment
        fields = ["id", "contract", "contract_number", "student", "student_name", "amount", "method", "paid_on",
                  "note", "client_ref", "status", "voided_at", "void_reason", "received_by", "created_at"]
        read_only_fields = fields


class SchoolPaymentCreateSerializer(serializers.Serializer):
    contract = serializers.PrimaryKeyRelatedField(queryset=SchoolContract.objects.all())
    amount = serializers.DecimalField(max_digits=14, decimal_places=2)
    method = serializers.ChoiceField(choices=SchoolPaymentMethod.choices, default=SchoolPaymentMethod.CASH)
    paid_on = serializers.DateField(required=False)
    note = serializers.CharField(max_length=300, required=False, allow_blank=True, default="")
    client_ref = serializers.CharField(max_length=64, required=False, allow_blank=True, default="")


class SchoolPaymentVoidSerializer(serializers.Serializer):
    reason = serializers.CharField(max_length=300)


class SchoolBalanceSerializer(serializers.Serializer):
    contract = serializers.IntegerField()
    number = serializers.CharField()
    student = serializers.IntegerField()
    student_name = serializers.CharField()
    year = serializers.IntegerField()
    school_class = serializers.IntegerField(allow_null=True)
    school_class_name = serializers.CharField()
    status = serializers.CharField()
    payer_name = serializers.CharField()
    payer_phone = serializers.CharField()
    monthly_amount = serializers.DecimalField(max_digits=14, decimal_places=2)
    discount_percent = serializers.DecimalField(max_digits=5, decimal_places=2)
    effective_amount = serializers.DecimalField(max_digits=14, decimal_places=2)
    months = serializers.IntegerField()
    charged = serializers.DecimalField(max_digits=14, decimal_places=2)
    paid = serializers.DecimalField(max_digits=14, decimal_places=2)
    debt = serializers.DecimalField(max_digits=14, decimal_places=2)
    prepaid = serializers.DecimalField(max_digits=14, decimal_places=2)


class SchoolStatementMonthSerializer(serializers.Serializer):
    month = serializers.DateField()
    charged = serializers.DecimalField(max_digits=14, decimal_places=2)
    paid = serializers.DecimalField(max_digits=14, decimal_places=2)
    debt = serializers.DecimalField(max_digits=14, decimal_places=2)


class SchoolStatementSerializer(serializers.Serializer):
    summary = SchoolBalanceSerializer()
    months = SchoolStatementMonthSerializer(many=True)
    prepaid_left = serializers.DecimalField(max_digits=14, decimal_places=2)
    payments = SchoolPaymentSerializer(many=True)


class SchoolFinanceSummarySerializer(serializers.Serializer):
    start = serializers.DateField()
    end = serializers.DateField()
    total = serializers.DecimalField(max_digits=14, decimal_places=2)
    count = serializers.IntegerField()
    by_method = serializers.DictField(child=serializers.DecimalField(max_digits=14, decimal_places=2))
    by_month = serializers.DictField(child=serializers.DecimalField(max_digits=14, decimal_places=2))
    by_class = serializers.DictField(child=serializers.DecimalField(max_digits=14, decimal_places=2))
    voided_total = serializers.DecimalField(max_digits=14, decimal_places=2)
    voided_count = serializers.IntegerField()
    