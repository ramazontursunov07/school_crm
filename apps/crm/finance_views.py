from decimal import Decimal, InvalidOperation

from django.utils import timezone
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import generics, status
from rest_framework.exceptions import ValidationError
from rest_framework.generics import get_object_or_404
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.audit.services import log_action
from apps.core.exports import ExportThrottle, csv_response
from apps.organizations import roles

from . import finance
from .finance_serializers import (
    DebtorsResponseSerializer,
    ExpenseSerializer,
    PaymentCreateSerializer,
    RefundCreateSerializer,
    TuitionRefundSerializer,
    TuitionPaymentSerializer,
    StudentBalanceSerializer,
    FinanceSummarySerializer,
    VoidSerializer,
)
from .models import Expense, ExpenseCategory, PayMethod, RecordStatus, Student, TuitionPayment, TuitionRefund
from .schedule_views import _parse_date
from .views import CrmMixin, PayrollMixin

MAX_SUMMARY_DAYS = 366
MAX_EXPORT_LIMIT = 20_000


def _filters_date(qs, params, field):
    start, end = _parse_date(params, "from"), _parse_date(params, "to")
    if start:
        qs = qs.filter(**{f"{field}__gte": start})
    if end:
        qs = qs.filter(**{f"{field}__lte": end})
    return qs


_DATES = [OpenApiParameter("from", str), OpenApiParameter("to", str)]


# --- To'lovlar -------------------------------------------------------------------


def payments_queryset(organization, p, branch_id=None):
    qs = TuitionPayment.objects.filter(organization=organization).select_related("student", "group")
    if branch_id:
        qs = qs.filter(group__branch_id=branch_id)
    for name in ("student", "group"):
        if p.get(name, "").isdigit():
            qs = qs.filter(**{f"{name}_id": int(p[name])})
    if p.get("method") in PayMethod.values:
        qs = qs.filter(method=p["method"])
    if p.get("status") in RecordStatus.values:
        qs = qs.filter(status=p["status"])
    return _filters_date(qs, p, "paid_at")


class PaymentListCreateView(CrmMixin, generics.ListCreateAPIView):
    permission_map = {"GET": roles.PAYMENT_VIEW, "POST": roles.PAYMENT_MANAGE}

    def get_serializer_class(self):
        return PaymentCreateSerializer if self.request.method == "POST" else TuitionPaymentSerializer

    def get_queryset(self):
        return payments_queryset(self.organization, self.request.query_params, self.forced_branch_id)

    def _check_payment_scope(self, data):
        """Filialga biriktirilgan xodim faqat o'z filiali o'quvchisi va guruhi uchun to'lov qabul qiladi."""
        branch_id = self.forced_branch_id
        if branch_id and (data["student"].branch_id != branch_id or data["group"].branch_id != branch_id):
            raise ValidationError({"student": ["O'quvchi yoki guruh topilmadi."]})

    @extend_schema(parameters=_DATES + [
        OpenApiParameter("student", int), OpenApiParameter("group", int),
        OpenApiParameter("method", str, enum=PayMethod.values),
        OpenApiParameter("status", str, enum=RecordStatus.values)])
    def get(self, request, *args, **kwargs):
        return super().get(request, *args, **kwargs)

    @extend_schema(request=PaymentCreateSerializer, responses={201: TuitionPaymentSerializer, 200: TuitionPaymentSerializer})
    def post(self, request, *args, **kwargs):
        ser = PaymentCreateSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        self._check_payment_scope(ser.validated_data)
        payment, created = finance.create_payment(
            organization=self.organization, user=request.user, data=dict(ser.validated_data), request=request)
        payment = self.get_queryset().get(pk=payment.pk)
        return Response(TuitionPaymentSerializer(payment).data,
                        status=status.HTTP_201_CREATED if created else status.HTTP_200_OK)


