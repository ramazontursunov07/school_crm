from django.contrib.auth import get_user_model
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import generics, status
from rest_framework.generics import get_object_or_404
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.organizations import roles

from . import salary
from .models import (
    RecordStatus,
    SalaryPayment,
    SalaryPaymentKind,
    SalaryScheme,
    SalarySheet,
    SalarySheetChange,
    SheetStatus,
)
from .salary_serializers import (
    GenerateResultSerializer,
    SheetChangeSerializer,
    SheetGenerateSerializer,
    MySalarySerializer,
    SalaryBalanceSerializer,
    SalaryPaymentCreateSerializer,
    SalaryPaymentSerializer,
    SalaryVoidSerializer,
    SchemeSerializer,
    SheetSerializer,
    SheetUpdateSerializer,
    parse_month,
)
from .schedule_views import _parse_date
from .views import PayrollMixin

User = get_user_model()


class SchemeListCreateView(PayrollMixin, generics.ListCreateAPIView):
    serializer_class = SchemeSerializer
    permission_map = {"GET": roles.SALARY_VIEW, "POST": roles.SALARY_MANAGE}

    def get_queryset(self):
        qs = self.staff_scope(SalaryScheme.objects.filter(organization=self.organization)).select_related("user")
        if self.request.query_params.get("user", "").isdigit():
            qs = qs.filter(user_id=int(self.request.query_params["user"]))
        return qs

    @extend_schema(parameters=[OpenApiParameter("user", int)])
    def get(self, request, *args, **kwargs):
        return super().get(request, *args, **kwargs)

    def perform_create(self, serializer):
        self.check_staff(serializer.validated_data["user"])
        serializer.instance = salary.create_scheme(
            organization=self.organization, user=self.request.user,
            data=dict(serializer.validated_data), request=self.request)


class SchemeDetailView(PayrollMixin, generics.RetrieveDestroyAPIView):
    serializer_class = SchemeSerializer
    permission_map = {"GET": roles.SALARY_VIEW, "DELETE": roles.SALARY_MANAGE}

    def get_queryset(self):
        return self.staff_scope(SalaryScheme.objects.filter(organization=self.organization)).select_related("user")

    def perform_destroy(self, instance):
        salary.delete_scheme(scheme=instance, user=self.request.user, request=self.request)


class SheetListView(PayrollMixin, generics.ListAPIView):
    serializer_class = SheetSerializer
    permission_map = {"GET": roles.SALARY_VIEW}

    def get_queryset(self):
        qs = self.staff_scope(SalarySheet.objects.filter(organization=self.organization)).select_related("user")
        p = self.request.query_params
        if p.get("user", "").isdigit():
            qs = qs.filter(user_id=int(p["user"]))
        if p.get("status") in SheetStatus.values:
            qs = qs.filter(status=p["status"])
        if p.get("month"):
            qs = qs.filter(month=parse_month(p["month"]))
        return qs

    @extend_schema(parameters=[OpenApiParameter("user", int), OpenApiParameter("month", str),
                               OpenApiParameter("status", str, enum=SheetStatus.values)])
    def get(self, request, *args, **kwargs):
        return super().get(request, *args, **kwargs)


class SheetGenerateView(PayrollMixin, APIView):
    http_method_names = ["post", "options"]
    permission_map = {"POST": roles.SALARY_MANAGE}

    @extend_schema(request=SheetGenerateSerializer, responses=GenerateResultSerializer)
    def post(self, request, org_id):
        data = SheetGenerateSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        if data.validated_data.get("user") is not None:
            self.check_staff(data.validated_data["user"])
        result = salary.generate_sheets(
            organization=self.organization, actor=request.user, month=data.validated_data["month"],
            user_id=data.validated_data.get("user"), request=request, only_users=self.branch_staff_ids())
        return Response(result)


class SheetDetailView(PayrollMixin, generics.RetrieveUpdateAPIView):
    serializer_class = SheetSerializer
    http_method_names = ["get", "patch", "head", "options"]
    permission_map = {"GET": roles.SALARY_VIEW, "PATCH": roles.SALARY_MANAGE}

    def get_queryset(self):
        return self.staff_scope(SalarySheet.objects.filter(organization=self.organization)).select_related("user")

    @extend_schema(request=SheetUpdateSerializer, responses=SheetSerializer)
    def patch(self, request, *args, **kwargs):
        sheet = self.get_object()
        data = SheetUpdateSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        salary.update_sheet(sheet=sheet, user=request.user, data=data.validated_data, request=request)
        return Response(SheetSerializer(self.get_queryset().get(pk=sheet.pk)).data)


class SheetHistoryView(PayrollMixin, APIView):
    """Oylik hisob-kitob tarixi: har hisoblash, tuzatish va tasdiqlash (faqat qo'shiladi)."""

    http_method_names = ["get", "head", "options"]
    permission_map = {"GET": roles.SALARY_VIEW}

    @extend_schema(responses=SheetChangeSerializer(many=True))
    def get(self, request, org_id, pk):
        sheet = get_object_or_404(self.staff_scope(SalarySheet.objects.filter(organization=self.organization)), pk=pk)
        rows = SalarySheetChange.objects.filter(sheet=sheet).select_related("changed_by")
        return Response(SheetChangeSerializer(rows, many=True).data)


