from django.db.models import Q
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import generics, status
from rest_framework.generics import get_object_or_404
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.organizations import roles, transfers
from apps.organizations.models import BranchTransfer
from apps.organizations.serializers import BranchTransferInputSerializer, BranchTransferSerializer

from apps.crm.models import LeadSource
from apps.marketplace.models import Application

from . import marketplace_link, registry
from .models import Admission, AdmissionStatus, ClassEnrollment, EnrollmentStatus, SchoolClass, SchoolStudent, SchoolStudentStatus
from .registry_serializers import (
    ApplicationAdmissionSerializer,
    AdmissionEnrollSerializer,
    AdmissionSerializer,
    AdmissionStatusInputSerializer,
    SchoolEnrollInputSerializer,
    SchoolEnrollmentSerializer,
    GuardianInputSerializer,
    SchoolStudentSerializer,
    SchoolStudentGuardianSerializer,
)
from .views import SchoolMixin
from .services import SchoolConflict


def _q(params):
    return (params.get("q") or "").strip()[:100]


class _StudentBase(SchoolMixin):
    def students(self):
        return self.branch_scope(SchoolStudent.objects.filter(organization=self.organization)).prefetch_related(
            "guardian_links__guardian", "enrollments__school_class__level")

    def get_student(self):
        return get_object_or_404(self.students(), pk=self.kwargs["pk"])


def _check_school_student_transfer(student, to_branch):
    """Faol sinfi boshqa filialda qolgan o'quvchini o'tkazib bo'lmaydi: avval sinfdan chiqariladi/ko'chiriladi."""
    blocking = ClassEnrollment.objects.filter(student=student, status=EnrollmentStatus.ACTIVE).exclude(
        school_class__branch__isnull=True).exclude(school_class__branch_id=to_branch.pk)
    if blocking.exists():
        raise SchoolConflict("has_active_class", "O'quvchi boshqa filial sinfida o'qiyapti. Avval sinfdan chiqaring.")


class StudentBranchTransferView(_StudentBase, APIView):
    """Maktab o'quvchisini boshqa filialga o'tkazish (faqat egasi/direktor; sabab, tarix va audit bilan)."""

    http_method_names = ["post", "options"]
    permission_map = {"POST": roles.BRANCH_TRANSFER}

    @extend_schema(request=BranchTransferInputSerializer, responses={201: BranchTransferSerializer})
    def post(self, request, org_id, pk):
        student = self.get_student()
        data = BranchTransferInputSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        transfer = transfers.transfer_branch(
            kind=BranchTransfer.Kind.SCHOOL_STUDENT, obj=student,
            to_branch_id=data.validated_data["to_branch"], reason=data.validated_data["reason"],
            actor_membership=self.membership, name=student.full_name, request=request,
            check=_check_school_student_transfer)
        return Response(BranchTransferSerializer(transfer).data, status=status.HTTP_201_CREATED)


class StudentListCreateView(_StudentBase, generics.ListCreateAPIView):
    serializer_class = SchoolStudentSerializer
    permission_map = {"GET": roles.STUDENT_VIEW, "POST": roles.STUDENT_MANAGE}

    @extend_schema(parameters=[
        OpenApiParameter("status", str, enum=SchoolStudentStatus.values + ["all"]),
        OpenApiParameter("school_class", int), OpenApiParameter("branch", int), OpenApiParameter("q", str)])
    def get(self, request, *args, **kwargs):
        return super().get(request, *args, **kwargs)

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):
            return SchoolStudent.objects.none()
        qs = self.students()
        p = self.request.query_params
        value = p.get("status", SchoolStudentStatus.ACTIVE)
        if value != "all":
            qs = qs.filter(status=value)
        if p.get("school_class", "").isdigit():
            qs = qs.filter(enrollments__school_class_id=int(p["school_class"]),
                           enrollments__status=EnrollmentStatus.ACTIVE)
        if p.get("branch", "").isdigit():
            qs = qs.filter(branch_id=int(p["branch"]))
        if _q(p):
            qs = qs.filter(Q(first_name__icontains=_q(p)) | Q(last_name__icontains=_q(p))
                           | Q(middle_name__icontains=_q(p)) | Q(phone__icontains=_q(p)))
        return qs

    def perform_create(self, serializer):
        data = self.enforce_branch(dict(serializer.validated_data))
        if data.get("school_class") is not None:
            self.check_class_branch(data["school_class"])
        serializer.instance = registry.create_student(
            organization=self.organization, user=self.request.user, data=data, request=self.request)