class PaymentDetailView(CrmMixin, generics.RetrieveAPIView):
    serializer_class = TuitionPaymentSerializer
    permission_map = {"GET": roles.PAYMENT_VIEW}

    def get_queryset(self):
        return self.branch_scope(TuitionPayment.objects.filter(organization=self.organization),
                                 "group__branch_id").select_related("student", "group")


class PaymentVoidView(CrmMixin, APIView):
    http_method_names = ["post", "options"]
    permission_map = {"POST": roles.PAYMENT_VOID}

    @extend_schema(request=VoidSerializer, responses=TuitionPaymentSerializer)
    def post(self, request, org_id, pk):
        payment = get_object_or_404(self.branch_scope(
            TuitionPayment.objects.filter(organization=self.organization), "group__branch_id"), pk=pk)
        data = VoidSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        finance.void_payment(payment=payment, user=request.user, reason=data.validated_data["reason"], request=request)
        payment = TuitionPayment.objects.select_related("student", "group").get(pk=pk)
        return Response(TuitionPaymentSerializer(payment).data)


class PaymentRefundView(CrmMixin, APIView):
    """To'lovdan to'liq yoki qisman qaytarish (sabab majburiy; to'lov o'zgarmaydi)."""

    http_method_names = ["post", "options"]
    permission_map = {"POST": roles.PAYMENT_VOID}

    @extend_schema(request=RefundCreateSerializer, responses={201: TuitionRefundSerializer, 200: TuitionRefundSerializer})
    def post(self, request, org_id, pk):
        payment = get_object_or_404(self.branch_scope(
            TuitionPayment.objects.filter(organization=self.organization), "group__branch_id"), pk=pk)
        data = RefundCreateSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        refund, created = finance.create_refund(
            payment=payment, user=request.user, data=dict(data.validated_data), request=request)
        refund = TuitionRefund.objects.select_related("payment__student").get(pk=refund.pk)
        return Response(TuitionRefundSerializer(refund).data,
                        status=status.HTTP_201_CREATED if created else status.HTTP_200_OK)


class RefundListView(CrmMixin, generics.ListAPIView):
    serializer_class = TuitionRefundSerializer
    permission_map = {"GET": roles.PAYMENT_VIEW}

    def get_queryset(self):
        qs = self.branch_scope(TuitionRefund.objects.filter(organization=self.organization),
                               "payment__group__branch_id").select_related("payment__student")
        p = self.request.query_params
        if p.get("payment", "").isdigit():
            qs = qs.filter(payment_id=int(p["payment"]))
        if p.get("student", "").isdigit():
            qs = qs.filter(payment__student_id=int(p["student"]))
        if p.get("status") in RecordStatus.values:
            qs = qs.filter(status=p["status"])
        return _filters_date(qs, p, "refunded_at")

    @extend_schema(parameters=_DATES + [OpenApiParameter("payment", int), OpenApiParameter("student", int),
                                        OpenApiParameter("status", str, enum=RecordStatus.values)])
    def get(self, request, *args, **kwargs):
        return super().get(request, *args, **kwargs)


class RefundVoidView(CrmMixin, APIView):
    http_method_names = ["post", "options"]
    permission_map = {"POST": roles.PAYMENT_VOID}

    @extend_schema(request=VoidSerializer, responses=TuitionRefundSerializer)
    def post(self, request, org_id, pk):
        refund = get_object_or_404(self.branch_scope(
            TuitionRefund.objects.filter(organization=self.organization), "payment__group__branch_id"), pk=pk)
        data = VoidSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        finance.void_refund(refund=refund, user=request.user, reason=data.validated_data["reason"], request=request)
        refund = TuitionRefund.objects.select_related("payment__student").get(pk=pk)
        return Response(TuitionRefundSerializer(refund).data)


# --- Xarajatlar ------------------------------------------------------------------


