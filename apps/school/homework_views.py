from datetime import date

from django.db.models import Count
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import generics, status
from rest_framework.exceptions import ValidationError
from rest_framework.generics import get_object_or_404
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.organizations import roles

from . import homework_exams as svc
from .homework_serializers import (
    ExamCreateSerializer,
    ExamResultItemSerializer,
    ExamResultsSerializer,
    ExamSerializer,
    ExamUpdateSerializer,
    SchoolHomeworkCreateSerializer,
    SchoolHomeworkMarkSerializer,
    SchoolHomeworkResultItemSerializer,
    SchoolHomeworkSerializer,
    SchoolHomeworkUpdateSerializer,
    SchoolStudentHomeworkItemSerializer,
)
from .models import AcademicYear, SchoolExam, SchoolHomework, SchoolStudent
from .views import SchoolMixin

JOURNAL = roles.SCHOOL_JOURNAL
READ = roles.SCHOOL_VIEW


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


def _homework(org):
    return SchoolHomework.objects.filter(organization=org).select_related(
        "school_class__level", "assignment__subject").annotate(checked=Count("results"))


def _exams(org):
    return SchoolExam.objects.filter(organization=org).select_related(
        "school_class__level", "assignment__subject", "period", "classroom").annotate(results_count=Count("results"))


class HomeworkMixin(SchoolMixin):
    """Uy vazifasi va imtihon view'lari uchun filial chegarasi (10-bosqich, 2-qadam, 3-qism)."""

    def homework(self):
        return self.teacher_scope(self.branch_scope(_homework(self.organization), "school_class__branch_id"),
                                  "assignment__teacher_id")

    def exams(self):
        return self.teacher_scope(self.branch_scope(_exams(self.organization), "school_class__branch_id"),
                                  "assignment__teacher_id")

    def students(self):
        return self.teacher_students(self.branch_scope(SchoolStudent.objects.filter(organization=self.organization)))


class HomeworkListCreateView(HomeworkMixin, generics.ListCreateAPIView):
    serializer_class = SchoolHomeworkSerializer
    permission_map = {"GET": READ, "POST": JOURNAL}

    def get_queryset(self):
        qs = self.homework()
        p = self.request.query_params
        for param, field in (("school_class", "school_class_id"), ("assignment", "assignment_id"),
                             ("year", "year_id")):
            if _int(p, param) is not None:
                qs = qs.filter(**{field: _int(p, param)})
        if _date(p, "due_from"):
            qs = qs.filter(due_date__gte=_date(p, "due_from"))
        if _date(p, "due_to"):
            qs = qs.filter(due_date__lte=_date(p, "due_to"))
        return qs

    @extend_schema(parameters=[OpenApiParameter("school_class", int), OpenApiParameter("assignment", int),
                               OpenApiParameter("year", int), OpenApiParameter("due_from", str),
                               OpenApiParameter("due_to", str)])
    def get(self, request, *args, **kwargs):
        return super().get(request, *args, **kwargs)

    @extend_schema(request=SchoolHomeworkCreateSerializer, responses={201: SchoolHomeworkSerializer})
    def post(self, request, *args, **kwargs):
        ser = SchoolHomeworkCreateSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        self.check_class_branch(ser.validated_data["assignment"].school_class)
        obj = svc.create_homework(organization=self.organization, user=request.user, role=self.membership.role,
                                  request=request, **ser.validated_data)
        return Response(SchoolHomeworkSerializer(self.homework().get(pk=obj.pk)).data,
                        status=status.HTTP_201_CREATED)


