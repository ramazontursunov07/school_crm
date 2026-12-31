from django.db.models import Q
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import generics, status
from rest_framework.exceptions import NotFound, PermissionDenied
from rest_framework.generics import get_object_or_404
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.marketplace.models import Application
from apps.organizations import roles, transfers
from apps.organizations.models import BranchTransfer, Organization
from apps.organizations.serializers import BranchTransferInputSerializer, BranchTransferSerializer
from apps.organizations.permissions import OrganizationScopedMixin

from . import services
from .models import Enrollment, EnrollmentStatus, Guardian, Lead, Student, StudentStatus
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

    # Filialga biriktirilgan xodim faqat o'z filiali o'quvchilari/ota-onalarini ko'radi.
    def students(self):
        return self.branch_scope(Student.objects.filter(organization=self.organization))

    def guardians(self):
        qs = Guardian.objects.filter(organization=self.organization)
        branch_id = self.forced_branch_id
        if branch_id:
            # O'z filiali o'quvchisiga bog'langan yoki hali hech kimga bog'lanmagan ota-ona.
            qs = qs.filter(Q(student_links__student__branch_id=branch_id)
                           | Q(student_links__isnull=True)).distinct()
        return qs


class PayrollMixin(OrganizationScopedMixin):
    """Ish haqi va xarajatlar: o'quv markazi ham, xususiy maktab ham foydalanadi.

    Hisoblash qismi tashkilot turiga qarab farqlanadi (`apps.crm.salary.calculate`)."""

    def check_permissions(self, request):
        super().check_permissions(request)
        if self.organization.type not in (Organization.Type.LEARNING_CENTER, Organization.Type.PRIVATE_SCHOOL):
            raise PermissionDenied("Bu bo'lim bu tashkilot turi uchun mavjud emas.", code="unsupported_org_type")


def _q(params):
    return (params.get("q") or "").strip()[:100]


# --- O'quvchilar ---------------------------------------------------------------


class StudentListCreateView(CrmMixin, generics.ListCreateAPIView):
    serializer_class = StudentSerializer
    permission_map = {"GET": roles.STUDENT_VIEW, "POST": roles.STUDENT_MANAGE}

    @extend_schema(parameters=[
        OpenApiParameter("status", str, enum=StudentStatus.values),
        OpenApiParameter("branch", int), OpenApiParameter("q", str),
        OpenApiParameter("group", int), OpenApiParameter("course", int)])
    def get(self, request, *args, **kwargs):
        return super().get(request, *args, **kwargs)

    def get_queryset(self):
        qs = self.students().prefetch_related(
            "guardian_links__guardian"
        )
        p = self.request.query_params
        if p.get("status"):
            qs = qs.filter(status=p["status"])
        else:
            qs = qs.exclude(status=StudentStatus.ARCHIVED)
        if p.get("branch", "").isdigit():
            qs = qs.filter(branch_id=int(p["branch"]))
        # Guruh/kurs bo'yicha — faqat hozir shu guruhda o'qiyotganlar (chiqib ketganlar kirmaydi).
        active = {"enrollments__status": EnrollmentStatus.ACTIVE}
        if p.get("group", "").isdigit():
            qs = qs.filter(enrollments__group_id=int(p["group"]), **active).distinct()
        if p.get("course", "").isdigit():
            qs = qs.filter(enrollments__group__course_id=int(p["course"]), **active).distinct()
        if _q(p):
            qs = qs.filter(Q(first_name__icontains=_q(p)) | Q(last_name__icontains=_q(p))
                           | Q(phone__icontains=_q(p)))
        return qs

    def perform_create(self, serializer):
        data = self.enforce_branch(dict(serializer.validated_data))
        data["status"] = StudentStatus.ACTIVE
        serializer.instance = services.create_student(
            organization=self.organization, user=self.request.user, data=data, request=self.request)


class StudentDetailView(CrmMixin, generics.RetrieveUpdateAPIView):
    serializer_class = StudentSerializer
    http_method_names = ["get", "patch", "head", "options"]
    permission_map = {"GET": roles.STUDENT_VIEW, "PATCH": roles.STUDENT_MANAGE}

    def get_queryset(self):
        return self.students().prefetch_related(
            "guardian_links__guardian")

    def perform_update(self, serializer):
        data = self.enforce_branch(dict(serializer.validated_data), current=serializer.instance)
        data = self.reject_branch_change(data, serializer.instance)
        services.update_student(student=serializer.instance, user=self.request.user,
                                data=data, request=self.request)

    def update(self, request, *args, **kwargs):
        super().update(request, *args, **kwargs)
        return Response(StudentSerializer(self.get_queryset().get(pk=kwargs["pk"])).data)


