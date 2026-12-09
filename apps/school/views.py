from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import generics, status
from rest_framework.exceptions import PermissionDenied
from rest_framework.generics import get_object_or_404
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.organizations import roles
from apps.organizations.models import Organization
from apps.organizations.permissions import OrganizationScopedMixin

from . import services
from .models import AcademicYear, SchoolClass, Term
from .serializers import AcademicYearSerializer, SchoolClassSerializer, TermSerializer


class SchoolMixin(OrganizationScopedMixin):
    """Maktab bo'limi faqat xususiy maktab tashkilotlari uchun."""

    def check_permissions(self, request):
        super().check_permissions(request)
        if self.organization.type != Organization.Type.PRIVATE_SCHOOL:
            raise PermissionDenied("Bu bo'lim faqat xususiy maktablar uchun.", code="not_private_school")

    def years(self):
        return AcademicYear.objects.filter(organization=self.organization)


class YearListCreateView(SchoolMixin, generics.ListCreateAPIView):
    serializer_class = AcademicYearSerializer
    permission_map = {"GET": roles.SCHOOL_VIEW, "POST": roles.SCHOOL_MANAGE}
    pagination_class = None

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):
            return AcademicYear.objects.none()
        return self.years().prefetch_related("terms")

    def perform_create(self, serializer):
        serializer.instance = services.create_year(
            organization=self.organization, user=self.request.user,
            data=serializer.validated_data, request=self.request)


class YearDetailView(SchoolMixin, generics.RetrieveUpdateAPIView):
    serializer_class = AcademicYearSerializer
    http_method_names = ["get", "patch", "head", "options"]
    permission_map = {"GET": roles.SCHOOL_VIEW, "PATCH": roles.SCHOOL_MANAGE}

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):
            return AcademicYear.objects.none()
        return self.years().prefetch_related("terms")

    def perform_update(self, serializer):
        serializer.instance = services.update_year(
            year=serializer.instance, user=self.request.user,
            data=serializer.validated_data, request=self.request)


class YearMakeCurrentView(SchoolMixin, APIView):
    permission_map = {"POST": roles.SCHOOL_MANAGE}

    @extend_schema(request=None, responses=AcademicYearSerializer)
    def post(self, request, org_id, pk):
        year = get_object_or_404(self.years(), pk=pk)
        year = services.make_current(year=year, user=request.user, request=request)
        return Response(AcademicYearSerializer(year).data)


class TermListCreateView(SchoolMixin, generics.ListCreateAPIView):
    serializer_class = TermSerializer
    permission_map = {"GET": roles.SCHOOL_VIEW, "POST": roles.SCHOOL_MANAGE}
    pagination_class = None

    def get_year(self):
        return get_object_or_404(self.years(), pk=self.kwargs["pk"])

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):
            return Term.objects.none()
        return self.get_year().terms.all()

    def perform_create(self, serializer):
        serializer.instance = services.create_term(
            year=self.get_year(), user=self.request.user,
            data=serializer.validated_data, request=self.request)


class TermDetailView(SchoolMixin, generics.RetrieveUpdateAPIView):
    serializer_class = TermSerializer
    http_method_names = ["get", "patch", "head", "options"]
    permission_map = {"GET": roles.SCHOOL_VIEW, "PATCH": roles.SCHOOL_MANAGE}

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):
            return Term.objects.none()
        return Term.objects.filter(academic_year__organization=self.organization).select_related("academic_year")

    def perform_update(self, serializer):
        serializer.instance = services.update_term(
            term=serializer.instance, user=self.request.user,
            data=serializer.validated_data, request=self.request)


class ClassListCreateView(SchoolMixin, generics.ListCreateAPIView):
    serializer_class = SchoolClassSerializer
    permission_map = {"GET": roles.SCHOOL_VIEW, "POST": roles.SCHOOL_MANAGE}

    @extend_schema(parameters=[
        OpenApiParameter("year", int, description="O'quv yili ID (standart: joriy yil)"),
        OpenApiParameter("grade", int), OpenApiParameter("active", bool)])
    def get(self, request, *args, **kwargs):
        return super().get(request, *args, **kwargs)

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):
            return SchoolClass.objects.none()
        qs = SchoolClass.objects.filter(organization=self.organization).select_related(
            "academic_year", "homeroom_teacher")
        p = self.request.query_params
        if p.get("year", "").isdigit():
            qs = qs.filter(academic_year_id=int(p["year"]))
        elif p.get("year") != "all":
            qs = qs.filter(academic_year__is_current=True)
        if p.get("grade", "").isdigit():
            qs = qs.filter(grade=int(p["grade"]))
        if p.get("active") in ("1", "true"):
            qs = qs.filter(is_active=True)
        return qs

    def perform_create(self, serializer):
        serializer.instance = services.create_class(
            organization=self.organization, user=self.request.user,
            data=serializer.validated_data, request=self.request)


class ClassDetailView(SchoolMixin, generics.RetrieveUpdateAPIView):
    serializer_class = SchoolClassSerializer
    http_method_names = ["get", "patch", "head", "options"]
    permission_map = {"GET": roles.SCHOOL_VIEW, "PATCH": roles.SCHOOL_MANAGE}

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):
            return SchoolClass.objects.none()
        return SchoolClass.objects.filter(organization=self.organization).select_related(
            "academic_year", "homeroom_teacher")

    def perform_update(self, serializer):
        serializer.instance = services.update_class(
            school_class=serializer.instance, user=self.request.user,
            data=serializer.validated_data, request=self.request)
        