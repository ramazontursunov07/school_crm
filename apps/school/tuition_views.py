from datetime import date
from decimal import Decimal, InvalidOperation

from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import generics, status
from rest_framework.exceptions import ValidationError
from rest_framework.generics import get_object_or_404
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.audit.services import log_action
from apps.core.exports import ExportThrottle, csv_response
from apps.organizations import roles

from . import tuition as svc
from .models import SchoolContract, SchoolPayment, TuitionFee
from .tuition_serializers import (
    SchoolBalanceSerializer,
    SchoolContractCreateSerializer,
    SchoolContractSerializer,
    SchoolContractTerminateSerializer,
    SchoolContractUpdateSerializer,
    SchoolFeeInputSerializer,
    SchoolFeeSerializer,
    SchoolFinanceSummarySerializer,
    SchoolPaymentCreateSerializer,
    SchoolPaymentSerializer,
    SchoolPaymentVoidSerializer,
    SchoolStatementSerializer,
)
from .views import SchoolMixin

VIEW, MANAGE, VOID, REPORT = (roles.PAYMENT_VIEW, roles.PAYMENT_MANAGE, roles.PAYMENT_VOID, roles.FINANCE_REPORT)


def _int(params, name):
    v = params.get(name, "")
    return int(v) if v.isdigit() else None


def _date(params, name):
    v = params.get(name)
    if not v:
        return None
    try:
        return date.fromisoformat(v)
    except ValueError:
        raise ValidationError({name: ["Sanani YYYY-MM-DD ko'rinishida kiriting."]})


def _contracts(view):
    """Shartnomalar; filialga biriktirilgan xodim uchun faqat o'z filiali o'quvchilariniki."""
    qs = SchoolContract.objects.filter(organization=view.organization).select_related("student")
    return view.branch_scope(qs, "student__branch_id")


def _payments(view):
    qs = SchoolPayment.objects.filter(organization=view.organization).select_related("student", "contract")
    return view.branch_scope(qs, "student__branch_id")


def _filtered_payments(view, p):
    qs = _payments(view)
    for param, field in (("contract", "contract_id"), ("student", "student_id")):
        if _int(p, param) is not None:
            qs = qs.filter(**{field: _int(p, param)})
    for param in ("status", "method"):
        if p.get(param):
            qs = qs.filter(**{param: p[param]})
    if _date(p, "start"):
        qs = qs.filter(paid_on__gte=_date(p, "start"))
    if _date(p, "end"):
        qs = qs.filter(paid_on__lte=_date(p, "end"))
    return qs


class FeeListView(SchoolMixin, APIView):
    permission_map = {"GET": VIEW, "PUT": roles.SCHOOL_SETTINGS}
    http_method_names = ["get", "put", "head", "options"]

    @extend_schema(parameters=[OpenApiParameter("year", int)], responses=SchoolFeeSerializer(many=True))
    def get(self, request, org_id):
        qs = TuitionFee.objects.filter(organization=self.organization).select_related("level")
        if _int(request.query_params, "year") is not None:
            qs = qs.filter(year_id=_int(request.query_params, "year"))
        return Response(SchoolFeeSerializer(qs, many=True).data)

    @extend_schema(request=SchoolFeeInputSerializer, responses=SchoolFeeSerializer)
    def put(self, request, org_id):
        ser = SchoolFeeInputSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        fee = svc.set_fee(organization=self.organization, user=request.user, request=request, **ser.validated_data)
        return Response(SchoolFeeSerializer(fee).data)


class FeeDetailView(SchoolMixin, APIView):
    permission_map = {"DELETE": roles.SCHOOL_SETTINGS}
    http_method_names = ["delete", "options"]

    @extend_schema(responses={204: None})
    def delete(self, request, org_id, pk):
        fee = get_object_or_404(TuitionFee.objects.filter(organization=self.organization), pk=pk)
        svc.delete_fee(fee=fee, user=request.user, request=request)
        return Response(status=status.HTTP_204_NO_CONTENT)


