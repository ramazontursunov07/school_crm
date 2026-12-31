from datetime import date, timedelta

from django.db.models import Count, Q
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import generics, status
from rest_framework.exceptions import ValidationError
from rest_framework.generics import get_object_or_404
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.organizations import roles

from . import journal as svc
from .journal_serializers import (
    SchoolAttendanceChangeSerializer,
    SchoolAttendanceMarkSerializer,
    AttendanceSummarySerializer,
    CreatedCountSerializer,
    GradeCreateSerializer,
    GradeSerializer,
    GradeUpdateSerializer,
    JournalSerializer,
    SchoolLessonCreateSerializer,
    SchoolLessonGenerateSerializer,
    SchoolLessonSerializer,
    SchoolGradeChangeSerializer,
    SchoolLessonUpdateSerializer,
    SchoolRosterItemSerializer,
    StudentReportSerializer,
)
from .models import (
    AcademicYear,
    SchoolAttendanceChange,
    SchoolClass,
    SchoolGrade,
    SchoolGradeChange,
    SchoolLesson,
    SchoolStudent,
    TeachingAssignment,
    Term,
)
from .views import SchoolMixin

READ = {"GET": roles.SCHOOL_VIEW}


def _int(params, name):
    v = params.get(name, "")
    return int(v) if v.isdigit() else None


def _date(params, name, default=None):
    v = params.get(name)
    if not v:
        return default
    try:
        return date.fromisoformat(v)
    except ValueError:
        raise ValidationError({name: ["Sanani YYYY-MM-DD ko'rinishida kiriting."]})


def _lessons(org):
    return SchoolLesson.objects.filter(organization=org).select_related(
        "school_class__level", "assignment__subject", "period", "classroom", "teacher").annotate(
        attendance_marked=Count("attendance")).order_by("date", "period__number", "id")


def _grades(org):
    return SchoolGrade.objects.filter(organization=org).select_related(
        "student", "assignment__subject", "graded_by")


class JournalMixin(SchoolMixin):
    """Jurnal view'lari uchun filial chegarasi (10-bosqich, 2-qadam, 2-qism)."""

    def lessons(self):
        qs = self.branch_scope(_lessons(self.organization), "school_class__branch_id")
        if self.is_teacher:
            uid = self.request.user.pk
            qs = qs.filter(Q(teacher_id=uid) | Q(assignment__teacher_id=uid))
        return qs

    def grades(self):
        return self.teacher_scope(
            self.branch_scope(_grades(self.organization), "assignment__school_class__branch_id"),
            "assignment__teacher_id")

    def classes(self):
        qs = self.branch_scope(SchoolClass.objects.filter(organization=self.organization))
        ids = self.teacher_class_ids()
        return qs if ids is None else qs.filter(pk__in=ids)

    def assignments(self):
        return self.teacher_scope(
            self.branch_scope(TeachingAssignment.objects.filter(organization=self.organization),
                              "school_class__branch_id"), "teacher_id")

    def students(self):
        return self.teacher_students(self.branch_scope(SchoolStudent.objects.filter(organization=self.organization)))


class LessonListCreateView(JournalMixin, generics.ListCreateAPIView):
    serializer_class = SchoolLessonSerializer
    permission_map = {"GET": roles.SCHOOL_VIEW, "POST": roles.SCHOOL_MANAGE}

    def get_queryset(self):
        qs = self.lessons()
        p = self.request.query_params
        for param, field in (("school_class", "school_class_id"), ("assignment", "assignment_id"),
                             ("teacher", "teacher_id"), ("year", "year_id")):
            if _int(p, param) is not None:
                qs = qs.filter(**{field: _int(p, param)})
        if p.get("status"):
            qs = qs.filter(status=p["status"])
        if p.get("from"):
            qs = qs.filter(date__gte=_date(p, "from"))
        if p.get("to"):
            qs = qs.filter(date__lte=_date(p, "to"))
        return qs

    @extend_schema(parameters=[OpenApiParameter("school_class", int), OpenApiParameter("assignment", int),
                               OpenApiParameter("teacher", int), OpenApiParameter("year", int),
                               OpenApiParameter("status", str), OpenApiParameter("from", str),
                               OpenApiParameter("to", str)])
    def get(self, request, *args, **kwargs):
        return super().get(request, *args, **kwargs)

    @extend_schema(request=SchoolLessonCreateSerializer, responses={201: SchoolLessonSerializer})
    def post(self, request, *args, **kwargs):
        ser = SchoolLessonCreateSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        d = ser.validated_data
        self.check_class_branch(d["assignment"].school_class)
        obj = svc.create_lesson(organization=self.organization, user=request.user, assignment=d["assignment"],
                                date=d["date"], period=d["period"], topic=d["topic"],
                                classroom=d.get("classroom"), request=request)
        return Response(SchoolLessonSerializer(self.lessons().get(pk=obj.pk)).data,
                        status=status.HTTP_201_CREATED)