class HomeworkDetailView(HomeworkMixin, APIView):
    http_method_names = ["get", "patch", "delete", "head", "options"]
    permission_map = {"GET": READ, "PATCH": JOURNAL, "DELETE": JOURNAL}

    def _obj(self, pk):
        return get_object_or_404(self.homework(), pk=pk)

    @extend_schema(responses=SchoolHomeworkSerializer)
    def get(self, request, org_id, pk):
        return Response(SchoolHomeworkSerializer(self._obj(pk)).data)

    @extend_schema(request=SchoolHomeworkUpdateSerializer, responses=SchoolHomeworkSerializer)
    def patch(self, request, org_id, pk):
        obj = self._obj(pk)
        ser = SchoolHomeworkUpdateSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        svc.update_homework(homework=obj, user=request.user, role=self.membership.role,
                            data=dict(ser.validated_data), request=request)
        return Response(SchoolHomeworkSerializer(self._obj(pk)).data)

    @extend_schema(responses={204: None})
    def delete(self, request, org_id, pk):
        svc.delete_homework(homework=self._obj(pk), user=request.user, role=self.membership.role, request=request)
        return Response(status=status.HTTP_204_NO_CONTENT)


def _hw_items(pairs):
    return [{"student": s.pk, "student_name": s.full_name, "status": r.status if r else "pending",
             "note": r.note if r else "", "grade": r.grade.value if r and r.grade else None} for s, r in pairs]


class HomeworkResultsView(HomeworkMixin, APIView):
    http_method_names = ["get", "put", "options"]
    permission_map = {"GET": READ, "PUT": JOURNAL}

    @extend_schema(responses=SchoolHomeworkResultItemSerializer(many=True))
    def get(self, request, org_id, pk):
        hw = get_object_or_404(self.homework(), pk=pk)
        res = {r.student_id: r for r in hw.results.select_related("grade")}
        pairs = [(s, res.get(s.pk)) for s in svc.homework_roster(hw)]
        return Response(SchoolHomeworkResultItemSerializer(_hw_items(pairs), many=True).data)

    @extend_schema(request=SchoolHomeworkMarkSerializer, responses=SchoolHomeworkResultItemSerializer(many=True))
    def put(self, request, org_id, pk):
        hw = get_object_or_404(self.homework(), pk=pk)
        ser = SchoolHomeworkMarkSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        d = ser.validated_data
        pairs = svc.mark_homework(homework=hw, user=request.user, role=self.membership.role,
                                  records=d.get("records", []), default_status=d.get("default_status"),
                                  request=request)
        return Response(SchoolHomeworkResultItemSerializer(_hw_items(pairs), many=True).data)


class StudentHomeworkView(HomeworkMixin, APIView):
    http_method_names = ["get", "head", "options"]
    permission_map = {"GET": READ}

    @extend_schema(parameters=[OpenApiParameter("year", int), OpenApiParameter("status", str)],
                   responses=SchoolStudentHomeworkItemSerializer(many=True))
    def get(self, request, org_id, pk):
        org = self.organization
        student = get_object_or_404(self.students(), pk=pk)
        years = AcademicYear.objects.filter(organization=org)
        p = request.query_params
        year = get_object_or_404(years, pk=_int(p, "year")) if _int(p, "year") else years.filter(
            is_current=True).first()
        if year is None:
            return Response([])
        items = svc.student_homework(student=student, year=year, status=p.get("status"))
        data = [{"homework": _homework(org).get(pk=i["homework"].pk), "status": i["status"], "note": i["note"],
                 "grade": i["grade"].value if i["grade"] else None} for i in items]
        return Response(SchoolStudentHomeworkItemSerializer(data, many=True).data)


