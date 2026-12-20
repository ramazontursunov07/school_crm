from django.db.models import Count, Q
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import generics, status
from rest_framework.exceptions import PermissionDenied
from rest_framework.permissions import SAFE_METHODS
from rest_framework.generics import get_object_or_404
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.organizations import roles
from apps.organizations.models import Organization
from apps.organizations.permissions import OrganizationScopedMixin

from . import presets, services
from .models import AcademicYear, CurriculumItem, GradeLevel, SchoolClass, Subject, TeachingAssignment, Term
from .serializers import (
    AssignmentSerializer,
    AssignmentTeacherSerializer,
    ClassPlanSerializer,
    ClassSerializer,
    CurriculumItemSerializer,
    CurriculumUpdateSerializer,
    LevelSerializer,
    PresetsResponseSerializer,
    SettingsSerializer,
    SubjectSerializer,
    TeacherLoadSerializer,
    TermSerializer,
    YearSerializer,
)


class SchoolMixin(OrganizationScopedMixin):
    """Maktab CRM'i faqat xususiy maktablar uchun (o'quv markazlari uchun `apps.crm`)."""

    def check_permissions(self, request):
        super().check_permissions(request)
        if self.organization.type != Organization.Type.PRIVATE_SCHOOL:
            raise PermissionDenied("Bu bo'lim faqat xususiy maktablar uchun.", code="not_private_school")

    # --- Filial chegarasi (10-bosqich, 2-qadam) -----------------------------------------------------
    # Filialga biriktirilgan (egasi/direktor bo'lmagan) xodim faqat o'z filiali sinflari, o'quvchilari, xonalari
    # va jadvali bilan ishlaydi. Boshqa filial obyekti `404`, unga yozish/ulash urinishi `403 branch_forbidden`.

    def check_branch_object(self, branch_id, allow_null=False):
        """Yozishda: bog'lanayotgan obyekt (sinf, xona) xodimning filialida bo'lishi shart."""
        forced = self.forced_branch_id
        if forced and branch_id != forced and not (allow_null and branch_id is None):
            raise PermissionDenied("Siz faqat o'z filialingiz bilan ishlay olasiz.", code="branch_forbidden")

    def check_class_branch(self, school_class):
        self.check_branch_object(school_class.branch_id)

    # --- O'qituvchi chegarasi (10-bosqich, 3-qadam) ------------------------------------------------
    # O'qituvchi jurnal, baho, uy vazifasi, imtihon va o'quvchi hisobotlarini faqat o'zi dars beradigan
    # (yoki sinf rahbari bo'lgan) sinflar bo'yicha ko'radi. Boshqasi `404`.

    @property
    def is_teacher(self):
        """Ko'rish (GET) so'rovida o'qituvchi chegarasi qo'llanadi. Yozishda xizmat qatlami o'zi
        `403 not_your_lesson` / `not_your_subject` qaytaradi (boshqa o'qituvchi obyektiga yozish taqiqi)."""
        return self.membership.role == roles.Role.TEACHER and self.request.method in SAFE_METHODS

    def teacher_scope(self, qs, path):
        """O'qituvchi uchun queryset'ni o'z biriktirishlari bilan cheklaydi (`path` — o'qituvchi ustuni)."""
        return qs.filter(**{path: self.request.user.pk}) if self.is_teacher else qs

    def teacher_class_ids(self):
        """O'qituvchi dars beradigan yoki rahbari bo'lgan sinflar; o'qituvchi bo'lmasa None."""
        if not self.is_teacher:
            return None
        from django.db.models import Q

        uid = self.request.user.pk
        return set(SchoolClass.objects.filter(organization=self.organization).filter(
            Q(assignments__teacher_id=uid) | Q(homeroom_teacher_id=uid)).values_list("pk", flat=True))

    def teacher_students(self, qs):
        ids = self.teacher_class_ids()
        return qs if ids is None else qs.filter(enrollments__school_class_id__in=ids).distinct()


