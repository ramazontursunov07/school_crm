from django.core.files.storage import default_storage
from django.http import FileResponse, Http404
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import generics, status
from rest_framework.generics import get_object_or_404
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.organizations import roles

from . import academic
from .academic_serializers import (
    AssessmentCreateSerializer,
    AssessmentSerializer,
    GradebookRowSerializer,
    GradeChangeSerializer,
    GradeInputSerializer,
    GradeSheetSerializer,
    HomeworkCreateSerializer,
    HomeworkInputSerializer,
    HomeworkSerializer,
    HomeworkSheetSerializer,
    MaterialCreateSerializer,
    MaterialSerializer,
    StudentGradeSerializer,
)
from .models import Assessment, Grade, GradeChange, Homework, HomeworkResult, Material, Student
from .schedule_views import _parse_date, _ScopeMixin


class _AcademicMixin(_ScopeMixin):
    """Baho/vazifa/material: o'qituvchi faqat o'z guruhlari bo'yicha ishlaydi."""

    def scoped(self, model):
        qs = self.branch_scope(model.objects.filter(group__organization=self.organization),
                               "group__branch_id").select_related("group")
        return qs.filter(group__teacher=self.request.user) if self.is_teacher else qs

    def group_or_404(self, pk):
        return get_object_or_404(self.groups(), pk=pk)

    def filter_common(self, qs, date_field):
        p = self.request.query_params
        if p.get("group", "").isdigit():
            qs = qs.filter(group_id=int(p["group"]))
        start, end = _parse_date(p, "from"), _parse_date(p, "to")
        if start:
            qs = qs.filter(**{f"{date_field}__gte": start})
        if end:
            qs = qs.filter(**{f"{date_field}__lte": end})
        return qs


_FILTERS = [OpenApiParameter("group", int), OpenApiParameter("from", str), OpenApiParameter("to", str)]


def _pct(score, maximum):
    return round(float(score) / float(maximum) * 100, 1) if score is not None and maximum else None


# --- Testlar va baholar --------------------------------------------------------


class AssessmentListCreateView(_AcademicMixin, generics.ListCreateAPIView):
    permission_map = {"GET": roles.ACADEMIC_VIEW, "POST": roles.ACADEMIC_MANAGE}

    def get_serializer_class(self):
        return AssessmentCreateSerializer if self.request.method == "POST" else AssessmentSerializer

    def get_queryset(self):
        qs = self.filter_common(self.scoped(Assessment), "date")
        kind = self.request.query_params.get("kind")
        return qs.filter(kind=kind) if kind else qs

    @extend_schema(parameters=_FILTERS + [OpenApiParameter("kind", str)])
    def get(self, request, *args, **kwargs):
        return super().get(request, *args, **kwargs)

    @extend_schema(request=AssessmentCreateSerializer, responses={201: AssessmentSerializer})
    def post(self, request, *args, **kwargs):
        ser = AssessmentCreateSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        values = dict(ser.validated_data)
        group = self.group_or_404(values.pop("group"))
        obj = academic.create_assessment(group=group, user=request.user, data=values, request=request)
        return Response(AssessmentSerializer(obj).data, status=status.HTTP_201_CREATED)


class AssessmentDetailView(_AcademicMixin, generics.RetrieveUpdateDestroyAPIView):
    serializer_class = AssessmentSerializer
    http_method_names = ["get", "patch", "delete", "head", "options"]
    permission_map = {"GET": roles.ACADEMIC_VIEW, "PATCH": roles.ACADEMIC_MANAGE, "DELETE": roles.ACADEMIC_MANAGE}

    def get_queryset(self):
        return self.scoped(Assessment)

    def perform_update(self, serializer):
        academic.update_assessment(assessment=serializer.instance, user=self.request.user,
                                   data=serializer.validated_data, request=self.request)

    def update(self, request, *args, **kwargs):
        super().update(request, *args, **kwargs)
        return Response(AssessmentSerializer(self.get_queryset().get(pk=kwargs["pk"])).data)

    def perform_destroy(self, instance):
        academic.delete_assessment(assessment=instance, user=self.request.user, request=self.request)


class AssessmentGradesView(_AcademicMixin, APIView):
    permission_map = {"GET": roles.ACADEMIC_VIEW, "PUT": roles.ACADEMIC_MANAGE}
    http_method_names = ["get", "put", "head", "options"]

    def _sheet(self, assessment):
        grades = {g.student_id: g for g in Grade.objects.filter(assessment=assessment)}
        rows = []
        for s in academic.roster_between(assessment.group_id, assessment.date, assessment.date):
            g = grades.get(s.pk)
            rows.append({"student": s.pk, "name": str(s), "score": g.score if g else None,
                         "percent": _pct(g.score, assessment.max_score) if g else None,
                         "comment": g.comment if g else ""})
        return {"assessment": assessment, "stats": academic.assessment_stats(assessment), "records": rows}

    @extend_schema(responses=GradeSheetSerializer)
    def get(self, request, org_id, pk):
        assessment = get_object_or_404(self.scoped(Assessment), pk=pk)
        return Response(GradeSheetSerializer(self._sheet(assessment)).data)

    @extend_schema(request=GradeInputSerializer, responses=GradeSheetSerializer)
    def put(self, request, org_id, pk):
        assessment = get_object_or_404(self.scoped(Assessment), pk=pk)
        data = GradeInputSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        academic.save_grades(assessment=assessment, records=data.validated_data["records"],
                             user=request.user, request=request)
        assessment = self.scoped(Assessment).get(pk=pk)
        return Response(GradeSheetSerializer(self._sheet(assessment)).data)