def _check_student_transfer(student, to_branch):
    """Faol guruhi boshqa filialda qolgan o'quvchini o'tkazib bo'lmaydi: avval guruhdan chiqariladi
    (chiqish tarixi saqlanadi)."""
    blocking = Enrollment.objects.filter(student=student, status=EnrollmentStatus.ACTIVE).exclude(
        group__branch__isnull=True).exclude(group__branch_id=to_branch.pk)
    if blocking.exists():
        raise services.CrmConflict(
            "has_active_enrollments",
            "O'quvchi boshqa filial guruhlarida o'qiyapti. Avval ularni tark ettiring.")


class StudentBranchTransferView(CrmMixin, APIView):
    """O'quvchini boshqa filialga o'tkazish (faqat egasi/direktor; sabab, tarix va audit bilan)."""

    http_method_names = ["post", "options"]
    permission_map = {"POST": roles.BRANCH_TRANSFER}

    @extend_schema(request=BranchTransferInputSerializer, responses={201: BranchTransferSerializer})
    def post(self, request, org_id, pk):
        student = get_object_or_404(self.students(), pk=pk)
        data = BranchTransferInputSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        transfer = transfers.transfer_branch(
            kind=BranchTransfer.Kind.STUDENT, obj=student,
            to_branch_id=data.validated_data["to_branch"], reason=data.validated_data["reason"],
            actor_membership=self.membership, name=str(student), request=request,
            check=_check_student_transfer)
        return Response(BranchTransferSerializer(transfer).data, status=status.HTTP_201_CREATED)


class StudentGuardianListView(CrmMixin, APIView):
    http_method_names = ["post", "options"]
    permission_map = {"POST": roles.STUDENT_MANAGE}

    @extend_schema(request=LinkGuardianSerializer, responses={201: StudentGuardianSerializer})
    def post(self, request, org_id, pk):
        student = get_object_or_404(self.students(), pk=pk)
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
        student = get_object_or_404(self.students(), pk=pk)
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
        qs = self.guardians().prefetch_related("student_links")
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
        return self.guardians().prefetch_related("student_links")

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
        qs = self.branch_scope(Lead.objects.filter(organization=self.organization))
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
        data = self.enforce_branch(dict(serializer.validated_data))
        data["status"] = "new"
        serializer.instance = services.create_lead(
            organization=self.organization, user=self.request.user, data=data, request=self.request)


class LeadDetailView(CrmMixin, generics.RetrieveUpdateAPIView):
    serializer_class = LeadSerializer
    http_method_names = ["get", "patch", "head", "options"]
    permission_map = {"GET": roles.LEAD_VIEW, "PATCH": roles.LEAD_MANAGE}

    def get_queryset(self):
        return self.branch_scope(Lead.objects.filter(organization=self.organization))

    def perform_update(self, serializer):
        data = self.enforce_branch(dict(serializer.validated_data), current=serializer.instance)
        serializer.instance = services.update_lead(
            lead=serializer.instance, user=self.request.user,
            data=data, request=self.request)


class LeadConvertView(CrmMixin, APIView):
    http_method_names = ["post", "options"]
    permission_map = {"POST": roles.STUDENT_MANAGE}

    @extend_schema(request=ConvertLeadSerializer, responses={201: StudentSerializer})
    def post(self, request, org_id, pk):
        lead = get_object_or_404(self.branch_scope(Lead.objects.filter(organization=self.organization)), pk=pk)
        data = ConvertLeadSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        values = self.enforce_branch(dict(data.validated_data), current=lead)
        _, student = services.convert_lead(
            lead=lead, user=request.user, data=values, request=request)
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
        if lead.branch_id is None and self.forced_branch_id:
            # Filialga biriktirilgan xodim yaratgan mijoz o'z filialiga tegishli bo'ladi.
            lead.branch_id = self.forced_branch_id
            lead.save(update_fields=["branch", "updated_at"])
        return Response(LeadSerializer(lead).data,
                        status=status.HTTP_201_CREATED if created else status.HTTP_200_OK)


# --- Kurslar, guruhlar, qabul ----------------------------------------------------

from django.db.models import Count  # noqa: E402

from .models import Course, Enrollment, EnrollmentStatus, Group, GroupStatus  # noqa: E402
from .serializers import (  # noqa: E402
    CourseSerializer,
    EnrollInputSerializer,
    EnrollmentSerializer,
    GroupSerializer,
    LeaveInputSerializer,
    TransferInputSerializer,
)