# --- Sozlamalar ---------------------------------------------------------------------


class SettingsView(SchoolMixin, APIView):
    http_method_names = ["get", "patch", "head", "options"]
    permission_map = {"GET": roles.SCHOOL_VIEW, "PATCH": roles.SCHOOL_SETTINGS}

    @extend_schema(responses=SettingsSerializer)
    def get(self, request, org_id):
        return Response(SettingsSerializer(services.get_settings(self.organization)).data)

    @extend_schema(request=SettingsSerializer, responses=SettingsSerializer)
    def patch(self, request, org_id):
        ser = SettingsSerializer(services.get_settings(self.organization), data=request.data, partial=True)
        ser.is_valid(raise_exception=True)
        data = dict(ser.validated_data)
        apply_preset = data.pop("apply_preset", False)
        obj = services.update_settings(organization=self.organization, user=request.user, data=data,
                                       apply_preset=apply_preset, request=request)
        return Response(SettingsSerializer(obj).data)


class PresetsView(SchoolMixin, APIView):
    http_method_names = ["get", "head", "options"]
    permission_map = {"GET": roles.SCHOOL_VIEW}

    @extend_schema(responses=PresetsResponseSerializer)
    def get(self, request, org_id):
        countries = [dict(country=code, **p) for code, p in presets.PRESETS.items()]
        scales = [dict(code=code, **s) for code, s in presets.SCALES.items()]
        return Response(PresetsResponseSerializer({"countries": countries, "scales": scales}).data)


# --- O'quv yili va davrlar ---------------------------------------------------------------


class YearListCreateView(SchoolMixin, generics.ListCreateAPIView):
    serializer_class = YearSerializer
    permission_map = {"GET": roles.SCHOOL_VIEW, "POST": roles.SCHOOL_MANAGE}

    def get_queryset(self):
        return AcademicYear.objects.filter(organization=self.organization)

    def perform_create(self, serializer):
        serializer.instance = services.create_year(organization=self.organization, user=self.request.user,
                                                   data=dict(serializer.validated_data), request=self.request)


class YearDetailView(SchoolMixin, generics.RetrieveUpdateDestroyAPIView):
    serializer_class = YearSerializer
    http_method_names = ["get", "patch", "delete", "head", "options"]
    permission_map = {"GET": roles.SCHOOL_VIEW, "PATCH": roles.SCHOOL_MANAGE, "DELETE": roles.SCHOOL_MANAGE}

    def get_queryset(self):
        return AcademicYear.objects.filter(organization=self.organization)

    def perform_update(self, serializer):
        services.update_year(year=serializer.instance, user=self.request.user,
                             data=dict(serializer.validated_data), request=self.request)

    def update(self, request, *args, **kwargs):
        super().update(request, *args, **kwargs)
        return Response(YearSerializer(self.get_queryset().get(pk=kwargs["pk"])).data)

    def perform_destroy(self, instance):
        services.delete_year(year=instance, user=self.request.user, request=self.request)


class YearSetCurrentView(SchoolMixin, APIView):
    http_method_names = ["post", "options"]
    permission_map = {"POST": roles.SCHOOL_MANAGE}

    @extend_schema(request=None, responses=YearSerializer)
    def post(self, request, org_id, pk):
        year = get_object_or_404(AcademicYear.objects.filter(organization=self.organization), pk=pk)
        return Response(YearSerializer(services.set_current_year(year=year, user=request.user, request=request)).data)


class TermListCreateView(SchoolMixin, generics.ListCreateAPIView):
    serializer_class = TermSerializer
    permission_map = {"GET": roles.SCHOOL_VIEW, "POST": roles.SCHOOL_MANAGE}
    pagination_class = None

    def year(self):
        return get_object_or_404(AcademicYear.objects.filter(organization=self.organization), pk=self.kwargs["pk"])

    def get_queryset(self):
        return Term.objects.filter(year=self.year())

    def perform_create(self, serializer):
        serializer.instance = services.create_term(year=self.year(), user=self.request.user,
                                                   data=dict(serializer.validated_data), request=self.request)


