from django import forms
from django.contrib import admin, messages
from django.http import HttpResponseRedirect
from django.utils import timezone
from rest_framework.exceptions import APIException

from apps.audit.services import log_action

from .features import FEATURES
from . import services
from .models import Plan, Subscription, SubscriptionInvoice, SubscriptionPayment


class _PlanFormBase(forms.ModelForm):
    class Meta:
        model = Plan
        exclude = ("features",)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        current = (self.instance.features if self.instance.pk else None) or {}
        for key in FEATURES:
            self.fields[f"feature_{key}"].initial = bool(current.get(key))

    def save(self, commit=True):
        self.instance.features = {
            key: bool(self.cleaned_data.get(f"feature_{key}")) for key in FEATURES
        }
        return super().save(commit=commit)


# Imkoniyatlar JSON o'rniga belgilash katakchalari bilan tahrirlanadi. Maydonlar
# sinf darajasida e'lon qilinishi shart (admin fieldsets shuni talab qiladi).
PlanAdminForm = type(
    "PlanAdminForm",
    (_PlanFormBase,),
    {
        f"feature_{key}": forms.BooleanField(label=label, required=False)
        for key, label in FEATURES.items()
    },
)


@admin.register(Plan)
class PlanAdmin(admin.ModelAdmin):
    form = PlanAdminForm
    list_display = (
        "name",
        "code",
        "audience",
        "price_monthly",
        "price_yearly",
        "currency",
        "is_active",
        "is_public",
        "sort_order",
    )
    list_filter = ("audience", "is_active", "is_public")
    search_fields = ("name", "code")
    ordering = ("sort_order", "id")
    fieldsets = (
        (None, {"fields": ("code", "name", "description", "audience")}),
        ("Narx", {"fields": ("currency", "price_monthly", "price_yearly")}),
        ("Sinov", {"fields": ("trial_days",)}),
        ("Cheklovlar (bo'sh = cheksiz)", {"fields": ("max_branches", "max_staff", "max_students")}),
        ("Imkoniyatlar", {"fields": tuple(f"feature_{key}" for key in FEATURES)}),
        ("Ko'rinish", {"fields": ("is_active", "is_public", "sort_order")}),
    )

    def get_readonly_fields(self, request, obj=None):
        # Kod barqaror identifikator: yaratilgandan keyin o'zgarmaydi.
        return ("code",) if obj else ()

    def has_delete_permission(self, request, obj=None):
        # Tariflar o'chirilmaydi, faqat "sotuvda" belgisi olinadi.
        return False

    def save_model(self, request, obj, form, change):
        super().save_model(request, obj, form, change)
        log_action(
            action="billing.plan_updated" if change else "billing.plan_created",
            actor=request.user,
            target=obj,
            metadata={"code": obj.code, "changed": sorted(form.changed_data)}
            if change
            else {"code": obj.code},
            request=request,
        )


@admin.register(Subscription)
class SubscriptionAdmin(admin.ModelAdmin):
    """Faqat ko'rish. Obunani faollashtirish to'lov orqali, uzaytirish va bekor qilish
    keyingi qadamlarda (tarixga yozilgan holda)."""

    list_display = (
        "organization",
        "plan",
        "state",
        "billing_interval",
        "price",
        "currency",
        "ends_at",
    )
    list_filter = ("status", "billing_interval", "plan")
    search_fields = ("organization__name",)
    raw_id_fields = ("organization", "trial_started_by")
    actions = ["suspend", "unsuspend", "extend_7", "extend_30"]

    def has_manage_permission(self, request):
        return request.user.has_perm("billing.change_subscription")

    def _apply(self, request, queryset, function, **kwargs):
        done = 0
        for row in queryset.select_related("organization"):
            try:
                function(organization=row.organization, actor=request.user, request=request, **kwargs)
                done += 1
            except APIException as error:
                self.message_user(request, f"{row.organization}: {error.detail}", level=messages.ERROR)
        if done:
            self.message_user(request, f"Bajarildi: {done} ta obuna.")

    @admin.action(description="Cheklash (faqat ko'rish)", permissions=["manage"])
    def suspend(self, request, queryset):
        self._apply(request, queryset, services.set_suspended, suspended=True)

    @admin.action(description="Cheklovni olib tashlash", permissions=["manage"])
    def unsuspend(self, request, queryset):
        self._apply(request, queryset, services.set_suspended, suspended=False)

    @admin.action(description="7 kunga uzaytirish (bepul)", permissions=["manage"])
    def extend_7(self, request, queryset):
        self._apply(request, queryset, services.extend_subscription, days=7)

    @admin.action(description="30 kunga uzaytirish (bepul)", permissions=["manage"])
    def extend_30(self, request, queryset):
        self._apply(request, queryset, services.extend_subscription, days=30)

    @admin.display(description="Holati")
    def state(self, obj):
        return Subscription.Status(obj.effective_status()).label

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

