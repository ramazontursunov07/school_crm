from decimal import Decimal

from rest_framework import serializers

from apps.organizations.models import Branch

from .models import Expense, Group, PayMethod, Student, TuitionPayment, TuitionRefund

MONEY = {"max_digits": 14, "decimal_places": 2}


class TuitionPaymentSerializer(serializers.ModelSerializer):
    student_name = serializers.SerializerMethodField()
    group_name = serializers.CharField(source="group.name", read_only=True)

    class Meta:
        model = TuitionPayment
        fields = ["id", "student", "student_name", "group", "group_name", "amount", "method", "paid_at",
                  "note", "client_ref", "status", "void_reason", "voided_at", "created_at"]
        read_only_fields = fields

    def get_student_name(self, obj) -> str:
        return str(obj.student)


class PaymentCreateSerializer(serializers.Serializer):
    student = serializers.PrimaryKeyRelatedField(queryset=Student.objects.all())
    group = serializers.PrimaryKeyRelatedField(queryset=Group.objects.all())
    amount = serializers.DecimalField(min_value=Decimal("0.01"), max_value=Decimal("999999999999"), **MONEY)
    method = serializers.ChoiceField(choices=PayMethod.choices, default=PayMethod.CASH)
    paid_at = serializers.DateField(required=False)
    note = serializers.CharField(max_length=300, required=False, allow_blank=True, default="")
    client_ref = serializers.CharField(max_length=64, required=False, allow_blank=True, default="")
    confirm_duplicate = serializers.BooleanField(required=False, default=False)


class RefundCreateSerializer(serializers.Serializer):
    amount = serializers.DecimalField(min_value=Decimal("0.01"), max_value=Decimal("999999999999"), **MONEY)
    method = serializers.ChoiceField(choices=PayMethod.choices, default=PayMethod.CASH)
    refunded_at = serializers.DateField(required=False)
    reason = serializers.CharField(max_length=300)
    client_ref = serializers.CharField(max_length=64, required=False, allow_blank=True, default="")


class TuitionRefundSerializer(serializers.ModelSerializer):
    student = serializers.IntegerField(source="payment.student_id", read_only=True)
    student_name = serializers.SerializerMethodField()
    group = serializers.IntegerField(source="payment.group_id", read_only=True)

    class Meta:
        model = TuitionRefund
        fields = ["id", "payment", "student", "student_name", "group", "amount", "method", "refunded_at", "reason",
                  "client_ref", "status", "void_reason", "voided_at", "created_at"]
        read_only_fields = fields

    def get_student_name(self, obj) -> str:
        return str(obj.payment.student)


class VoidSerializer(serializers.Serializer):
    reason = serializers.CharField(max_length=300)


class ExpenseSerializer(serializers.ModelSerializer):
    branch = serializers.PrimaryKeyRelatedField(queryset=Branch.objects.all(), required=False, allow_null=True)

    class Meta:
        model = Expense
        fields = ["id", "branch", "category", "amount", "method", "spent_at", "description", "status",
                  "void_reason", "voided_at", "created_at"]
        read_only_fields = ["id", "status", "void_reason", "voided_at", "created_at"]
        extra_kwargs = {"amount": {"min_value": Decimal("0.01"), "max_value": Decimal("999999999999")}}


class BalanceGroupSerializer(serializers.Serializer):
    group = serializers.IntegerField()
    group_name = serializers.CharField()
    charged = serializers.DecimalField(**MONEY)
    paid = serializers.DecimalField(**MONEY)
    refunded = serializers.DecimalField(**MONEY, default=0)
    balance = serializers.DecimalField(**MONEY)
    debt = serializers.DecimalField(**MONEY)


class BalanceTotalsSerializer(serializers.Serializer):
    charged = serializers.DecimalField(**MONEY)
    paid = serializers.DecimalField(**MONEY)
    refunded = serializers.DecimalField(**MONEY)
    balance = serializers.DecimalField(**MONEY)
    debt = serializers.DecimalField(**MONEY)


class StudentBalanceSerializer(serializers.Serializer):
    student = serializers.IntegerField()
    name = serializers.CharField()
    groups = BalanceGroupSerializer(many=True)
    totals = BalanceTotalsSerializer()


class DebtorSerializer(serializers.Serializer):
    student = serializers.IntegerField()
    name = serializers.CharField()
    phone = serializers.CharField(allow_blank=True)
    debt = serializers.DecimalField(**MONEY)
    groups = BalanceGroupSerializer(many=True)


class DebtorsResponseSerializer(serializers.Serializer):
    count = serializers.IntegerField()
    total_debt = serializers.DecimalField(**MONEY)
    results = DebtorSerializer(many=True)


class MonthSerializer(serializers.Serializer):
    month = serializers.CharField()
    income = serializers.DecimalField(**MONEY)
    refunded = serializers.DecimalField(**MONEY)
    expense = serializers.DecimalField(**MONEY)
    net = serializers.DecimalField(**MONEY)


class FinanceSummarySerializer(serializers.Serializer):
    period = serializers.DictField(child=serializers.CharField())
    income = serializers.DecimalField(**MONEY)
    income_count = serializers.IntegerField()
    refunded = serializers.DecimalField(**MONEY)
    refund_count = serializers.IntegerField()
    expense = serializers.DecimalField(**MONEY)
    expense_count = serializers.IntegerField()
    net = serializers.DecimalField(**MONEY)
    income_by_method = serializers.DictField(child=serializers.DecimalField(**MONEY))
    expense_by_category = serializers.DictField(child=serializers.DecimalField(**MONEY))
    by_month = MonthSerializer(many=True)
