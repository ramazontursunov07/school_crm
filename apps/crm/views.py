from django.db.models import Q
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import generics, status
from rest_framework.exceptions import NotFound, PermissionDenied
from rest_framework.generics import get_object_or_404
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.marketplace.models import Application
from apps.organizations import roles
from apps.organizations.models import Organization
from apps.organizations.permissions import OrganizationScopedMixin

from . import services
from .models import Guardian, Lead, Student, StudentStatus
from .serializers import (
    ConvertLeadSerializer,
    GuardianSerializer,
    LeadSerializer,
    LinkGuardianSerializer,
    StudentGuardianSerializer,
    StudentSerializer,
)


class CrmMixin(OrganizationScopedMixin):
    """CRM bo'limi faqat o'quv markazlari uchun (xususiy maktab CRM'i 7-bosqichda)."""

    def check_permissions(self, request):
        super().check_permissions(request)
        if self.organization.type != Organization.Type.LEARNING_CENTER:
            raise PermissionDenied(
                "Bu bo'lim faqat o'quv markazlari uchun.", code="not_learning_center"
            )


def _q(params):
    return (params.get("q") or "").strip()[:100]


# --- O'quvchilar ---------------------------------------------------------------


class StudentListCreateView(CrmMixin, generics.ListCreateAPIView):
    serializer_class = StudentSerializer
    permission_map = {"GET": roles.STUDENT_VIEW, "POST": roles.STUDENT_MANAGE}

    @extend_schema(parameters=[
        OpenApiParameter("status", str, enum=StudentStatus.values),
        OpenApiParameter("branch", int), OpenApiParameter("q", str)])
    def get(self, request, *args, **kwargs):
        return super().get(request, *args, **kwargs)

    def get_queryset(self):
        qs = Student.objects.filter(organization=self.organization).prefetch_related(
            "guardian_links__guardian"
        )
        p = self.request.query_params
        if p.get("status"):
            qs = qs.filter(status=p["status"])
        else:
            qs = qs.exclude(status=StudentStatus.ARCHIVED)
        if p.get("branch", "").isdigit():
            qs = qs.filter(branch_id=int(p["branch"]))
        if _q(p):
            qs = qs.filter(Q(first_name__icontains=_q(p)) | Q(last_name__icontains=_q(p))
                           | Q(phone__icontains=_q(p)))
        return qs

    def perform_create(self, serializer):
        data = dict(serializer.validated_data)
        data["status"] = StudentStatus.ACTIVE
        serializer.instance = services.create_student(
            organization=self.organization, user=self.request.user, data=data, request=self.request)


class StudentDetailView(CrmMixin, generics.RetrieveUpdateAPIView):
    serializer_class = StudentSerializer
    http_method_names = ["get", "patch", "head", "options"]
    permission_map = {"GET": roles.STUDENT_VIEW, "PATCH": roles.STUDENT_MANAGE}

    def get_queryset(self):
        return Student.objects.filter(organization=self.organization).prefetch_related(
            "guardian_links__guardian")

    def perform_update(self, serializer):
        services.update_student(student=serializer.instance, user=self.request.user,
                                data=serializer.validated_data, request=self.request)

    def update(self, request, *args, **kwargs):
        super().update(request, *args, **kwargs)
        return Response(StudentSerializer(self.get_queryset().get(pk=kwargs["pk"])).data)


class StudentGuardianListView(CrmMixin, APIView):
    http_method_names = ["post", "options"]
    permission_map = {"POST": roles.STUDENT_MANAGE}

    @extend_schema(request=LinkGuardianSerializer, responses={201: StudentGuardianSerializer})
    def post(self, request, org_id, pk):
        student = get_object_or_404(Student, pk=pk, organization=self.organization)
        data = LinkGuardianSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        guardian = Guardian.objects.filter(
            pk=data.validated_data["guardian"], organization=self.organization).first()
        if guardian is None:
            raise NotFound("Ota-ona topilmadi.")
        link = services.link_guardian(
            student=student, guardian=guardian, relation=data.validated_data["relation"],
            is_primary=data.validated_data["is_primary"], user=request.user, request=request)
        return Response(StudentGuardianSerializer(link).data, status=status.HTTP_201_CREATED)


class StudentGuardianDetailView(CrmMixin, APIView):
    http_method_names = ["delete", "options"]
    permission_map = {"DELETE": roles.STUDENT_MANAGE}

    @extend_schema(responses={204: None})
    def delete(self, request, org_id, pk, guardian_id):
        student = get_object_or_404(Student, pk=pk, organization=self.organization)
        if not services.unlink_guardian(student=student, guardian_id=guardian_id,
                                        user=request.user, request=request):
            raise NotFound("Bog'lanish topilmadi.")
        return Response(status=status.HTTP_204_NO_CONTENT)


