from datetime import date, timedelta

from django.contrib.auth import get_user_model
from django.utils import timezone
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import status
from rest_framework.exceptions import NotFound, PermissionDenied, ValidationError
from rest_framework.generics import get_object_or_404
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.throttling import SimpleRateThrottle
from rest_framework.views import APIView

from apps.organizations import roles

from . import homework_exams as hw_svc
from . import journal as journal_svc
from . import portal as svc
from . import timetable as tt_svc
from . import tuition as tuition_svc
from .homework_serializers import SchoolStudentHomeworkItemSerializer
from .homework_views import _homework
from .journal_serializers import StudentReportSerializer
from .models import (
    AcademicYear,
    ClassEnrollment,
    SchoolAccessCode,
    SchoolAccountLink,
    SchoolAttendance,
    SchoolContract,
    SchoolStudent,
    Term,
)
from .portal_serializers import (
    SchoolAccessCodeCreateSerializer,
    SchoolAccessCodeSerializer,
    SchoolAccessLinkSerializer,
    SchoolAccessOverviewSerializer,
    SchoolClaimSerializer,
    SchoolMyAttendanceSerializer,
    SchoolMyStudentSerializer,
)
from .timetable_serializers import ScheduleDaySerializer
from .tuition_serializers import SchoolStatementSerializer
from .views import SchoolMixin

User = get_user_model()
MANAGE = roles.SCHOOL_MANAGE


def _int(params, name):
    v = params.get(name, "")
    return int(v) if v.isdigit() else None


def _date(params, name, default):
    v = params.get(name)
    if not v:
        return default
    try:
        return date.fromisoformat(v)
    except ValueError:
        raise ValidationError({name: ["Sanani YYYY-MM-DD ko'rinishida kiriting."]})


# --- Maktab xodimi: kodlar va bog'lanishlar ------------------------------------------------------


class AccessView(SchoolMixin, APIView):
    http_method_names = ["get", "post", "head", "options"]
    permission_map = {"GET": MANAGE, "POST": MANAGE}

    def _student(self, pk):
        return get_object_or_404(SchoolStudent.objects.filter(organization=self.organization), pk=pk)

    @extend_schema(responses=SchoolAccessOverviewSerializer)
    def get(self, request, org_id, pk):
        student = self._student(pk)
        data = {"links": svc.active_links(student), "codes": svc._active_codes(student)}
        return Response(SchoolAccessOverviewSerializer(data).data)

    @extend_schema(request=SchoolAccessCodeCreateSerializer, responses={201: SchoolAccessCodeSerializer})
    def post(self, request, org_id, pk):
        ser = SchoolAccessCodeCreateSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        obj, code = svc.issue_code(student=self._student(pk), user=request.user, kind=ser.validated_data["kind"],
                                   request=request)
        data = SchoolAccessCodeSerializer(obj).data
        data["code"] = code
        return Response(data, status=status.HTTP_201_CREATED)


class AccessLinkDetailView(SchoolMixin, APIView):
    http_method_names = ["delete", "options"]
    permission_map = {"DELETE": MANAGE}

    @extend_schema(responses={204: None})
    def delete(self, request, org_id, pk, link_id):
        link = get_object_or_404(SchoolAccountLink.objects.filter(
            organization=self.organization, student_id=pk, revoked_at__isnull=True), pk=link_id)
        svc.revoke_link(link=link, user=request.user, request=request)
        return Response(status=status.HTTP_204_NO_CONTENT)


class AccessCodeDetailView(SchoolMixin, APIView):
    http_method_names = ["delete", "options"]
    permission_map = {"DELETE": MANAGE}

    @extend_schema(responses={204: None})
    def delete(self, request, org_id, pk, code_id):
        code = get_object_or_404(SchoolAccessCode.objects.filter(organization=self.organization, student_id=pk),
                                 pk=code_id)
        svc.cancel_code(code=code, user=request.user, request=request)
        return Response(status=status.HTTP_204_NO_CONTENT)


# --- Ota-ona / o'quvchi (o'z akkaunti) -----------------------------------------------------------


class ClaimThrottle(SimpleRateThrottle):
    scope = "school_claim"

    def get_cache_key(self, request, view):
        if not request.user or not request.user.is_authenticated:
            return None
        return self.cache_format % {"scope": self.scope, "ident": request.user.pk}


def _current_class(student):
    e = (ClassEnrollment.objects.filter(student=student, status="active").select_related("school_class__level")
         .order_by("-joined_on", "-id").first())
    return e.school_class if e else None


def _item(student, kind):
    klass = _current_class(student)
    return {"id": student.pk, "name": student.full_name, "organization": student.organization_id,
            "organization_name": student.organization.name, "status": student.status,
            "school_class": klass.pk if klass else None, "class_name": klass.name if klass else None,
            "access": kind, "can_see_tuition": kind != "student"}


class ClaimView(APIView):
    permission_classes = [IsAuthenticated]
    throttle_classes = [ClaimThrottle]

    @extend_schema(request=SchoolClaimSerializer, responses={201: SchoolMyStudentSerializer})
    def post(self, request):
        ser = SchoolClaimSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        link = svc.claim(user=request.user, code=ser.validated_data["code"], request=request)
        return Response(SchoolMyStudentSerializer(_item(link.student, link.kind)).data,
                        status=status.HTTP_201_CREATED)