class TermGenerateView(SchoolMixin, APIView):
    http_method_names = ["post", "options"]
    permission_map = {"POST": roles.SCHOOL_MANAGE}

    @extend_schema(request=None, responses={201: TermSerializer(many=True)})
    def post(self, request, org_id, pk):
        year = get_object_or_404(AcademicYear.objects.filter(organization=self.organization), pk=pk)
        terms = services.generate_terms(year=year, user=request.user, request=request)
        return Response(TermSerializer(terms, many=True).data, status=status.HTTP_201_CREATED)


class TermDetailView(SchoolMixin, generics.RetrieveUpdateDestroyAPIView):
    serializer_class = TermSerializer
    http_method_names = ["get", "patch", "delete", "head", "options"]
    permission_map = {"GET": roles.SCHOOL_VIEW, "PATCH": roles.SCHOOL_MANAGE, "DELETE": roles.SCHOOL_MANAGE}

    def get_queryset(self):
        return Term.objects.filter(year__organization=self.organization).select_related("year")

    def perform_update(self, serializer):
        services.update_term(term=serializer.instance, user=self.request.user,
                             data=dict(serializer.validated_data), request=self.request)

    def update(self, request, *args, **kwargs):
        super().update(request, *args, **kwargs)
        return Response(TermSerializer(self.get_queryset().get(pk=kwargs["pk"])).data)

    def perform_destroy(self, instance):
        services.delete_term(term=instance, user=self.request.user, request=self.request)


# --- Sinf darajalari va sinflar ------------------------------------------------------------


class LevelListCreateView(SchoolMixin, generics.ListCreateAPIView):
    serializer_class = LevelSerializer
    permission_map = {"GET": roles.SCHOOL_VIEW, "POST": roles.SCHOOL_MANAGE}
    pagination_class = None

    def get_queryset(self):
        return GradeLevel.objects.filter(organization=self.organization)

    def perform_create(self, serializer):
        serializer.instance = services.create_level(organization=self.organization, user=self.request.user,
                                                    data=dict(serializer.validated_data), request=self.request)


class LevelDetailView(SchoolMixin, generics.RetrieveUpdateDestroyAPIView):
    serializer_class = LevelSerializer
    http_method_names = ["get", "patch", "delete", "head", "options"]
    permission_map = {"GET": roles.SCHOOL_VIEW, "PATCH": roles.SCHOOL_MANAGE, "DELETE": roles.SCHOOL_MANAGE}

    def get_queryset(self):
        return GradeLevel.objects.filter(organization=self.organization)

    def perform_update(self, serializer):
        services.update_level(level=serializer.instance, user=self.request.user,
                              data=dict(serializer.validated_data), request=self.request)

    def update(self, request, *args, **kwargs):
        super().update(request, *args, **kwargs)
        return Response(LevelSerializer(self.get_queryset().get(pk=kwargs["pk"])).data)

    def perform_destroy(self, instance):
        services.delete_level(level=instance, user=self.request.user, request=self.request)


class ClassListCreateView(SchoolMixin, generics.ListCreateAPIView):
    serializer_class = ClassSerializer
    permission_map = {"GET": roles.SCHOOL_VIEW, "POST": roles.SCHOOL_MANAGE}

    def get_queryset(self):
        qs = self.branch_scope(SchoolClass.objects.filter(organization=self.organization)).select_related(
            "level", "year", "homeroom_teacher").annotate(
            students_count=Count("enrollments", filter=Q(enrollments__status="active")))
        p = self.request.query_params
        for name in ("year", "level", "branch"):
            if p.get(name, "").isdigit():
                qs = qs.filter(**{f"{name}_id": int(p[name])})
        if p.get("current") in ("1", "true"):
            qs = qs.filter(year__is_current=True)
        if p.get("active") in ("1", "true"):
            qs = qs.filter(is_active=True)
        return qs

    @extend_schema(parameters=[OpenApiParameter("year", int), OpenApiParameter("level", int),
                               OpenApiParameter("branch", int), OpenApiParameter("current", bool),
                               OpenApiParameter("active", bool)])
    def get(self, request, *args, **kwargs):
        return super().get(request, *args, **kwargs)

    def perform_create(self, serializer):
        serializer.instance = services.create_class(organization=self.organization, user=self.request.user,
                                                    data=self.enforce_branch(dict(serializer.validated_data)),
                                                    request=self.request)


