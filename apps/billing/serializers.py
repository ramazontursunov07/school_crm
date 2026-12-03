from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers

from .models import Plan, Subscription, SubscriptionInvoice, SubscriptionPayment


class PlanSerializer(serializers.ModelSerializer):
    yearly_discount_percent = serializers.IntegerField(read_only=True)
    limits = serializers.SerializerMethodField()
    features = serializers.SerializerMethodField()

    class Meta:
        model = Plan
        fields = [
            "code",
            "name",
            "description",
            "audience",
            "currency",
            "price_monthly",
            "price_yearly",
            "yearly_discount_percent",
            "trial_days",
            "limits",
            "features",
        ]
        read_only_fields = fields

    @extend_schema_field(
        {
            "type": "object",
            "description": "Cheklovlar. null = cheksiz.",
            "properties": {
                "branches": {"type": "integer", "nullable": True},
                "staff": {"type": "integer", "nullable": True},
                "students": {"type": "integer", "nullable": True},
            },
        }
    )
    def get_limits(self, plan):
        return plan.limits

    @extend_schema_field(
        {
            "type": "object",
            "description": "Barcha imkoniyatlar: {kalit: true/false}.",
            "additionalProperties": {"type": "boolean"},
        }
    )
    def get_features(self, plan):
        return plan.feature_map()


class SubscriptionSerializer(serializers.ModelSerializer):
    """`plan` tarifning HOZIRGI katalog ko'rinishi; `price` va `currency` esa shu
    obuna uchun kelishilgan narx (tarif narxi keyin o'zgarsa ham o'zgarmaydi)."""

    plan = PlanSerializer(read_only=True)
    status = serializers.SerializerMethodField()
    is_trial = serializers.BooleanField(read_only=True)
    billing_interval = serializers.SerializerMethodField()
    currency = serializers.SerializerMethodField()
    ends_at = serializers.DateTimeField(read_only=True)
    days_left = serializers.SerializerMethodField()
    cancel_at_period_end = serializers.SerializerMethodField()

    class Meta:
        model = Subscription
        fields = [
            "id",
            "plan",
            "status",
            "is_trial",
            "billing_interval",
            "price",
            "currency",
            "trial_started_at",
            "trial_ends_at",
            "current_period_start",
            "current_period_end",
            "ends_at",
            "days_left",
            "cancel_at_period_end",
            "created_at",
        ]
        read_only_fields = fields

    def get_status(self, subscription) -> str:
        # Vaqt bo'yicha hisoblangan holat: yopish buyrug'i kechiksa ham to'g'ri.
        return subscription.effective_status()

    def get_billing_interval(self, subscription) -> str | None:
        return subscription.billing_interval or None

    def get_currency(self, subscription) -> str | None:
        return subscription.currency or None

    def get_cancel_at_period_end(self, subscription) -> bool:
        return subscription.cancelled_at is not None

    def get_days_left(self, subscription) -> int:
        return subscription.days_left()


class SubscriptionStateSerializer(serializers.Serializer):
    subscription = SubscriptionSerializer(allow_null=True)
    pending_checkout = SubscriptionSerializer(allow_null=True)
    trial_available = serializers.BooleanField()


class StartTrialSerializer(serializers.Serializer):
    plan = serializers.SlugField(max_length=40, help_text="Tarif kodi")


class CheckoutSerializer(serializers.Serializer):
    plan = serializers.SlugField(max_length=40, help_text="Tarif kodi")
    interval = serializers.ChoiceField(choices=Subscription.Interval.choices)


class RenewSerializer(serializers.Serializer):
    interval = serializers.ChoiceField(choices=Subscription.Interval.choices)


class InvoiceSerializer(serializers.ModelSerializer):
    class Meta:
        model = SubscriptionInvoice
        fields = [
            "id", "number", "plan_name", "billing_interval", "amount", "currency",
            "status", "expires_at", "created_at", "paid_at", "voided_at",
        ]
        read_only_fields = fields


class PaymentSerializer(serializers.ModelSerializer):
    invoice_number = serializers.CharField(source="invoice.number", read_only=True)

    class Meta:
        model = SubscriptionPayment
        fields = [
            "id", "invoice", "invoice_number", "amount", "currency", "method",
            "provider", "paid_at", "created_at",
        ]
        read_only_fields = fields
        