class ExamListCreateView(HomeworkMixin, generics.ListCreateAPIView):
    serializer_class = ExamSerializer
    permission_map = {"GET": READ, "POST": JOURNAL}

    def get_queryset(self):
        qs = self.exams()
        p = self.request.query_params
        for param, field in (("school_class", "school_class_id"), ("assignment", "assignment_id"),
                             ("year", "year_id")):
            if _int(p, param) is not None:
                qs = qs.filter(**{field: _int(p, param)})
        if p.get("kind"):
            qs = qs.filter(kind=p["kind"])
        if _date(p, "from"):
            qs = qs.filter(date__gte=_date(p, "from"))
        if _date(p, "to"):
            qs = qs.filter(date__lte=_date(p, "to"))
        return qs

    @extend_schema(parameters=[OpenApiParameter("school_class", int), OpenApiParameter("assignment", int),
                               OpenApiParameter("year", int), OpenApiParameter("kind", str),
                               OpenApiParameter("from", str), OpenApiParameter("to", str)])
    def get(self, request, *args, **kwargs):
        return super().get(request, *args, **kwargs)

    @extend_schema(request=ExamCreateSerializer, responses={201: ExamSerializer})
    def post(self, request, *args, **kwargs):
        ser = ExamCreateSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        self.check_class_branch(ser.validated_data["assignment"].school_class)
        if ser.validated_data.get("classroom") is not None:  # filialsiz xona ruxsat etiladi
            self.check_branch_object(ser.validated_data["classroom"].branch_id, allow_null=True)
        obj = svc.create_exam(organization=self.organization, user=request.user, role=self.membership.role,
                              request=request, **ser.validated_data)
        return Response(ExamSerializer(self.exams().get(pk=obj.pk)).data, status=status.HTTP_201_CREATED)


class ExamDetailView(HomeworkMixin, APIView):
    http_method_names = ["get", "patch", "delete", "head", "options"]
    permission_map = {"GET": READ, "PATCH": JOURNAL, "DELETE": JOURNAL}

    def _obj(self, pk):
        return get_object_or_404(self.exams(), pk=pk)

    @extend_schema(responses=ExamSerializer)
    def get(self, request, org_id, pk):
        return Response(ExamSerializer(self._obj(pk)).data)

    @extend_schema(request=ExamUpdateSerializer, responses=ExamSerializer)
    def patch(self, request, org_id, pk):
        obj = self._obj(pk)
        ser = ExamUpdateSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        if ser.validated_data.get("classroom") is not None:  # filialsiz xona ruxsat etiladi
            self.check_branch_object(ser.validated_data["classroom"].branch_id, allow_null=True)
        svc.update_exam(exam=obj, user=request.user, role=self.membership.role, data=dict(ser.validated_data),
                        request=request)
        return Response(ExamSerializer(self._obj(pk)).data)

    @extend_schema(responses={204: None})
    def delete(self, request, org_id, pk):
        svc.delete_exam(exam=self._obj(pk), user=request.user, role=self.membership.role, request=request)
        return Response(status=status.HTTP_204_NO_CONTENT)


def _exam_items(pairs):
    return [{"student": s.pk, "student_name": s.full_name, "status": r.status if r else None,
             "grade": r.grade.value if r and r.grade else None, "label": r.grade.label if r and r.grade else "",
             "comment": r.comment if r else ""} for s, r in pairs]


class ExamResultsView(HomeworkMixin, APIView):
    http_method_names = ["get", "put", "options"]
    permission_map = {"GET": READ, "PUT": JOURNAL}

    @extend_schema(responses=ExamResultItemSerializer(many=True))
    def get(self, request, org_id, pk):
        ex = get_object_or_404(self.exams(), pk=pk)
        res = {r.student_id: r for r in ex.results.select_related("grade")}
        pairs = [(s, res.get(s.pk)) for s in svc.exam_roster(ex)]
        return Response(ExamResultItemSerializer(_exam_items(pairs), many=True).data)

    @extend_schema(request=ExamResultsSerializer, responses=ExamResultItemSerializer(many=True))
    def put(self, request, org_id, pk):
        ex = get_object_or_404(self.exams(), pk=pk)
        ser = ExamResultsSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        pairs = svc.record_exam_results(exam=ex, user=request.user, role=self.membership.role,
                                        records=ser.validated_data["records"], request=request)
        return Response(ExamResultItemSerializer(_exam_items(pairs), many=True).data)
    