class ClassDetailView(SchoolMixin, generics.RetrieveUpdateDestroyAPIView):
    serializer_class = ClassSerializer
    http_method_names = ["get", "patch", "delete", "head", "options"]
    permission_map = {"GET": roles.SCHOOL_VIEW, "PATCH": roles.SCHOOL_MANAGE, "DELETE": roles.SCHOOL_MANAGE}

    def get_queryset(self):
        return self.branch_scope(SchoolClass.objects.filter(organization=self.organization)).select_related(
            "level", "year", "homeroom_teacher").annotate(
            students_count=Count("enrollments", filter=Q(enrollments__status="active")))

    def perform_update(self, serializer):
        services.update_class(school_class=serializer.instance, user=self.request.user,
                              data=self.enforce_branch(dict(serializer.validated_data), current=serializer.instance),
                              request=self.request)

    def update(self, request, *args, **kwargs):
        super().update(request, *args, **kwargs)
        return Response(ClassSerializer(self.get_queryset().get(pk=kwargs["pk"])).data)

    def perform_destroy(self, instance):
        services.delete_class(school_class=instance, user=self.request.user, request=self.request)


# --- Fanlar ---------------------------------------------------------------------------------


class SubjectListCreateView(SchoolMixin, generics.ListCreateAPIView):
    serializer_class = SubjectSerializer
    permission_map = {"GET": roles.SCHOOL_VIEW, "POST": roles.SCHOOL_MANAGE}
    pagination_class = None

    def get_queryset(self):
        qs = Subject.objects.filter(organization=self.organization)
        p = self.request.query_params
        if p.get("active") in ("1", "true"):
            qs = qs.filter(is_active=True)
        if p.get("q", "").strip():
            qs = qs.filter(name__icontains=p["q"].strip())
        return qs

    @extend_schema(parameters=[OpenApiParameter("active", bool), OpenApiParameter("q", str)])
    def get(self, request, *args, **kwargs):
        return super().get(request, *args, **kwargs)

    def perform_create(self, serializer):
        serializer.instance = services.create_subject(organization=self.organization, user=self.request.user,
                                                      data=dict(serializer.validated_data), request=self.request)


class SubjectDetailView(SchoolMixin, generics.RetrieveUpdateDestroyAPIView):
    serializer_class = SubjectSerializer
    http_method_names = ["get", "patch", "delete", "head", "options"]
    permission_map = {"GET": roles.SCHOOL_VIEW, "PATCH": roles.SCHOOL_MANAGE, "DELETE": roles.SCHOOL_MANAGE}

    def get_queryset(self):
        return Subject.objects.filter(organization=self.organization)

    def perform_update(self, serializer):
        services.update_subject(subject=serializer.instance, user=self.request.user,
                                data=dict(serializer.validated_data), request=self.request)

    def update(self, request, *args, **kwargs):
        super().update(request, *args, **kwargs)
        return Response(SubjectSerializer(self.get_queryset().get(pk=kwargs["pk"])).data)

    def perform_destroy(self, instance):
        services.delete_subject(subject=instance, user=self.request.user, request=self.request)


# --- O'quv dasturi -----------------------------------------------------------------------------