class ContractListCreateView(SchoolMixin, generics.ListCreateAPIView):
    serializer_class = SchoolContractSerializer
    permission_map = {"GET": VIEW, "POST": MANAGE}

    def get_queryset(self):
        qs = _contracts(self)
        p = self.request.query_params
        for param, field in (("year", "year_id"), ("student", "student_id")):
            if _int(p, param) is not None:
                qs = qs.filter(**{field: _int(p, param)})
        if p.get("status"):
            qs = qs.filter(status=p["status"])
        return qs

    @extend_schema(parameters=[OpenApiParameter("year", int), OpenApiParameter("student", int),
                               OpenApiParameter("status", str)])
    def get(self, request, *args, **kwargs):
        return super().get(request, *args, **kwargs)

    @extend_schema(request=SchoolContractCreateSerializer, responses={201: SchoolContractSerializer})
    def post(self, request, *args, **kwargs):
        ser = SchoolContractCreateSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        self.check_branch_object(ser.validated_data["student"].branch_id)  # boshqa filial o'quvchisiga shartnoma yo'q
        obj = svc.create_contract(organization=self.organization, user=request.user, data=dict(ser.validated_data),
                                  request=request)
        return Response(SchoolContractSerializer(obj).data, status=status.HTTP_201_CREATED)


class ContractDetailView(SchoolMixin, APIView):
    http_method_names = ["get", "patch", "head", "options"]
    permission_map = {"GET": VIEW, "PATCH": MANAGE}

    def _obj(self, pk):
        return get_object_or_404(_contracts(self), pk=pk)

    @extend_schema(responses=SchoolBalanceSerializer)
    def get(self, request, org_id, pk):
        return Response(SchoolBalanceSerializer(svc.contract_balance(self._obj(pk))).data)

    @extend_schema(request=SchoolContractUpdateSerializer, responses=SchoolContractSerializer)
    def patch(self, request, org_id, pk):
        ser = SchoolContractUpdateSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        obj = svc.update_contract(contract=self._obj(pk), user=request.user, data=dict(ser.validated_data),
                                  request=request)
        return Response(SchoolContractSerializer(obj).data)


class ContractTerminateView(SchoolMixin, APIView):
    http_method_names = ["post", "options"]
    permission_map = {"POST": MANAGE}

    @extend_schema(request=SchoolContractTerminateSerializer, responses=SchoolContractSerializer)
    def post(self, request, org_id, pk):
        ser = SchoolContractTerminateSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        obj = svc.terminate_contract(contract=get_object_or_404(_contracts(self), pk=pk),
                                     user=request.user, on=ser.validated_data.get("terminated_on"),
                                     reason=ser.validated_data["reason"], request=request)
        return Response(SchoolContractSerializer(obj).data)


class ContractStatementView(SchoolMixin, APIView):
    permission_map = {"GET": VIEW}

    @extend_schema(responses=SchoolStatementSerializer)
    def get(self, request, org_id, pk):
        obj = get_object_or_404(_contracts(self), pk=pk)
        return Response(SchoolStatementSerializer(svc.statement(obj)).data)


class PaymentListCreateView(SchoolMixin, generics.ListCreateAPIView):
    serializer_class = SchoolPaymentSerializer
    permission_map = {"GET": VIEW, "POST": MANAGE}

    def get_queryset(self):
        return _filtered_payments(self, self.request.query_params)

    @extend_schema(parameters=[OpenApiParameter("contract", int), OpenApiParameter("student", int),
                               OpenApiParameter("status", str), OpenApiParameter("method", str),
                               OpenApiParameter("start", str), OpenApiParameter("end", str)])
    def get(self, request, *args, **kwargs):
        return super().get(request, *args, **kwargs)

    @extend_schema(request=SchoolPaymentCreateSerializer, responses={201: SchoolPaymentSerializer,
                                                                     200: SchoolPaymentSerializer})
    def post(self, request, *args, **kwargs):
        ser = SchoolPaymentCreateSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        self.check_branch_object(ser.validated_data["contract"].student.branch_id)  # boshqa filial shartnomasiga to'lov yo'q
        payment, is_new = svc.create_payment(organization=self.organization, user=request.user, request=request,
                                             **ser.validated_data)
        return Response(SchoolPaymentSerializer(payment).data,
                        status=status.HTTP_201_CREATED if is_new else status.HTTP_200_OK)


class PaymentDetailView(SchoolMixin, APIView):
    permission_map = {"GET": VIEW}
    http_method_names = ["get", "head", "options"]

    @extend_schema(responses=SchoolPaymentSerializer)
    def get(self, request, org_id, pk):
        return Response(SchoolPaymentSerializer(get_object_or_404(_payments(self), pk=pk)).data)


class PaymentVoidView(SchoolMixin, APIView):
    permission_map = {"POST": VOID}
    http_method_names = ["post", "options"]

    @extend_schema(request=SchoolPaymentVoidSerializer, responses=SchoolPaymentSerializer)
    def post(self, request, org_id, pk):
        ser = SchoolPaymentVoidSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        obj = svc.void_payment(payment=get_object_or_404(_payments(self), pk=pk), user=request.user,
                               reason=ser.validated_data["reason"], request=request)
        return Response(SchoolPaymentSerializer(obj).data)