class AssessmentGradeHistoryView(_AcademicMixin, APIView):
    """Baholar tarixi: kim, qachon, nimadan nimaga o'zgartirgan (olib tashlangan baholar ham)."""

    permission_map = {"GET": roles.ACADEMIC_VIEW}
    http_method_names = ["get", "head", "options"]

    @extend_schema(parameters=[OpenApiParameter("student", int)], responses=GradeChangeSerializer(many=True))
    def get(self, request, org_id, pk):
        assessment = get_object_or_404(self.scoped(Assessment), pk=pk)
        qs = GradeChange.objects.filter(assessment=assessment).select_related("student", "changed_by")
        sid = request.query_params.get("student", "")
        if sid.isdigit():
            qs = qs.filter(student_id=int(sid))
        return Response(GradeChangeSerializer(qs, many=True).data)


class GroupGradebookView(_AcademicMixin, APIView):
    permission_map = {"GET": roles.ACADEMIC_VIEW}
    http_method_names = ["get", "head", "options"]

    @extend_schema(parameters=[OpenApiParameter("from", str), OpenApiParameter("to", str)],
                   responses=GradebookRowSerializer(many=True))
    def get(self, request, org_id, pk):
        group = self.group_or_404(pk)
        p = request.query_params
        return Response(academic.gradebook(group, _parse_date(p, "from"), _parse_date(p, "to")))


class StudentGradesView(_AcademicMixin, APIView):
    permission_map = {"GET": roles.ACADEMIC_VIEW}
    http_method_names = ["get", "head", "options"]

    @extend_schema(responses=StudentGradeSerializer(many=True))
    def get(self, request, org_id, pk):
        student = get_object_or_404(self.students(), pk=pk)
        qs = self.branch_scope(Grade.objects.filter(student=student), "assessment__group__branch_id").select_related(
            "assessment__group")
        if self.is_teacher:
            qs = qs.filter(assessment__group__teacher=request.user)
            if not student.enrollments.filter(group__teacher=request.user).exists():
                raise Http404
        rows = [{
            "assessment": g.assessment_id, "title": g.assessment.title, "kind": g.assessment.kind,
            "group": g.assessment.group_id, "group_name": g.assessment.group.name,
            "date": g.assessment.date, "score": g.score, "max_score": g.assessment.max_score,
            "percent": _pct(g.score, g.assessment.max_score), "comment": g.comment,
        } for g in qs.order_by("-assessment__date", "-id")]
        return Response(StudentGradeSerializer(rows, many=True).data)


# --- Uy vazifalari ---------------------------------------------------------------


class HomeworkListCreateView(_AcademicMixin, generics.ListCreateAPIView):
    permission_map = {"GET": roles.ACADEMIC_VIEW, "POST": roles.ACADEMIC_MANAGE}

    def get_serializer_class(self):
        return HomeworkCreateSerializer if self.request.method == "POST" else HomeworkSerializer

    def get_queryset(self):
        return self.filter_common(self.scoped(Homework), "due_date")

    @extend_schema(parameters=_FILTERS)
    def get(self, request, *args, **kwargs):
        return super().get(request, *args, **kwargs)

    @extend_schema(request=HomeworkCreateSerializer, responses={201: HomeworkSerializer})
    def post(self, request, *args, **kwargs):
        ser = HomeworkCreateSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        values = dict(ser.validated_data)
        group = self.group_or_404(values.pop("group"))
        obj = academic.create_homework(group=group, user=request.user, data=values, request=request)
        return Response(HomeworkSerializer(obj).data, status=status.HTTP_201_CREATED)


class HomeworkDetailView(_AcademicMixin, generics.RetrieveUpdateDestroyAPIView):
    serializer_class = HomeworkSerializer
    http_method_names = ["get", "patch", "delete", "head", "options"]
    permission_map = {"GET": roles.ACADEMIC_VIEW, "PATCH": roles.ACADEMIC_MANAGE, "DELETE": roles.ACADEMIC_MANAGE}

    def get_queryset(self):
        return self.scoped(Homework)

    def perform_update(self, serializer):
        academic.update_homework(homework=serializer.instance, user=self.request.user,
                                 data=serializer.validated_data, request=self.request)

    def update(self, request, *args, **kwargs):
        super().update(request, *args, **kwargs)
        return Response(HomeworkSerializer(self.get_queryset().get(pk=kwargs["pk"])).data)

    def perform_destroy(self, instance):
        academic.delete_homework(homework=instance, user=self.request.user, request=self.request)