class MyStudentsView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(responses=SchoolMyStudentSerializer(many=True))
    def get(self, request):
        return Response(SchoolMyStudentSerializer([_item(s, k) for s, k in svc.accessible(request.user)],
                                                  many=True).data)


class MyStudentMixin(APIView):
    permission_classes = [IsAuthenticated]

    def access(self, pk):
        found = svc.access_for(self.request.user, int(pk))
        if found is None:
            raise NotFound("O'quvchi topilmadi.")
        return found

    def year(self, student):
        years = AcademicYear.objects.filter(organization=student.organization)
        y = _int(self.request.query_params, "year")
        return get_object_or_404(years, pk=y) if y else years.filter(is_current=True).first()


class MyStudentDetailView(MyStudentMixin):
    @extend_schema(responses=SchoolMyStudentSerializer)
    def get(self, request, pk):
        student, kind = self.access(pk)
        return Response(SchoolMyStudentSerializer(_item(student, kind)).data)


class MyReportView(MyStudentMixin):
    @extend_schema(parameters=[OpenApiParameter("year", int), OpenApiParameter("term", int)],
                   responses=StudentReportSerializer)
    def get(self, request, pk):
        student, _ = self.access(pk)
        year = self.year(student)
        if year is None:
            return Response({"school_class": None, "class_name": None, "subjects": [],
                             "attendance": {"present": 0, "absent": 0, "late": 0, "excused": 0}})
        term = None
        if _int(request.query_params, "term"):
            term = get_object_or_404(Term.objects.filter(year=year), pk=_int(request.query_params, "term"))
        rep = journal_svc.student_report(organization=student.organization, student=student, year=year, term=term)
        c = rep["school_class"]
        return Response(StudentReportSerializer({**rep, "school_class": c.pk if c else None,
                                                 "class_name": c.name if c else None}).data)


class MyHomeworkView(MyStudentMixin):
    @extend_schema(parameters=[OpenApiParameter("year", int), OpenApiParameter("status", str)],
                   responses=SchoolStudentHomeworkItemSerializer(many=True))
    def get(self, request, pk):
        student, _ = self.access(pk)
        year = self.year(student)
        if year is None:
            return Response([])
        items = hw_svc.student_homework(student=student, year=year, status=request.query_params.get("status"))
        data = [{"homework": _homework(student.organization).get(pk=i["homework"].pk), "status": i["status"],
                 "note": i["note"], "grade": i["grade"].value if i["grade"] else None} for i in items]
        return Response(SchoolStudentHomeworkItemSerializer(data, many=True).data)


class MyAttendanceView(MyStudentMixin):
    @extend_schema(parameters=[OpenApiParameter("from", str), OpenApiParameter("to", str)],
                   responses=SchoolMyAttendanceSerializer(many=True))
    def get(self, request, pk):
        student, _ = self.access(pk)
        p = request.query_params
        end = _date(p, "to", timezone.localdate())
        start = _date(p, "from", end - timedelta(days=30))
        if end < start or (end - start).days > 366:
            raise ValidationError({"to": ["Oraliq noto'g'ri yoki 366 kundan uzun."]})
        rows = (SchoolAttendance.objects.filter(student=student, lesson__date__gte=start, lesson__date__lte=end)
                .exclude(lesson__status="cancelled").select_related("lesson__assignment__subject", "lesson__period")
                .order_by("-lesson__date", "lesson__period__number"))
        data = [{"date": a.lesson.date, "subject_name": a.lesson.assignment.subject.name,
                 "period_number": a.lesson.period.number, "status": a.status, "note": a.note} for a in rows]
        return Response(SchoolMyAttendanceSerializer(data, many=True).data)


class MyScheduleView(MyStudentMixin):
    @extend_schema(parameters=[OpenApiParameter("from", str), OpenApiParameter("to", str)],
                   responses=ScheduleDaySerializer(many=True))
    def get(self, request, pk):
        student, _ = self.access(pk)
        klass = _current_class(student)
        if klass is None:
            return Response([])
        p = request.query_params
        start = _date(p, "from", timezone.localdate())
        end = _date(p, "to", start + timedelta(days=6))
        days = tt_svc.schedule_range(organization=student.organization, start=start, end=end, school_class=klass)
        return Response(ScheduleDaySerializer(days, many=True).data)


class MyTuitionView(MyStudentMixin):
    """O'qish haqi: faqat ota-ona (to'g'ridan-to'g'ri yoki oila orqali); o'quvchining o'ziga ko'rsatilmaydi."""

    @extend_schema(parameters=[OpenApiParameter("year", int)], responses=SchoolStatementSerializer(many=True))
    def get(self, request, pk):
        student, kind = self.access(pk)
        if kind == "student":
            raise PermissionDenied("To'lov ma'lumoti faqat ota-onaga ko'rsatiladi.", code="no_tuition_access")
        qs = SchoolContract.objects.filter(student=student).select_related("student")
        if _int(request.query_params, "year"):
            qs = qs.filter(year_id=_int(request.query_params, "year"))
        return Response(SchoolStatementSerializer([tuition_svc.statement(c) for c in qs], many=True).data)