class CourseListCreateView(CrmMixin, generics.ListCreateAPIView):
    serializer_class = CourseSerializer
    permission_map = {"GET": roles.COURSE_VIEW, "POST": roles.COURSE_MANAGE}

    @extend_schema(parameters=[OpenApiParameter("active", bool), OpenApiParameter("q", str),
                               OpenApiParameter("branch", int)])
    def get(self, request, *args, **kwargs):
        return super().get(request, *args, **kwargs)

    def courses(self):
        """Filialga biriktirilgan xodim: barcha filiallar uchun kurslar va o'z filiali kurslari."""
        qs = Course.objects.filter(organization=self.organization)
        fb = self.forced_branch_id
        return qs.filter(Q(branch__isnull=True) | Q(branch_id=fb)) if fb else qs

    def get_queryset(self):
        qs = self.courses()
        p = self.request.query_params
        if p.get("active") in ("1", "true"):
            qs = qs.filter(is_active=True)
        if p.get("branch", "").isdigit():
            qs = qs.filter(branch_id=int(p["branch"]))
        if _q(p):
            qs = qs.filter(name__icontains=_q(p))
        return qs

    def perform_create(self, serializer):
        serializer.instance = services.create_course(
            organization=self.organization, user=self.request.user,
            data=self.enforce_branch(dict(serializer.validated_data)), request=self.request)


class CourseDetailView(CrmMixin, generics.RetrieveUpdateAPIView):
    serializer_class = CourseSerializer
    http_method_names = ["get", "patch", "head", "options"]
    permission_map = {"GET": roles.COURSE_VIEW, "PATCH": roles.COURSE_MANAGE}

    def get_queryset(self):
        fb = self.forced_branch_id
        qs = Course.objects.filter(organization=self.organization)
        return qs.filter(Q(branch__isnull=True) | Q(branch_id=fb)) if fb else qs

    def perform_update(self, serializer):
        fb = self.forced_branch_id
        if fb and serializer.instance.branch_id != fb:
            # Hamma filial uchun umumiy kursni faqat egasi/direktor/filialsiz xodim o'zgartiradi.
            raise PermissionDenied("Siz faqat o'z filialingiz kursini o'zgartira olasiz.", code="branch_forbidden")
        data = self.enforce_branch(dict(serializer.validated_data), current=serializer.instance)
        serializer.instance = services.update_course(
            course=serializer.instance, user=self.request.user, data=data, request=self.request)


class _GroupScopeMixin(CrmMixin):
    """O'qituvchi faqat o'z guruhlarini ko'radi; boshqalar tashkilotning hammasini."""

    def groups(self):
        qs = self.branch_scope(
            Group.objects.filter(organization=self.organization).select_related("course", "teacher"))
        if self.membership.role == roles.Role.TEACHER:
            qs = qs.filter(teacher=self.request.user)
        return qs.annotate(
            students_count=Count("enrollments", filter=Q(enrollments__status=EnrollmentStatus.ACTIVE))
        ).order_by("name", "id")


class GroupListCreateView(_GroupScopeMixin, generics.ListCreateAPIView):
    serializer_class = GroupSerializer
    permission_map = {"GET": roles.GROUP_VIEW, "POST": roles.GROUP_MANAGE}

    @extend_schema(parameters=[
        OpenApiParameter("status", str, enum=GroupStatus.values), OpenApiParameter("course", int),
        OpenApiParameter("teacher", int), OpenApiParameter("branch", int), OpenApiParameter("q", str)])
    def get(self, request, *args, **kwargs):
        return super().get(request, *args, **kwargs)

    def get_queryset(self):
        qs = self.groups()
        p = self.request.query_params
        if p.get("status"):
            qs = qs.filter(status=p["status"])
        else:
            qs = qs.exclude(status=GroupStatus.ARCHIVED)
        for key in ("course", "teacher", "branch"):
            if p.get(key, "").isdigit():
                qs = qs.filter(**{f"{key}_id": int(p[key])})
        if _q(p):
            qs = qs.filter(name__icontains=_q(p))
        return qs

    def perform_create(self, serializer):
        group = services.create_group(
            organization=self.organization, user=self.request.user,
            data=dict(self.enforce_branch(dict(serializer.validated_data)), status=GroupStatus.PLANNED),
            request=self.request)
        serializer.instance = self.groups().get(pk=group.pk)