class CurriculumListCreateView(SchoolMixin, generics.ListCreateAPIView):
    """Sinf darajasining o'quv dasturi: `levels/<id>/curriculum/`."""

    serializer_class = CurriculumItemSerializer
    permission_map = {"GET": roles.SCHOOL_VIEW, "POST": roles.SCHOOL_MANAGE}
    pagination_class = None

    def level(self):
        return get_object_or_404(GradeLevel.objects.filter(organization=self.organization), pk=self.kwargs["pk"])

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):
            return CurriculumItem.objects.none()
        return CurriculumItem.objects.filter(level=self.level()).select_related("subject")

    def perform_create(self, serializer):
        d = serializer.validated_data
        serializer.instance = services.add_curriculum_item(
            level=self.level(), user=self.request.user, subject=d["subject"],
            hours_per_week=d["hours_per_week"], request=self.request)


class CurriculumDetailView(SchoolMixin, generics.RetrieveUpdateDestroyAPIView):
    serializer_class = CurriculumItemSerializer
    http_method_names = ["get", "patch", "delete", "head", "options"]
    permission_map = {"GET": roles.SCHOOL_VIEW, "PATCH": roles.SCHOOL_MANAGE, "DELETE": roles.SCHOOL_MANAGE}

    def get_queryset(self):
        return CurriculumItem.objects.filter(organization=self.organization).select_related("subject")

    @extend_schema(request=CurriculumUpdateSerializer, responses=CurriculumItemSerializer)
    def patch(self, request, *args, **kwargs):
        item = self.get_object()
        ser = CurriculumUpdateSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        services.update_curriculum_item(item=item, user=request.user,
                                        hours_per_week=ser.validated_data["hours_per_week"], request=request)
        return Response(CurriculumItemSerializer(self.get_queryset().get(pk=item.pk)).data)

    def perform_destroy(self, instance):
        services.delete_curriculum_item(item=instance, user=self.request.user, request=self.request)


# --- O'qituvchi biriktirish ------------------------------------------------------------------------


class ClassAssignmentListCreateView(SchoolMixin, generics.ListCreateAPIView):
    serializer_class = AssignmentSerializer
    permission_map = {"GET": roles.SCHOOL_VIEW, "POST": roles.SCHOOL_MANAGE}
    pagination_class = None

    def school_class(self):
        return get_object_or_404(self.branch_scope(SchoolClass.objects.filter(organization=self.organization)),
                                 pk=self.kwargs["pk"])

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):
            return TeachingAssignment.objects.none()
        return TeachingAssignment.objects.filter(school_class=self.school_class()).select_related(
            "subject", "teacher", "school_class__level")

    def perform_create(self, serializer):
        d = serializer.validated_data
        serializer.instance = services.assign_teacher(
            school_class=self.school_class(), user=self.request.user, subject=d["subject"],
            teacher=d["teacher"], request=self.request)


class ClassPlanView(SchoolMixin, APIView):
    """Sinfning haftalik rejasi: daraja dasturi + har fan uchun biriktirilgan o'qituvchi (yo'q bo'lsa null)."""

    http_method_names = ["get", "head", "options"]
    permission_map = {"GET": roles.SCHOOL_VIEW}

    @extend_schema(responses=ClassPlanSerializer)
    def get(self, request, org_id, pk):
        klass = get_object_or_404(self.branch_scope(SchoolClass.objects.filter(organization=self.organization)), pk=pk)
        assigned = {a.subject_id: a for a in
                    TeachingAssignment.objects.filter(school_class=klass).select_related("teacher")}
        items = []
        for c in CurriculumItem.objects.filter(level_id=klass.level_id).select_related("subject"):
            a = assigned.get(c.subject_id)
            items.append({
                "curriculum_id": c.pk, "subject": c.subject_id, "subject_name": c.subject.name,
                "hours_per_week": c.hours_per_week, "assignment_id": a.pk if a else None,
                "teacher": a.teacher_id if a else None,
                "teacher_name": (a.teacher.get_full_name().strip() or a.teacher.username) if a else None,
            })
        data = {"total_hours": sum(i["hours_per_week"] for i in items),
                "unassigned": sum(1 for i in items if i["assignment_id"] is None), "items": items}
        return Response(ClassPlanSerializer(data).data)