class ExpenseListCreateView(PayrollMixin, generics.ListCreateAPIView):
    serializer_class = ExpenseSerializer
    permission_map = {"GET": roles.EXPENSE_VIEW, "POST": roles.EXPENSE_MANAGE}

    def get_queryset(self):
        qs = self.branch_scope(Expense.objects.filter(organization=self.organization))
        p = self.request.query_params
        if p.get("category") in ExpenseCategory.values:
            qs = qs.filter(category=p["category"])
        if p.get("status") in RecordStatus.values:
            qs = qs.filter(status=p["status"])
        if p.get("branch", "").isdigit():
            qs = qs.filter(branch_id=int(p["branch"]))
        return _filters_date(qs, p, "spent_at")

    @extend_schema(parameters=_DATES + [
        OpenApiParameter("category", str, enum=ExpenseCategory.values),
        OpenApiParameter("status", str, enum=RecordStatus.values), OpenApiParameter("branch", int)])
    def get(self, request, *args, **kwargs):
        return super().get(request, *args, **kwargs)

    def perform_create(self, serializer):
        serializer.instance = finance.create_expense(
            organization=self.organization, user=self.request.user,
            data=self.enforce_branch(dict(serializer.validated_data)), request=self.request)


class ExpenseDetailView(PayrollMixin, generics.RetrieveUpdateAPIView):
    serializer_class = ExpenseSerializer
    http_method_names = ["get", "patch", "head", "options"]
    permission_map = {"GET": roles.EXPENSE_VIEW, "PATCH": roles.EXPENSE_MANAGE}

    def get_queryset(self):
        return self.branch_scope(Expense.objects.filter(organization=self.organization))

    def perform_update(self, serializer):
        finance.update_expense(expense=serializer.instance, user=self.request.user,
                               data=self.enforce_branch(dict(serializer.validated_data), current=serializer.instance),
                               request=self.request)

    def update(self, request, *args, **kwargs):
        super().update(request, *args, **kwargs)
        return Response(ExpenseSerializer(self.get_queryset().get(pk=kwargs["pk"])).data)


class ExpenseVoidView(PayrollMixin, APIView):
    http_method_names = ["post", "options"]
    permission_map = {"POST": roles.EXPENSE_MANAGE}

    @extend_schema(request=VoidSerializer, responses=ExpenseSerializer)
    def post(self, request, org_id, pk):
        expense = get_object_or_404(self.branch_scope(Expense.objects.filter(organization=self.organization)), pk=pk)
        data = VoidSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        finance.void_expense(expense=expense, user=request.user, reason=data.validated_data["reason"], request=request)
        return Response(ExpenseSerializer(Expense.objects.get(pk=pk)).data)


# --- Qarzdorlik va xulosa --------------------------------------------------------


class StudentBalanceView(CrmMixin, APIView):
    http_method_names = ["get", "head", "options"]
    permission_map = {"GET": roles.PAYMENT_VIEW}

    @extend_schema(responses=StudentBalanceSerializer)
    def get(self, request, org_id, pk):
        student = get_object_or_404(self.students(), pk=pk)
        return Response(StudentBalanceSerializer(
            finance.student_balance(self.organization, student, self.forced_branch_id)).data)


class DebtorsView(CrmMixin, APIView):
    http_method_names = ["get", "head", "options"]
    permission_map = {"GET": roles.PAYMENT_VIEW}

    @extend_schema(parameters=[OpenApiParameter("group", int), OpenApiParameter("q", str),
                               OpenApiParameter("min_debt", str), OpenApiParameter("limit", int)],
                   responses=DebtorsResponseSerializer)
    def get(self, request, org_id):
        p = request.query_params
        try:
            min_debt = Decimal(p.get("min_debt") or "0")
        except InvalidOperation:
            raise ValidationError({"min_debt": ["Son kiriting."]})
        limit = int(p["limit"]) if p.get("limit", "").isdigit() else 100
        data = finance.debtors(
            self.organization, group_id=int(p["group"]) if p.get("group", "").isdigit() else None,
            q=(p.get("q") or "").strip()[:100], min_debt=min_debt, limit=max(1, min(limit, 500)),
            branch_id=self.forced_branch_id)
        return Response(DebtorsResponseSerializer(data).data)