class DebtorsView(SchoolMixin, APIView):
    permission_map = {"GET": VIEW}

    @extend_schema(parameters=[OpenApiParameter("year", int), OpenApiParameter("school_class", int),
                               OpenApiParameter("q", str), OpenApiParameter("min_debt", str),
                               OpenApiParameter("limit", int)], responses=SchoolBalanceSerializer(many=True))
    def get(self, request, org_id):
        p = request.query_params
        min_debt = None
        if p.get("min_debt"):
            try:
                min_debt = Decimal(p["min_debt"])
            except InvalidOperation:
                raise ValidationError({"min_debt": ["Son kiriting."]})
        rows = svc.debtors(self.organization, year=_int(p, "year"), school_class=_int(p, "school_class"),
                           q=p.get("q", "").strip(), min_debt=min_debt, limit=_int(p, "limit"),
                           branch_id=self.forced_branch_id)
        return Response(SchoolBalanceSerializer(rows, many=True).data)


class FinanceSummaryView(SchoolMixin, APIView):
    permission_map = {"GET": REPORT}

    @extend_schema(parameters=[OpenApiParameter("start", str, required=True),
                               OpenApiParameter("end", str, required=True)],
                   responses=SchoolFinanceSummarySerializer)
    def get(self, request, org_id):
        start, end = _date(request.query_params, "start"), _date(request.query_params, "end")
        if not start or not end:
            raise ValidationError({"start": ["`start` va `end` sanalarini kiriting."]})
        if end < start:
            raise ValidationError({"end": ["Tugash sanasi boshlanishidan oldin bo'lmaydi."]})
        return Response(SchoolFinanceSummarySerializer(svc.summary(self.organization, start, end, branch_id=self.forced_branch_id)).data)


# --- CSV eksport -----------------------------------------------------------------


class PaymentExportView(SchoolMixin, APIView):
    """To'lovlar ro'yxati (ro'yxatdagi filtrlar bilan) CSV ko'rinishida."""

    http_method_names = ["get", "head", "options"]
    permission_map = {"GET": VIEW}
    throttle_classes = [ExportThrottle]

    @extend_schema(parameters=[OpenApiParameter("contract", int), OpenApiParameter("student", int),
                               OpenApiParameter("status", str), OpenApiParameter("method", str),
                               OpenApiParameter("start", str), OpenApiParameter("end", str)],
                   responses={(200, "text/csv"): bytes})
    def get(self, request, org_id):
        qs = _filtered_payments(self, request.query_params).order_by("paid_on", "id")
        rows = [[p.paid_on, p.student.full_name, p.contract.number, p.amount, p.get_method_display(),
                 p.get_status_display(), p.note, p.void_reason] for p in qs]
        log_action(action="export.school_payments", organization=self.organization, actor=request.user,
                   metadata={"rows": len(rows)}, request=request)
        return csv_response("maktab-tolovlar.csv", ["Sana", "O'quvchi", "Shartnoma", "Summa", "Usul", "Holat",
                                                    "Izoh", "Bekor qilish sababi"], rows)


class DebtorsExportView(SchoolMixin, APIView):
    http_method_names = ["get", "head", "options"]
    permission_map = {"GET": VIEW}
    throttle_classes = [ExportThrottle]

    @extend_schema(parameters=[OpenApiParameter("year", int), OpenApiParameter("school_class", int),
                               OpenApiParameter("q", str), OpenApiParameter("min_debt", str)],
                   responses={(200, "text/csv"): bytes})
    def get(self, request, org_id):
        p = request.query_params
        min_debt = None
        if p.get("min_debt"):
            try:
                min_debt = Decimal(p["min_debt"])
            except InvalidOperation:
                raise ValidationError({"min_debt": ["Son kiriting."]})
        data = svc.debtors(self.organization, year=_int(p, "year"), school_class=_int(p, "school_class"),
                           q=p.get("q", "").strip(), min_debt=min_debt, branch_id=self.forced_branch_id)
        rows = [[r["student_name"], r["school_class_name"], r["number"], r["payer_name"], r["payer_phone"],
                 r["months"], r["charged"], r["paid"], r["debt"]] for r in data]
        log_action(action="export.school_debtors", organization=self.organization, actor=request.user,
                   metadata={"rows": len(rows)}, request=request)
        return csv_response("maktab-qarzdorlar.csv", ["O'quvchi", "Sinf", "Shartnoma", "To'lovchi", "Telefon", "Oylar",
                                                      "Hisoblangan", "To'langan", "Qarz"], rows)