class LessonGenerateView(JournalMixin, APIView):
    http_method_names = ["post", "options"]
    permission_map = {"POST": roles.SCHOOL_MANAGE}

    @extend_schema(request=SchoolLessonGenerateSerializer, responses={201: CreatedCountSerializer})
    def post(self, request, org_id):
        ser = SchoolLessonGenerateSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        d = ser.validated_data
        klass = get_object_or_404(self.classes(), pk=d["school_class"]) if d.get("school_class") else None
        n = svc.generate_lessons(organization=self.organization, user=request.user, start=d["from_date"],
                                 end=d["to_date"], school_class=klass, branch_id=self.forced_branch_id,
                                 request=request)
        return Response({"created": n}, status=status.HTTP_201_CREATED)


class LessonDetailView(JournalMixin, APIView):
    http_method_names = ["get", "patch", "delete", "head", "options"]
    permission_map = {"GET": roles.SCHOOL_VIEW, "PATCH": roles.SCHOOL_JOURNAL, "DELETE": roles.SCHOOL_MANAGE}

    def _obj(self, pk):
        return get_object_or_404(self.lessons(), pk=pk)

    @extend_schema(responses=SchoolLessonSerializer)
    def get(self, request, org_id, pk):
        return Response(SchoolLessonSerializer(self._obj(pk)).data)

    @extend_schema(request=SchoolLessonUpdateSerializer, responses=SchoolLessonSerializer)
    def patch(self, request, org_id, pk):
        obj = self._obj(pk)
        ser = SchoolLessonUpdateSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        svc.update_lesson(lesson=obj, user=request.user, role=self.membership.role, data=dict(ser.validated_data),
                          request=request)
        return Response(SchoolLessonSerializer(self._obj(pk)).data)

    @extend_schema(responses={204: None})
    def delete(self, request, org_id, pk):
        svc.delete_lesson(lesson=self._obj(pk), user=request.user, request=request)
        return Response(status=status.HTTP_204_NO_CONTENT)


class LessonAttendanceView(JournalMixin, APIView):
    http_method_names = ["get", "put", "options"]
    permission_map = {"GET": roles.SCHOOL_VIEW, "PUT": roles.SCHOOL_JOURNAL}

    def _lesson(self, pk):
        return get_object_or_404(self.lessons().select_related("school_class"), pk=pk)

    @staticmethod
    def _items(pairs):
        return [{"student": s.pk, "student_name": s.full_name, "status": a.status if a else None,
                 "note": a.note if a else ""} for s, a in pairs]

    @extend_schema(responses=SchoolRosterItemSerializer(many=True))
    def get(self, request, org_id, pk):
        lesson = self._lesson(pk)
        marked = {a.student_id: a for a in lesson.attendance.all()}
        pairs = [(s, marked.get(s.pk)) for s in svc.roster(lesson)]
        return Response(SchoolRosterItemSerializer(self._items(pairs), many=True).data)

    @extend_schema(request=SchoolAttendanceMarkSerializer, responses=SchoolRosterItemSerializer(many=True))
    def put(self, request, org_id, pk):
        lesson = self._lesson(pk)
        ser = SchoolAttendanceMarkSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        d = ser.validated_data
        pairs = svc.mark_attendance(lesson=lesson, user=request.user, role=self.membership.role,
                                    records=d.get("records", []), default_status=d.get("default_status"),
                                    request=request)
        return Response(SchoolRosterItemSerializer(self._items(pairs), many=True).data)