class StudentDetailView(_StudentBase, generics.RetrieveUpdateAPIView):
    serializer_class = SchoolStudentSerializer
    http_method_names = ["get", "patch", "head", "options"]
    permission_map = {"GET": roles.STUDENT_VIEW, "PATCH": roles.STUDENT_MANAGE}

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):
            return SchoolStudent.objects.none()
        return self.students()

    def perform_update(self, serializer):
        data = self.enforce_branch(dict(serializer.validated_data), current=serializer.instance)
        data = self.reject_branch_change(data, serializer.instance)
        serializer.instance = registry.update_student(
            student=serializer.instance, user=self.request.user,
            data=data, request=self.request)


class StudentGuardianCreateView(_StudentBase, APIView):
    permission_map = {"POST": roles.STUDENT_MANAGE}

    @extend_schema(request=GuardianInputSerializer, responses={201: SchoolStudentGuardianSerializer})
    def post(self, request, org_id, pk):
        student = self.get_student()
        serializer = GuardianInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        link = registry.link_guardian(student=student, user=request.user, request=request,
                                      **serializer.validated_data)
        return Response(SchoolStudentGuardianSerializer(link).data, status=status.HTTP_201_CREATED)


class StudentGuardianDeleteView(_StudentBase, APIView):
    permission_map = {"DELETE": roles.STUDENT_MANAGE}

    @extend_schema(responses={204: None})
    def delete(self, request, org_id, pk, guardian_id):
        registry.unlink_guardian(student=self.get_student(), guardian_id=guardian_id,
                                 user=request.user, request=request)
        return Response(status=status.HTTP_204_NO_CONTENT)


class StudentEnrollView(_StudentBase, APIView):
    permission_map = {"POST": roles.STUDENT_MANAGE}

    @extend_schema(request=SchoolEnrollInputSerializer, responses={201: SchoolEnrollmentSerializer})
    def post(self, request, org_id, pk):
        student = self.get_student()
        serializer = SchoolEnrollInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        self.check_class_branch(serializer.validated_data["school_class"])
        enrollment = registry.enroll_student(
            student=student, school_class=serializer.validated_data["school_class"],
            joined_on=serializer.validated_data.get("date"), user=request.user, request=request)
        return Response(SchoolEnrollmentSerializer(enrollment).data, status=status.HTTP_201_CREATED)


class StudentTransferView(_StudentBase, APIView):
    permission_map = {"POST": roles.STUDENT_MANAGE}

    @extend_schema(request=SchoolEnrollInputSerializer, responses={201: SchoolEnrollmentSerializer})
    def post(self, request, org_id, pk):
        student = self.get_student()
        serializer = SchoolEnrollInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        self.check_class_branch(serializer.validated_data["school_class"])
        enrollment = registry.transfer_student(
            student=student, school_class=serializer.validated_data["school_class"],
            on=serializer.validated_data.get("date"), user=request.user, request=request)
        return Response(SchoolEnrollmentSerializer(enrollment).data, status=status.HTTP_201_CREATED)


class StudentEnrollmentsView(_StudentBase, generics.ListAPIView):
    """O'quvchining sinflari tarixi."""

    serializer_class = SchoolEnrollmentSerializer
    permission_map = {"GET": roles.STUDENT_VIEW}
    pagination_class = None

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):
            return ClassEnrollment.objects.none()
        return ClassEnrollment.objects.filter(student=self.get_student()).select_related("school_class__level")


class ClassStudentsView(SchoolMixin, generics.ListAPIView):
    """Sinfdagi hozirgi o'quvchilar."""

    serializer_class = SchoolStudentSerializer
    permission_map = {"GET": roles.STUDENT_VIEW}

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):
            return SchoolStudent.objects.none()
        school_class = get_object_or_404(
            self.branch_scope(SchoolClass.objects.filter(organization=self.organization)), pk=self.kwargs["pk"])
        return self.branch_scope(SchoolStudent.objects.filter(
            organization=self.organization, enrollments__school_class=school_class,
            enrollments__status=EnrollmentStatus.ACTIVE,
        )).prefetch_related("guardian_links__guardian", "enrollments__school_class__level")


# --- Qabul arizalari --------------------------------------------------------------