class GroupDetailView(_GroupScopeMixin, generics.RetrieveUpdateAPIView):
    serializer_class = GroupSerializer
    http_method_names = ["get", "patch", "head", "options"]
    permission_map = {"GET": roles.GROUP_VIEW, "PATCH": roles.GROUP_MANAGE}

    def get_queryset(self):
        return self.groups()

    def perform_update(self, serializer):
        data = self.enforce_branch(dict(serializer.validated_data), current=serializer.instance)
        services.update_group(group=serializer.instance, user=self.request.user,
                              data=data, request=self.request)

    def update(self, request, *args, **kwargs):
        super().update(request, *args, **kwargs)
        return Response(GroupSerializer(self.groups().get(pk=kwargs["pk"])).data)


class GroupEnrollmentListView(_GroupScopeMixin, APIView):
    permission_map = {"GET": roles.GROUP_VIEW, "POST": roles.GROUP_MANAGE}
    http_method_names = ["get", "post", "head", "options"]

    @extend_schema(parameters=[OpenApiParameter("status", str, enum=EnrollmentStatus.values)],
                   responses=EnrollmentSerializer(many=True))
    def get(self, request, org_id, pk):
        group = get_object_or_404(self.groups(), pk=pk)
        qs = Enrollment.objects.filter(group=group).select_related("student", "group__course")
        qs = qs.filter(status=request.query_params.get("status") or EnrollmentStatus.ACTIVE)
        return Response(EnrollmentSerializer(qs, many=True).data)

    @extend_schema(request=EnrollInputSerializer, responses={201: EnrollmentSerializer})
    def post(self, request, org_id, pk):
        group = get_object_or_404(self.groups(), pk=pk)
        data = EnrollInputSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        student = get_object_or_404(self.students(), pk=data.validated_data["student"])
        enrollment = services.enroll_student(
            group=group, student=student, user=request.user, request=request,
            joined_at=data.validated_data.get("joined_at"),
            price_monthly=data.validated_data.get("price_monthly"))
        enrollment = Enrollment.objects.select_related("student", "group__course").get(pk=enrollment.pk)
        return Response(EnrollmentSerializer(enrollment).data, status=status.HTTP_201_CREATED)


class EnrollmentLeaveView(_GroupScopeMixin, APIView):
    http_method_names = ["post", "options"]
    permission_map = {"POST": roles.GROUP_MANAGE}

    @extend_schema(request=LeaveInputSerializer, responses=EnrollmentSerializer)
    def post(self, request, org_id, pk, enrollment_id):
        group = get_object_or_404(self.groups(), pk=pk)
        enrollment = get_object_or_404(Enrollment, pk=enrollment_id, group=group)
        data = LeaveInputSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        enrollment = services.leave_group(enrollment=enrollment, user=request.user,
                                          reason=data.validated_data["reason"], request=request)
        enrollment = Enrollment.objects.select_related("student", "group__course").get(pk=enrollment.pk)
        return Response(EnrollmentSerializer(enrollment).data)


class EnrollmentTransferView(_GroupScopeMixin, APIView):
    """O'quvchini guruhdan guruhga o'tkazish (tarix `transferred_from` bilan saqlanadi)."""

    http_method_names = ["post", "options"]
    permission_map = {"POST": roles.GROUP_MANAGE}

    @extend_schema(request=TransferInputSerializer, responses={201: EnrollmentSerializer})
    def post(self, request, org_id, pk, enrollment_id):
        group = get_object_or_404(self.groups(), pk=pk)
        enrollment = get_object_or_404(Enrollment.objects.select_related("student"), pk=enrollment_id, group=group)
        data = TransferInputSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        d = data.validated_data
        to_group = get_object_or_404(self.groups(), pk=d["to_group"])
        kwargs = {"price_monthly": d["price_monthly"]} if "price_monthly" in d else {}
        new = services.transfer_student(enrollment=enrollment, to_group=to_group, user=request.user,
                                        reason=d["reason"], joined_at=d.get("joined_at"), request=request, **kwargs)
        new = Enrollment.objects.select_related("student", "group__course").get(pk=new.pk)
        return Response(EnrollmentSerializer(new).data, status=status.HTTP_201_CREATED)


class StudentEnrollmentListView(CrmMixin, APIView):
    """O'quvchining guruhlari (hozirgi va tarixi)."""

    http_method_names = ["get", "head", "options"]
    permission_map = {"GET": roles.STUDENT_VIEW}

    @extend_schema(responses=EnrollmentSerializer(many=True))
    def get(self, request, org_id, pk):
        student = get_object_or_404(self.students(), pk=pk)
        qs = self.branch_scope(Enrollment.objects.filter(student=student), "group__branch_id").select_related(
            "student", "group__course")
        return Response(EnrollmentSerializer(qs, many=True).data)