class LessonAttendanceHistoryView(JournalMixin, APIView):
    """Davomat o'zgarishlari tarixi (kim, qachon, nimadan nimaga)."""

    http_method_names = ["get", "head", "options"]
    permission_map = {"GET": roles.SCHOOL_VIEW}

    @extend_schema(parameters=[OpenApiParameter("student", int)],
                   responses=SchoolAttendanceChangeSerializer(many=True))
    def get(self, request, org_id, pk):
        lesson = get_object_or_404(self.lessons(), pk=pk)
        qs = SchoolAttendanceChange.objects.filter(lesson=lesson).select_related("student", "changed_by")
        sid = request.query_params.get("student", "")
        if sid.isdigit():
            qs = qs.filter(student_id=int(sid))
        return Response(SchoolAttendanceChangeSerializer(qs, many=True).data)


class GradeHistoryView(JournalMixin, APIView):
    """Baholar tarixi (o'chirilgan baholar ham). Filial va o'qituvchi chegarasi baholar bilan bir xil."""

    http_method_names = ["get", "head", "options"]
    permission_map = READ

    @extend_schema(parameters=[OpenApiParameter("student", int), OpenApiParameter("assignment", int),
                               OpenApiParameter("grade", int)],
                   responses=SchoolGradeChangeSerializer(many=True))
    def get(self, request, org_id):
        qs = SchoolGradeChange.objects.filter(organization=self.organization).select_related(
            "student", "assignment__subject", "changed_by")
        qs = self.teacher_scope(self.branch_scope(qs, "assignment__school_class__branch_id"),
                                "assignment__teacher_id")
        p = request.query_params
        for name, field in (("student", "student_id"), ("assignment", "assignment_id"), ("grade", "grade_id")):
            if _int(p, name) is not None:
                qs = qs.filter(**{field: _int(p, name)})
        return Response(SchoolGradeChangeSerializer(qs[:500], many=True).data)


class AttendanceSummaryView(JournalMixin, APIView):
    http_method_names = ["get", "head", "options"]
    permission_map = READ

    @extend_schema(parameters=[OpenApiParameter("school_class", int, required=True), OpenApiParameter("from", str),
                               OpenApiParameter("to", str)], responses=AttendanceSummarySerializer(many=True))
    def get(self, request, org_id):
        p = request.query_params
        if _int(p, "school_class") is None:
            raise ValidationError({"school_class": ["Sinfni tanlang."]})
        klass = get_object_or_404(self.classes(), pk=_int(p, "school_class"))
        end = _date(p, "to", svc.today())
        start = _date(p, "from", end - timedelta(days=29))
        rows = svc.attendance_summary(organization=self.organization, school_class=klass, start=start, end=end)
        return Response(AttendanceSummarySerializer(rows, many=True).data)


class GradeListCreateView(JournalMixin, generics.ListCreateAPIView):
    serializer_class = GradeSerializer
    permission_map = {"GET": roles.SCHOOL_VIEW, "POST": roles.SCHOOL_JOURNAL}

    def get_queryset(self):
        qs = self.grades()
        p = self.request.query_params
        for param, field in (("student", "student_id"), ("assignment", "assignment_id"),
                             ("school_class", "assignment__school_class_id"), ("term", "term_id"),
                             ("year", "year_id")):
            if _int(p, param) is not None:
                qs = qs.filter(**{field: _int(p, param)})
        if p.get("kind"):
            qs = qs.filter(kind=p["kind"])
        if p.get("from"):
            qs = qs.filter(date__gte=_date(p, "from"))
        if p.get("to"):
            qs = qs.filter(date__lte=_date(p, "to"))
        return qs

    @extend_schema(parameters=[OpenApiParameter("student", int), OpenApiParameter("assignment", int),
                               OpenApiParameter("school_class", int), OpenApiParameter("term", int),
                               OpenApiParameter("year", int), OpenApiParameter("kind", str),
                               OpenApiParameter("from", str), OpenApiParameter("to", str)])
    def get(self, request, *args, **kwargs):
        return super().get(request, *args, **kwargs)

    @extend_schema(request=GradeCreateSerializer, responses={201: GradeSerializer})
    def post(self, request, *args, **kwargs):
        ser = GradeCreateSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        d = ser.validated_data
        self.check_class_branch(d["assignment"].school_class)
        self.check_branch_object(d["student"].branch_id)
        obj = svc.add_grade(organization=self.organization, user=request.user, role=self.membership.role,
                            assignment=d["assignment"], student=d["student"], kind=d["kind"], date=d["date"],
                            value=d.get("value"), letter=d.get("letter"), term=d.get("term"),
                            lesson=d.get("lesson"), comment=d["comment"], request=request)
        return Response(GradeSerializer(self.grades().get(pk=obj.pk)).data,
                        status=status.HTTP_201_CREATED)