class AdmissionListCreateView(SchoolMixin, generics.ListCreateAPIView):
    serializer_class = AdmissionSerializer
    permission_map = {"GET": roles.ADMISSION_VIEW, "POST": roles.ADMISSION_MANAGE}

    @extend_schema(parameters=[
        OpenApiParameter("status", str, enum=AdmissionStatus.values + ["open", "all"]),
        OpenApiParameter("year", int), OpenApiParameter("level", int), OpenApiParameter("q", str),
        OpenApiParameter("source", str, enum=LeadSource.values)])
    def get(self, request, *args, **kwargs):
        return super().get(request, *args, **kwargs)

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):
            return Admission.objects.none()
        qs = Admission.objects.filter(organization=self.organization).select_related("year", "level")
        p = self.request.query_params
        value = p.get("status", "open")
        if value == "open":
            qs = qs.filter(status__in=["new", "interview", "accepted"])
        elif value != "all":
            qs = qs.filter(status=value)
        if p.get("year", "").isdigit():
            qs = qs.filter(year_id=int(p["year"]))
        if p.get("level", "").isdigit():
            qs = qs.filter(level_id=int(p["level"]))
        if p.get("source") in LeadSource.values:
            qs = qs.filter(source=p["source"])
        if _q(p):
            qs = qs.filter(Q(first_name__icontains=_q(p)) | Q(last_name__icontains=_q(p))
                           | Q(guardian_name__icontains=_q(p)) | Q(guardian_phone__icontains=_q(p)))
        return qs

    def perform_create(self, serializer):
        serializer.instance = registry.create_admission(
            organization=self.organization, user=self.request.user,
            data=serializer.validated_data, request=self.request)


class AdmissionDetailView(SchoolMixin, generics.RetrieveUpdateAPIView):
    serializer_class = AdmissionSerializer
    http_method_names = ["get", "patch", "head", "options"]
    permission_map = {"GET": roles.ADMISSION_VIEW, "PATCH": roles.ADMISSION_MANAGE}

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):
            return Admission.objects.none()
        return Admission.objects.filter(organization=self.organization).select_related("year", "level")

    def perform_update(self, serializer):
        serializer.instance = registry.update_admission(
            admission=serializer.instance, user=self.request.user,
            data=serializer.validated_data, request=self.request)


class _AdmissionAction(SchoolMixin, APIView):
    def get_admission(self):
        return get_object_or_404(
            Admission.objects.filter(organization=self.organization).select_related("year", "level"),
            pk=self.kwargs["pk"])


class AdmissionStatusView(_AdmissionAction):
    permission_map = {"POST": roles.ADMISSION_MANAGE}

    @extend_schema(request=AdmissionStatusInputSerializer, responses=AdmissionSerializer)
    def post(self, request, org_id, pk):
        serializer = AdmissionStatusInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        admission = registry.change_admission_status(
            admission=self.get_admission(), status=data["status"], note=data.get("note", ""),
            interview_at=data.get("interview_at"), user=request.user, request=request)
        return Response(AdmissionSerializer(admission).data)


class AdmissionEnrollView(_AdmissionAction):
    permission_map = {"POST": roles.ADMISSION_MANAGE}

    @extend_schema(request=AdmissionEnrollSerializer, responses=AdmissionSerializer)
    def post(self, request, org_id, pk):
        serializer = AdmissionEnrollSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        self.check_class_branch(serializer.validated_data["school_class"])
        admission = registry.enroll_admission(
            admission=self.get_admission(), school_class=serializer.validated_data["school_class"],
            joined_on=serializer.validated_data.get("joined_on"), user=request.user, request=request)
        return Response(AdmissionSerializer(admission).data)


class ApplicationToAdmissionView(SchoolMixin, APIView):
    """Marketplace arizasini maktab qabul arizasiga aylantiradi (takrorlanmaydi: ikkinchi so'rov `200`)."""

    http_method_names = ["post", "options"]
    permission_map = {"POST": roles.ADMISSION_MANAGE}

    @extend_schema(request=ApplicationAdmissionSerializer, responses={200: AdmissionSerializer, 201: AdmissionSerializer})
    def post(self, request, org_id, pk):
        application = get_object_or_404(Application, pk=pk, organization=self.organization)
        serializer = ApplicationAdmissionSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        admission, created = marketplace_link.admission_from_application(
            application=application, data=serializer.validated_data, user=request.user, request=request)
        return Response(AdmissionSerializer(admission).data,
                        status=status.HTTP_201_CREATED if created else status.HTTP_200_OK)