class AssignmentListView(SchoolMixin, generics.ListAPIView):
    serializer_class = AssignmentSerializer
    permission_map = {"GET": roles.SCHOOL_VIEW}

    def get_queryset(self):
        qs = self.branch_scope(TeachingAssignment.objects.filter(organization=self.organization),
                               "school_class__branch_id").select_related("subject", "teacher", "school_class__level")
        p = self.request.query_params
        for name, field in (("teacher", "teacher_id"), ("subject", "subject_id"), ("school_class", "school_class_id"),
                            ("year", "school_class__year_id")):
            if p.get(name, "").isdigit():
                qs = qs.filter(**{field: int(p[name])})
        if p.get("current") in ("1", "true"):
            qs = qs.filter(school_class__year__is_current=True)
        return qs

    @extend_schema(parameters=[OpenApiParameter("teacher", int), OpenApiParameter("subject", int),
                               OpenApiParameter("school_class", int), OpenApiParameter("year", int),
                               OpenApiParameter("current", bool)])
    def get(self, request, *args, **kwargs):
        return super().get(request, *args, **kwargs)


class AssignmentDetailView(SchoolMixin, generics.RetrieveUpdateDestroyAPIView):
    serializer_class = AssignmentSerializer
    http_method_names = ["get", "patch", "delete", "head", "options"]
    permission_map = {"GET": roles.SCHOOL_VIEW, "PATCH": roles.SCHOOL_MANAGE, "DELETE": roles.SCHOOL_MANAGE}

    def get_queryset(self):
        return self.branch_scope(TeachingAssignment.objects.filter(organization=self.organization),
                                 "school_class__branch_id").select_related("subject", "teacher", "school_class__level")

    @extend_schema(request=AssignmentTeacherSerializer, responses=AssignmentSerializer)
    def patch(self, request, *args, **kwargs):
        obj = self.get_object()
        ser = AssignmentTeacherSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        services.change_teacher(assignment=obj, user=request.user, teacher=ser.validated_data["teacher"],
                                request=request)
        return Response(AssignmentSerializer(self.get_queryset().get(pk=obj.pk)).data)

    def perform_destroy(self, instance):
        services.remove_assignment(assignment=instance, user=self.request.user, request=self.request)


class TeacherLoadView(SchoolMixin, APIView):
    """O'qituvchilar yuklamasi (haftalik soat). Standart — joriy o'quv yili; `?year=<id>` bilan boshqa yil."""

    http_method_names = ["get", "head", "options"]
    permission_map = {"GET": roles.SCHOOL_VIEW}

    @extend_schema(parameters=[OpenApiParameter("year", int)], responses=TeacherLoadSerializer(many=True))
    def get(self, request, org_id):
        years = AcademicYear.objects.filter(organization=self.organization)
        year_id = request.query_params.get("year", "")
        year = get_object_or_404(years, pk=int(year_id)) if year_id.isdigit() else years.filter(is_current=True).first()
        if year is None:
            return Response([])
        hours = {(c.level_id, c.subject_id): c.hours_per_week
                 for c in CurriculumItem.objects.filter(organization=self.organization)}
        rows = {}
        qs = self.branch_scope(TeachingAssignment.objects.filter(school_class__year=year),
                               "school_class__branch_id").select_related("teacher", "school_class")
        for a in qs:
            r = rows.setdefault(a.teacher_id, {
                "teacher": a.teacher_id, "teacher_name": a.teacher.get_full_name().strip() or a.teacher.username,
                "classes": set(), "subjects": set(), "hours_per_week": 0})
            r["classes"].add(a.school_class_id)
            r["subjects"].add(a.subject_id)
            r["hours_per_week"] += hours.get((a.school_class.level_id, a.subject_id), 0)
        data = [dict(r, classes=len(r["classes"]), subjects=len(r["subjects"])) for r in rows.values()]
        data.sort(key=lambda r: (-r["hours_per_week"], r["teacher"]))
        return Response(TeacherLoadSerializer(data, many=True).data)