class GradeDetailView(JournalMixin, APIView):
    http_method_names = ["get", "patch", "delete", "head", "options"]
    permission_map = {"GET": roles.SCHOOL_VIEW, "PATCH": roles.SCHOOL_JOURNAL, "DELETE": roles.SCHOOL_JOURNAL}

    def _obj(self, pk):
        return get_object_or_404(self.grades(), pk=pk)

    @extend_schema(responses=GradeSerializer)
    def get(self, request, org_id, pk):
        return Response(GradeSerializer(self._obj(pk)).data)

    @extend_schema(request=GradeUpdateSerializer, responses=GradeSerializer)
    def patch(self, request, org_id, pk):
        obj = self._obj(pk)
        ser = GradeUpdateSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        d = ser.validated_data
        svc.update_grade(grade=obj, user=request.user, role=self.membership.role, value=d.get("value"),
                         letter=d.get("letter"), comment=d.get("comment"), request=request)
        return Response(GradeSerializer(self._obj(pk)).data)

    @extend_schema(responses={204: None})
    def delete(self, request, org_id, pk):
        svc.delete_grade(grade=self._obj(pk), user=request.user, role=self.membership.role, request=request)
        return Response(status=status.HTTP_204_NO_CONTENT)


class JournalView(JournalMixin, APIView):
    """Fan jurnali: bitta biriktirish (sinf + fan) bo'yicha darslar, davomat va baholar jadvali."""

    http_method_names = ["get", "head", "options"]
    permission_map = READ

    @extend_schema(parameters=[OpenApiParameter("assignment", int, required=True), OpenApiParameter("term", int),
                               OpenApiParameter("from", str), OpenApiParameter("to", str)],
                   responses=JournalSerializer)
    def get(self, request, org_id):
        p = request.query_params
        if _int(p, "assignment") is None:
            raise ValidationError({"assignment": ["Fan biriktirilishini tanlang."]})
        a = get_object_or_404(self.assignments().select_related("school_class__year"), pk=_int(p, "assignment"))
        if _int(p, "term") is not None:
            t = get_object_or_404(Term.objects.filter(year=a.school_class.year), pk=_int(p, "term"))
            start, end = t.start_date, t.end_date
        else:
            end = _date(p, "to", svc.today())
            start = _date(p, "from", end - timedelta(days=29))
        if end < start:
            raise ValidationError({"to": ["Tugash sanasi boshlanishdan oldin bo'lmasin."]})
        if (end - start).days > 400:
            raise ValidationError({"to": ["Oraliq 400 kundan oshmasin."]})
        data = svc.gradebook(organization=self.organization, assignment=a, start=start, end=end)
        return Response(JournalSerializer(data).data)


class StudentReportView(JournalMixin, APIView):
    http_method_names = ["get", "head", "options"]
    permission_map = READ

    @extend_schema(parameters=[OpenApiParameter("year", int), OpenApiParameter("term", int)],
                   responses=StudentReportSerializer)
    def get(self, request, org_id, pk):
        org = self.organization
        student = get_object_or_404(self.students(), pk=pk)
        p = request.query_params
        years = AcademicYear.objects.filter(organization=org)
        year = get_object_or_404(years, pk=_int(p, "year")) if _int(p, "year") else (
            years.filter(is_current=True).first())
        if year is None:
            return Response({"school_class": None, "class_name": None, "subjects": [],
                             "attendance": {"present": 0, "absent": 0, "late": 0, "excused": 0}})
        term = get_object_or_404(Term.objects.filter(year=year), pk=_int(p, "term")) if _int(p, "term") else None
        rep = svc.student_report(organization=org, student=student, year=year, term=term)
        c = rep["school_class"]
        rep = {**rep, "school_class": c.pk if c else None, "class_name": c.name if c else None}
        return Response(StudentReportSerializer(rep).data)