class SheetApproveView(PayrollMixin, APIView):
    http_method_names = ["post", "options"]
    permission_map = {"POST": roles.SALARY_MANAGE}

    @extend_schema(request=None, responses=SheetSerializer)
    def post(self, request, org_id, pk):
        sheet = get_object_or_404(self.staff_scope(SalarySheet.objects.filter(organization=self.organization)), pk=pk)
        salary.approve_sheet(sheet=sheet, user=request.user, request=request)
        return Response(SheetSerializer(SalarySheet.objects.select_related("user").get(pk=pk)).data)


class SalaryPaymentListCreateView(PayrollMixin, generics.ListCreateAPIView):
    permission_map = {"GET": roles.SALARY_VIEW, "POST": roles.SALARY_MANAGE}

    def get_serializer_class(self):
        return SalaryPaymentCreateSerializer if self.request.method == "POST" else SalaryPaymentSerializer

    def get_queryset(self):
        qs = self.staff_scope(SalaryPayment.objects.filter(organization=self.organization)).select_related("user")
        p = self.request.query_params
        if p.get("user", "").isdigit():
            qs = qs.filter(user_id=int(p["user"]))
        if p.get("kind") in SalaryPaymentKind.values:
            qs = qs.filter(kind=p["kind"])
        if p.get("status") in RecordStatus.values:
            qs = qs.filter(status=p["status"])
        start, end = _parse_date(p, "from"), _parse_date(p, "to")
        if start:
            qs = qs.filter(paid_at__gte=start)
        if end:
            qs = qs.filter(paid_at__lte=end)
        return qs

    @extend_schema(parameters=[
        OpenApiParameter("user", int), OpenApiParameter("from", str), OpenApiParameter("to", str),
        OpenApiParameter("kind", str, enum=SalaryPaymentKind.values),
        OpenApiParameter("status", str, enum=RecordStatus.values)])
    def get(self, request, *args, **kwargs):
        return super().get(request, *args, **kwargs)

    @extend_schema(request=SalaryPaymentCreateSerializer,
                   responses={201: SalaryPaymentSerializer, 200: SalaryPaymentSerializer})
    def post(self, request, *args, **kwargs):
        ser = SalaryPaymentCreateSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        self.check_staff(ser.validated_data["user"])
        payment, created = salary.create_payment(
            organization=self.organization, user=request.user, data=dict(ser.validated_data), request=request)
        payment = self.get_queryset().get(pk=payment.pk)
        return Response(SalaryPaymentSerializer(payment).data,
                        status=status.HTTP_201_CREATED if created else status.HTTP_200_OK)


class SalaryPaymentVoidView(PayrollMixin, APIView):
    http_method_names = ["post", "options"]
    permission_map = {"POST": roles.SALARY_MANAGE}

    @extend_schema(request=SalaryVoidSerializer, responses=SalaryPaymentSerializer)
    def post(self, request, org_id, pk):
        payment = get_object_or_404(self.staff_scope(SalaryPayment.objects.filter(organization=self.organization)), pk=pk)
        data = SalaryVoidSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        salary.void_payment(payment=payment, user=request.user, reason=data.validated_data["reason"], request=request)
        return Response(SalaryPaymentSerializer(SalaryPayment.objects.select_related("user").get(pk=pk)).data)


class SalaryBalancesView(PayrollMixin, APIView):
    http_method_names = ["get", "head", "options"]
    permission_map = {"GET": roles.SALARY_VIEW}

    @extend_schema(responses=SalaryBalanceSerializer(many=True))
    def get(self, request, org_id):
        rows = salary.balances(self.organization)
        ids = self.branch_staff_ids()
        if ids is not None:
            rows = [r for r in rows if r["user"] in ids]
        return Response(SalaryBalanceSerializer(rows, many=True).data)


class MySalaryView(PayrollMixin, APIView):
    """Xodim o'z ish haqini ko'radi: faqat tasdiqlangan hisob-kitoblar va o'z to'lovlari."""

    http_method_names = ["get", "head", "options"]
    permission_map = {"GET": roles.SALARY_SELF}

    @extend_schema(responses=MySalarySerializer)
    def get(self, request, org_id):
        me = request.user
        rows = salary.balances(self.organization, user_id=me.pk, approved_only=True)
        sheets = SalarySheet.objects.filter(organization=self.organization, user=me,
                                            status=SheetStatus.APPROVED).select_related("user")[:36]
        pays = SalaryPayment.objects.filter(organization=self.organization, user=me,
                                            status=RecordStatus.VALID).select_related("user")[:100]
        return Response(MySalarySerializer({"balance": rows[0] if rows else None, "sheets": sheets,
                                            "payments": pays}).data)
