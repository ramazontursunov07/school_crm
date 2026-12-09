from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import generics, status
from rest_framework.exceptions import PermissionDenied
from rest_framework.generics import get_object_or_404
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.organizations import roles
from apps.organizations.models import Organization
from apps.organizations.permissions import OrganizationScopedMixin

from . import presets, services
from .models import AcademicYear, GradeLevel, SchoolClass, Term
from .serializers import (
    ClassSerializer,
    LevelSerializer,
    PresetsResponseSerializer,
    SettingsSerializer,
    TermSerializer,
    YearSerializer,
)


class SchoolMixin(OrganizationScopedMixin):
    """Maktab CRM'i faqat xususiy maktablar uchun (o'quv markazlari uchun `apps.crm`)."""

    def check_permissions(self, request):
        super().check_permissions(request)
        if self.organization.type != Organization.Type.PRIVATE_SCHOOL:
            raise PermissionDenied("Bu bo'lim faqat xususiy maktablar uchun.", code="not_private_school")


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
        qs = SchoolClass.objects.filter(organization=self.organization).select_related(
            "level", "year", "homeroom_teacher")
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
                                                    data=dict(serializer.validated_data), request=self.request)


class ClassDetailView(SchoolMixin, generics.RetrieveUpdateDestroyAPIView):
    serializer_class = ClassSerializer
    http_method_names = ["get", "patch", "delete", "head", "options"]
    permission_map = {"GET": roles.SCHOOL_VIEW, "PATCH": roles.SCHOOL_MANAGE, "DELETE": roles.SCHOOL_MANAGE}

    def get_queryset(self):
        return SchoolClass.objects.filter(organization=self.organization).select_related(
            "level", "year", "homeroom_teacher")

    def perform_update(self, serializer):
        services.update_class(school_class=serializer.instance, user=self.request.user,
                              data=dict(serializer.validated_data), request=self.request)

    def update(self, request, *args, **kwargs):
        super().update(request, *args, **kwargs)
        return Response(ClassSerializer(self.get_queryset().get(pk=kwargs["pk"])).data)

    def perform_destroy(self, instance):
        services.delete_class(school_class=instance, user=self.request.user, request=self.request)
        