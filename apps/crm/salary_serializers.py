import re
from datetime import date
from decimal import Decimal

from django.contrib.auth import get_user_model
from rest_framework import serializers

from .models import (
    PayMethod,
    SalaryKind,
    SalaryPayment,
    SalaryPaymentKind,
    SalaryScheme,
    SalarySheet,
    SalarySheetChange,
)
from .salary import display_name

User = get_user_model()
MONEY = {"max_digits": 14, "decimal_places": 2}


class MonthField(serializers.Field):
    """`YYYY-MM` ko'rinishidagi oy; ichki qiymat — oyning 1-sanasi."""

    default_error_messages = {"invalid": "Oyni YYYY-MM ko'rinishida kiriting (masalan 2026-11)."}

    def to_internal_value(self, data):
        m = re.fullmatch(r"(\d{4})-(\d{2})", str(data))
        if not m or not 1 <= int(m[2]) <= 12 or int(m[1]) < 2000:
            self.fail("invalid")
        return date(int(m[1]), int(m[2]), 1)

    def to_representation(self, value):
        return value.strftime("%Y-%m")


from drf_spectacular.extensions import OpenApiSerializerFieldExtension  # noqa: E402


class MonthFieldScheme(OpenApiSerializerFieldExtension):
    target_class = "apps.crm.salary_serializers.MonthField"

    def map_serializer_field(self, auto_schema, direction):
        return {"type": "string", "pattern": r"^\d{4}-\d{2}$", "example": "2026-11"}


def parse_month(raw):
    return MonthField().to_internal_value(raw)


class _UserNameMixin(serializers.Serializer):
    user_name = serializers.SerializerMethodField()

    def get_user_name(self, obj) -> str:
        return display_name(obj.user)


class SchemeSerializer(serializers.ModelSerializer):
    user = serializers.PrimaryKeyRelatedField(queryset=User.objects.all())
    user_name = serializers.SerializerMethodField()
    amount = serializers.DecimalField(required=False, default=Decimal("0"), min_value=Decimal("0"),
                                      max_value=Decimal("999999999999"), **MONEY)
    percent = serializers.DecimalField(required=False, default=Decimal("0"), min_value=Decimal("0"),
                                       max_value=Decimal("100"), max_digits=5, decimal_places=2)

    class Meta:
        model = SalaryScheme
        fields = ["id", "user", "user_name", "kind", "amount", "percent", "effective_from", "created_at"]
        read_only_fields = ["id", "user_name", "created_at"]

    def get_user_name(self, obj) -> str:
        return display_name(obj.user)

    def validate(self, attrs):
        kind = attrs["kind"]
        if kind == SalaryKind.PERCENT:
            if attrs["percent"] <= 0:
                raise serializers.ValidationError({"percent": "Foizni kiriting (0 dan katta)."})
            attrs["amount"] = Decimal("0")
        else:
            if attrs["amount"] <= 0:
                raise serializers.ValidationError({"amount": "Summani kiriting (0 dan katta)."})
            attrs["percent"] = Decimal("0")
        return attrs


class SheetChangeSerializer(serializers.ModelSerializer):
    changed_by_name = serializers.SerializerMethodField()

    class Meta:
        model = SalarySheetChange
        fields = ["id", "action", "kind", "lessons_count", "income_base", "calculated", "adjustment",
                  "adjustment_note", "total", "status", "changed_by", "changed_by_name", "changed_at"]
        read_only_fields = fields

    def get_changed_by_name(self, obj) -> str | None:
        u = obj.changed_by
        return (u.get_full_name() or u.get_username()) if u else None


class SheetSerializer(serializers.ModelSerializer):
    month = MonthField(read_only=True)
    user_name = serializers.SerializerMethodField()

    class Meta:
        model = SalarySheet
        fields = ["id", "user", "user_name", "month", "kind", "amount", "percent", "lessons_count", "income_base",
                  "calculated", "adjustment", "adjustment_note", "total", "status", "approved_at"]
        read_only_fields = fields

    def get_user_name(self, obj) -> str:
        return display_name(obj.user)


class SheetUpdateSerializer(serializers.Serializer):
    adjustment = serializers.DecimalField(required=False, min_value=Decimal("-999999999999"),
                                          max_value=Decimal("999999999999"), **MONEY)
    adjustment_note = serializers.CharField(required=False, allow_blank=True, max_length=300)


class SheetGenerateSerializer(serializers.Serializer):
    month = MonthField()
    user = serializers.IntegerField(required=False)


class GenerateResultSerializer(serializers.Serializer):
    created = serializers.ListField(child=serializers.IntegerField())
    updated = serializers.ListField(child=serializers.IntegerField())
    skipped = serializers.ListField(child=serializers.DictField())


class SalaryPaymentSerializer(serializers.ModelSerializer):
    user_name = serializers.SerializerMethodField()

    class Meta:
        model = SalaryPayment
        fields = ["id", "user", "user_name", "kind", "amount", "method", "paid_at", "note", "client_ref",
                  "status", "void_reason", "voided_at", "created_at"]
        read_only_fields = fields

    def get_user_name(self, obj) -> str:
        return display_name(obj.user)


class SalaryPaymentCreateSerializer(serializers.Serializer):
    user = serializers.PrimaryKeyRelatedField(queryset=User.objects.all())
    kind = serializers.ChoiceField(choices=SalaryPaymentKind.choices, default=SalaryPaymentKind.SALARY)
    amount = serializers.DecimalField(min_value=Decimal("0.01"), max_value=Decimal("999999999999"), **MONEY)
    method = serializers.ChoiceField(choices=PayMethod.choices, default=PayMethod.CASH)
    paid_at = serializers.DateField(required=False)
    note = serializers.CharField(max_length=300, required=False, allow_blank=True, default="")
    client_ref = serializers.CharField(max_length=64, required=False, allow_blank=True, default="")


class SalaryVoidSerializer(serializers.Serializer):
    reason = serializers.CharField(max_length=300)


class SalaryBalanceSerializer(serializers.Serializer):
    user = serializers.IntegerField()
    name = serializers.CharField()
    accrued = serializers.DecimalField(**MONEY)
    paid = serializers.DecimalField(**MONEY)
    advances = serializers.DecimalField(**MONEY)
    owed = serializers.DecimalField(**MONEY)
    draft = serializers.DecimalField(**MONEY)


class MySalarySerializer(serializers.Serializer):
    balance = SalaryBalanceSerializer(allow_null=True)
    sheets = SheetSerializer(many=True)
    payments = SalaryPaymentSerializer(many=True)