class FinanceSummaryView(CrmMixin, APIView):
    http_method_names = ["get", "head", "options"]
    permission_map = {"GET": roles.FINANCE_REPORT}

    @extend_schema(parameters=_DATES, responses=FinanceSummarySerializer)
    def get(self, request, org_id):
        today = timezone.localdate()
        p = request.query_params
        start = _parse_date(p, "from") or today.replace(day=1)
        end = _parse_date(p, "to") or today
        if end < start:
            raise ValidationError({"to": ["Oxirgi sana boshidan oldin bo'lmaydi."]})
        if (end - start).days + 1 > MAX_SUMMARY_DAYS:
            raise ValidationError({"to": [f"Oraliq {MAX_SUMMARY_DAYS} kundan oshmasligi kerak."]})
        data = finance.summary(self.organization, start, end, self.forced_branch_id)
        data["period"] = {"from": str(start), "to": str(end)}
        return Response(FinanceSummarySerializer(data).data)


# --- CSV eksport -----------------------------------------------------------------


class PaymentExportView(CrmMixin, APIView):
    """To'lovlar ro'yxati (ro'yxatdagi filtrlar bilan) CSV ko'rinishida."""

    http_method_names = ["get", "head", "options"]
    permission_map = {"GET": roles.PAYMENT_VIEW}
    throttle_classes = [ExportThrottle]

    @extend_schema(parameters=_DATES + [OpenApiParameter("student", int), OpenApiParameter("group", int),
                                        OpenApiParameter("method", str, enum=PayMethod.values),
                                        OpenApiParameter("status", str, enum=RecordStatus.values)],
                   responses={(200, "text/csv"): bytes})
    def get(self, request, org_id):
        qs = payments_queryset(self.organization, request.query_params, self.forced_branch_id).order_by("paid_at", "id")
        rows = [[p.paid_at, str(p.student), p.group.name, p.amount, p.get_method_display(), p.get_status_display(),
                 p.note, p.void_reason] for p in qs]
        log_action(action="export.crm_payments", organization=self.organization, actor=request.user,
                   metadata={"rows": len(rows)}, request=request)
        return csv_response("tolovlar.csv", ["Sana", "O'quvchi", "Guruh", "Summa", "Usul", "Holat", "Izoh",
                                             "Bekor qilish sababi"], rows)


class DebtorsExportView(CrmMixin, APIView):
    http_method_names = ["get", "head", "options"]
    permission_map = {"GET": roles.PAYMENT_VIEW}
    throttle_classes = [ExportThrottle]

    @extend_schema(parameters=[OpenApiParameter("group", int), OpenApiParameter("q", str),
                               OpenApiParameter("min_debt", str)], responses={(200, "text/csv"): bytes})
    def get(self, request, org_id):
        p = request.query_params
        try:
            min_debt = Decimal(p.get("min_debt") or "0")
        except InvalidOperation:
            raise ValidationError({"min_debt": ["Son kiriting."]})
        data = finance.debtors(
            self.organization, group_id=int(p["group"]) if p.get("group", "").isdigit() else None,
            q=(p.get("q") or "").strip()[:100], min_debt=min_debt, limit=MAX_EXPORT_LIMIT,
            branch_id=self.forced_branch_id)
        rows = [[r["name"], r["phone"], r["debt"], "; ".join(f"{g['group_name']}: {g['debt']}" for g in r["groups"])]
                for r in data["results"]]
        log_action(action="export.crm_debtors", organization=self.organization, actor=request.user,
                   metadata={"rows": len(rows)}, request=request)
        return csv_response("qarzdorlar.csv", ["O'quvchi", "Telefon", "Qarz", "Guruhlar"], rows)