# --- Ota-onalar ----------------------------------------------------------------


class GuardianListCreateView(CrmMixin, generics.ListCreateAPIView):
    serializer_class = GuardianSerializer
    permission_map = {"GET": roles.STUDENT_VIEW, "POST": roles.STUDENT_MANAGE}

    @extend_schema(parameters=[OpenApiParameter("q", str)])
    def get(self, request, *args, **kwargs):
        return super().get(request, *args, **kwargs)

    def get_queryset(self):
        qs = Guardian.objects.filter(organization=self.organization).prefetch_related("student_links")
        if _q(self.request.query_params):
            q = _q(self.request.query_params)
            qs = qs.filter(Q(full_name__icontains=q) | Q(phone__icontains=q))
        return qs

    def perform_create(self, serializer):
        serializer.instance = services.create_guardian(
            organization=self.organization, user=self.request.user,
            data=serializer.validated_data, request=self.request)


class GuardianDetailView(CrmMixin, generics.RetrieveUpdateAPIView):
    serializer_class = GuardianSerializer
    http_method_names = ["get", "patch", "head", "options"]
    permission_map = {"GET": roles.STUDENT_VIEW, "PATCH": roles.STUDENT_MANAGE}

    def get_queryset(self):
        return Guardian.objects.filter(organization=self.organization).prefetch_related("student_links")

    def perform_update(self, serializer):
        services.update_guardian(guardian=serializer.instance, user=self.request.user,
                                 data=serializer.validated_data, request=self.request)


# --- Mijozlar ------------------------------------------------------------------


class LeadListCreateView(CrmMixin, generics.ListCreateAPIView):
    serializer_class = LeadSerializer
    permission_map = {"GET": roles.LEAD_VIEW, "POST": roles.LEAD_MANAGE}

    @extend_schema(parameters=[OpenApiParameter("status", str), OpenApiParameter("source", str),
                               OpenApiParameter("q", str), OpenApiParameter("mine", bool)])
    def get(self, request, *args, **kwargs):
        return super().get(request, *args, **kwargs)

    def get_queryset(self):
        qs = Lead.objects.filter(organization=self.organization)
        p = self.request.query_params
        if p.get("status"):
            qs = qs.filter(status=p["status"])
        if p.get("source"):
            qs = qs.filter(source=p["source"])
        if p.get("mine") in ("1", "true"):
            qs = qs.filter(assigned_to=self.request.user)
        if _q(p):
            qs = qs.filter(Q(name__icontains=_q(p)) | Q(phone__icontains=_q(p)))
        return qs

    def perform_create(self, serializer):
        data = dict(serializer.validated_data)
        data["status"] = "new"
        serializer.instance = services.create_lead(
            organization=self.organization, user=self.request.user, data=data, request=self.request)


class LeadDetailView(CrmMixin, generics.RetrieveUpdateAPIView):
    serializer_class = LeadSerializer
    http_method_names = ["get", "patch", "head", "options"]
    permission_map = {"GET": roles.LEAD_VIEW, "PATCH": roles.LEAD_MANAGE}

    def get_queryset(self):
        return Lead.objects.filter(organization=self.organization)

    def perform_update(self, serializer):
        serializer.instance = services.update_lead(
            lead=serializer.instance, user=self.request.user,
            data=serializer.validated_data, request=self.request)


class LeadConvertView(CrmMixin, APIView):
    http_method_names = ["post", "options"]
    permission_map = {"POST": roles.STUDENT_MANAGE}

    @extend_schema(request=ConvertLeadSerializer, responses={201: StudentSerializer})
    def post(self, request, org_id, pk):
        lead = get_object_or_404(Lead, pk=pk, organization=self.organization)
        data = ConvertLeadSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        _, student = services.convert_lead(
            lead=lead, user=request.user, data=data.validated_data, request=request)
        return Response(StudentSerializer(student).data, status=status.HTTP_201_CREATED)


class ApplicationToLeadView(CrmMixin, APIView):
    """Marketplace arizasini CRM mijozi qiladi (takrorlanmaydi)."""

    http_method_names = ["post", "options"]
    permission_map = {"POST": roles.LEAD_MANAGE}

    @extend_schema(request=None, responses={200: LeadSerializer, 201: LeadSerializer})
    def post(self, request, org_id, pk):
        application = get_object_or_404(Application, pk=pk, organization=self.organization)
        lead, created = services.lead_from_application(
            application=application, user=request.user, request=request)
        return Response(LeadSerializer(lead).data,
                        status=status.HTTP_201_CREATED if created else status.HTTP_200_OK)
    