class ReadOnlyAdmin(admin.ModelAdmin):
    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(SubscriptionInvoice)
class SubscriptionInvoiceAdmin(ReadOnlyAdmin):
    list_display = ("number", "organization", "plan_name", "billing_interval", "amount", "currency", "status", "created_at")
    list_filter = ("status", "billing_interval")
    search_fields = ("number", "organization__name")


class ManualPaymentForm(forms.ModelForm):
    class Meta:
        model = SubscriptionPayment
        fields = ["invoice", "amount", "method", "external_id", "paid_at", "note"]
        help_texts = {"external_id": "Bank hujjati yoki chek raqami. Pul haqiqatan kelganini tekshirgandan keyin kiriting."}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if "invoice" in self.fields:
            self.fields["invoice"].queryset = SubscriptionInvoice.objects.filter(
                status=SubscriptionInvoice.Status.OPEN
            ).select_related("organization")
            self.fields["paid_at"].initial = timezone.now

    def clean_method(self):
        if self.cleaned_data["method"] == SubscriptionPayment.Method.ONLINE:
            raise forms.ValidationError("Onlayn to'lov qo'lda kiritilmaydi.")
        return self.cleaned_data["method"]

    def clean_paid_at(self):
        if self.cleaned_data["paid_at"] > timezone.now():
            raise forms.ValidationError("To'lov vaqti kelajakda bo'lishi mumkin emas.")
        return self.cleaned_data["paid_at"]

    def clean(self):
        data = super().clean()
        invoice, amount = data.get("invoice"), data.get("amount")
        if invoice and amount is not None and amount != invoice.amount:
            self.add_error("amount", f"Summa mos emas: kutilgan {invoice.amount}.")
        if data.get("external_id"):
            data["external_id"] = services.normalize_external_id(
                SubscriptionPayment.MANUAL, data["external_id"]
            )
            if SubscriptionPayment.objects.filter(
                provider=SubscriptionPayment.MANUAL, external_id=data["external_id"]
            ).exists():
                self.add_error("external_id", "Bu raqam allaqachon kiritilgan.")
        return data


@admin.register(SubscriptionPayment)
class SubscriptionPaymentAdmin(admin.ModelAdmin):
    """Qo'lda to'lovni tasdiqlash. Yozuv `services.record_payment` orqali o'tadi."""

    form = ManualPaymentForm
    list_display = ("external_id", "invoice", "amount", "currency", "method", "provider", "paid_at", "recorded_by")
    list_filter = ("method", "provider")
    search_fields = ("external_id", "invoice__number", "invoice__organization__name")

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

    def changeform_view(self, request, *args, **kwargs):
        try:
            return super().changeform_view(request, *args, **kwargs)
        except APIException as error:
            self.message_user(request, str(error.detail), level=messages.ERROR)
            return HttpResponseRedirect(request.path)

    def save_model(self, request, obj, form, change):
        payment, _ = services.record_payment(
            invoice=obj.invoice, amount=obj.amount, currency=obj.invoice.currency,
            method=obj.method, external_id=obj.external_id, paid_at=obj.paid_at,
            note=obj.note, recorded_by=request.user, request=request,
        )
        obj.pk, obj._state.adding = payment.pk, False
        obj.currency, obj.provider = payment.currency, payment.provider