class HomeworkResultsView(_AcademicMixin, APIView):
    permission_map = {"GET": roles.ACADEMIC_VIEW, "PUT": roles.ACADEMIC_MANAGE}
    http_method_names = ["get", "put", "head", "options"]

    def _sheet(self, hw):
        marks = {r.student_id: r for r in HomeworkResult.objects.filter(homework=hw)}
        rows = []
        for s in academic.roster_between(hw.group_id, hw.assigned_date, hw.due_date):
            r = marks.get(s.pk)
            rows.append({"student": s.pk, "name": str(s), "status": r.status if r else None,
                         "score": r.score if r else None, "comment": r.comment if r else ""})
        count = lambda st: sum(1 for x in rows if x["status"] == st)  # noqa: E731
        return {"homework": hw, "done": count("done"), "partial": count("partial"),
                "not_done": count("not_done"), "unchecked": count(None), "records": rows}

    @extend_schema(responses=HomeworkSheetSerializer)
    def get(self, request, org_id, pk):
        hw = get_object_or_404(self.scoped(Homework), pk=pk)
        return Response(HomeworkSheetSerializer(self._sheet(hw)).data)

    @extend_schema(request=HomeworkInputSerializer, responses=HomeworkSheetSerializer)
    def put(self, request, org_id, pk):
        hw = get_object_or_404(self.scoped(Homework), pk=pk)
        data = HomeworkInputSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        academic.save_homework_results(homework=hw, records=data.validated_data["records"],
                                       user=request.user, request=request)
        return Response(HomeworkSheetSerializer(self._sheet(self.scoped(Homework).get(pk=pk))).data)


# --- Materiallar -----------------------------------------------------------------


class MaterialListCreateView(_AcademicMixin, generics.ListCreateAPIView):
    permission_map = {"GET": roles.ACADEMIC_VIEW, "POST": roles.ACADEMIC_MANAGE}
    parser_classes = [JSONParser, MultiPartParser, FormParser]

    def get_serializer_class(self):
        return MaterialCreateSerializer if self.request.method == "POST" else MaterialSerializer

    def get_queryset(self):
        qs = self.scoped(Material)
        if self.request.query_params.get("group", "").isdigit():
            qs = qs.filter(group_id=int(self.request.query_params["group"]))
        return qs

    @extend_schema(parameters=[OpenApiParameter("group", int)])
    def get(self, request, *args, **kwargs):
        return super().get(request, *args, **kwargs)

    @extend_schema(request={"multipart/form-data": MaterialCreateSerializer, "application/json": MaterialCreateSerializer},
                   responses={201: MaterialSerializer})
    def post(self, request, *args, **kwargs):
        ser = MaterialCreateSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        values = dict(ser.validated_data)
        group = self.group_or_404(values.pop("group"))
        file = values.pop("file", None)
        obj = academic.create_material(group=group, user=request.user, data=values, file=file, request=request)
        return Response(MaterialSerializer(obj).data, status=status.HTTP_201_CREATED)


class MaterialDetailView(_AcademicMixin, generics.RetrieveUpdateDestroyAPIView):
    serializer_class = MaterialSerializer
    http_method_names = ["get", "patch", "delete", "head", "options"]
    permission_map = {"GET": roles.ACADEMIC_VIEW, "PATCH": roles.ACADEMIC_MANAGE, "DELETE": roles.ACADEMIC_MANAGE}

    def get_queryset(self):
        return self.scoped(Material)

    def perform_update(self, serializer):
        academic.update_material(material=serializer.instance, user=self.request.user,
                                 data=serializer.validated_data, request=self.request)

    def update(self, request, *args, **kwargs):
        super().update(request, *args, **kwargs)
        return Response(MaterialSerializer(self.get_queryset().get(pk=kwargs["pk"])).data)

    def perform_destroy(self, instance):
        academic.delete_material(material=instance, user=self.request.user, request=self.request)


class MaterialDownloadView(_AcademicMixin, APIView):
    permission_map = {"GET": roles.ACADEMIC_VIEW}
    http_method_names = ["get", "head", "options"]

    @extend_schema(responses={200: bytes})
    def get(self, request, org_id, pk):
        material = get_object_or_404(self.scoped(Material), pk=pk)
        if not material.file_path or not default_storage.exists(material.file_path):
            raise Http404
        response = FileResponse(default_storage.open(material.file_path, "rb"), as_attachment=True,
                                filename=material.file_name or "material", content_type="application/octet-stream")
        response["X-Content-Type-Options"] = "nosniff"
        response["Cache-Control"] = "private, no-store"
        return response
