from django.db import IntegrityError, transaction
from django.db.models import OuterRef, Q, Subquery
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import generics, mixins, status, viewsets
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.generics import get_object_or_404
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.audit.services import log_action
from apps.billing import services as billing

from . import roles, services, transfers
from .models import Branch, BranchTransfer, Invitation, Membership, Organization
from .permissions import OrganizationScopedMixin
from .serializers import (
    AcceptInvitationSerializer,
    AdminPermissionsSerializer,
    BranchSerializer,
    BranchTransferInputSerializer,
    BranchTransferSerializer,
    InvitationCreateSerializer,
    InvitationSerializer,
    MemberSerializer,
    MemberUpdateSerializer,
    OrganizationSerializer,
)
from .throttles import InvitationAcceptThrottle


def _changes(instance, validated_data):
    return {
        field: {"old": getattr(instance, field), "new": value}
        for field, value in validated_data.items()
        if getattr(instance, field) != value
    }


class OrganizationListCreateView(generics.ListCreateAPIView):
    """Foydalanuvchi a'zo bo'lgan tashkilotlar; yangi tashkilot yaratish."""

    serializer_class = OrganizationSerializer
    permission_classes = [IsAuthenticated]

    def get_queryset(self):
        my_role = Membership.objects.filter(
            organization=OuterRef("pk"), user=self.request.user, is_active=True
        ).values("role")[:1]
        return Organization.objects.annotate(my_role=Subquery(my_role)).filter(
            my_role__isnull=False
        )

    def perform_create(self, serializer):
        data = serializer.validated_data
        organization = services.create_organization(
            user=self.request.user,
            name=data["name"],
            type=data["type"],
            country=data["country"],
            request=self.request,
        )
        organization.my_role = roles.Role.OWNER
        serializer.instance = organization


class OrganizationDetailView(OrganizationScopedMixin, generics.RetrieveUpdateAPIView):
    serializer_class = OrganizationSerializer
    http_method_names = ["get", "patch", "head", "options"]
    permission_map = {"GET": roles.ORG_VIEW, "PATCH": roles.ORG_MANAGE}
    allow_inactive_org = True

    def get_object(self):
        organization = self.organization
        organization.my_role = self.membership.role
        return organization

    def perform_update(self, serializer):
        if "type" in serializer.validated_data and serializer.validated_data["type"] != serializer.instance.type \
                and self.membership.role != roles.Role.OWNER:
            raise PermissionDenied(
                "Tashkilot turini faqat egasi o'zgartira oladi.", code="owner_only"
            )
        changes = _changes(serializer.instance, serializer.validated_data)
        serializer.save()
        if changes:
            log_action(
                action="organization.updated",
                organization=self.organization,
                actor=self.request.user,
                target=self.organization,
                metadata={"changes": changes},
                request=self.request,
            )


class AdminPermissionsView(OrganizationScopedMixin, APIView):
    """Direktor (yoki egasi) administratordan qaysi ruxsatlarni olib qo'yishini belgilaydi."""

    http_method_names = ["get", "put", "head", "options"]
    permission_map = {"GET": roles.ORG_MANAGE, "PUT": roles.ORG_MANAGE}

    def _data(self, organization):
        return {"denied": sorted(organization.admin_denied_permissions or []),
                "delegable": sorted(roles.ADMIN_DELEGABLE)}

    @extend_schema(responses=AdminPermissionsSerializer)
    def get(self, request, org_id):
        return Response(AdminPermissionsSerializer(self._data(self.organization)).data)

    @extend_schema(request=AdminPermissionsSerializer, responses=AdminPermissionsSerializer)
    @transaction.atomic
    def put(self, request, org_id):
        ser = AdminPermissionsSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        organization = Organization.objects.select_for_update().get(pk=self.organization.pk)
        old = sorted(organization.admin_denied_permissions or [])
        new = sorted(set(ser.validated_data["denied"]))
        if old != new:
            organization.admin_denied_permissions = new
            organization.save(update_fields=["admin_denied_permissions", "updated_at"])
            log_action(
                action="organization.admin_permissions_changed", organization=organization,
                actor=request.user, target=organization,
                metadata={"denied": {"old": old, "new": new}}, request=request)
        return Response(AdminPermissionsSerializer(self._data(organization)).data)


class BranchViewSet(
    OrganizationScopedMixin,
    mixins.ListModelMixin,
    mixins.CreateModelMixin,
    mixins.RetrieveModelMixin,
    mixins.UpdateModelMixin,
    viewsets.GenericViewSet,
):
    """Filiallar. O'chirish yo'q: filial `is_active=false` qilinadi, chunki
    keyingi bosqichlarda unga guruh, to'lov va hokazo bog'lanadi."""

    serializer_class = BranchSerializer
    http_method_names = ["get", "post", "patch", "head", "options"]
    permission_map = {
        "GET": roles.BRANCH_VIEW,
        "POST": roles.BRANCH_MANAGE,
        "PATCH": roles.BRANCH_MANAGE,
    }

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):
            return Branch.objects.none()
        return Branch.objects.filter(organization=self.organization)

    def _check_branch_limit(self):
        billing.ensure_within_limit(
            self.organization,
            kind="branches",
            current=lambda: Branch.objects.filter(
                organization=self.organization, is_active=True
            ).count(),
        )

    def perform_create(self, serializer):
        if self.forced_branch_id:
            raise PermissionDenied(
                "Filial ochish faqat filialga biriktirilmagan xodimga ruxsat etiladi.", code="branch_forbidden"
            )
        try:
            with transaction.atomic():
                if serializer.validated_data.get("is_active", True):
                    self._check_branch_limit()
                branch = serializer.save(organization=self.organization)
        except IntegrityError:
            raise ValidationError({"name": ["Bu nomli filial allaqachon mavjud."]})
        log_action(
            action="branch.created",
            organization=self.organization,
            actor=self.request.user,
            target=branch,
            metadata={"name": branch.name},
            request=self.request,
        )

    def perform_update(self, serializer):
        if self.forced_branch_id and serializer.instance.pk != self.forced_branch_id:
            raise PermissionDenied("Siz faqat o'z filialingizni o'zgartira olasiz.", code="branch_forbidden")
        changes = _changes(serializer.instance, serializer.validated_data)
        try:
            with transaction.atomic():
                if serializer.validated_data.get("is_active") is True and not serializer.instance.is_active:
                    self._check_branch_limit()
                branch = serializer.save()
        except IntegrityError:
            raise ValidationError({"name": ["Bu nomli filial allaqachon mavjud."]})
        if changes:
            log_action(
                action="branch.updated",
                organization=self.organization,
                actor=self.request.user,
                target=branch,
                metadata={"changes": changes},
                request=self.request,
            )


class MemberViewSet(
    OrganizationScopedMixin,
    mixins.ListModelMixin,
    mixins.RetrieveModelMixin,
    viewsets.GenericViewSet,
):
    serializer_class = MemberSerializer
    http_method_names = ["get", "patch", "head", "options"]
    permission_map = {
        "GET": roles.MEMBERS_VIEW,
        "PATCH": roles.MEMBERS_MANAGE,
    }
    # Obuna tekshiruvi services.update_membership ichida: xodimning kirishini
    # yopish obunasiz ham mumkin.
    subscription_exempt_methods = ("PATCH",)

    def get_serializer_context(self):
        ctx = super().get_serializer_context()
        membership = getattr(self, "membership", None)
        ctx["hide_contacts"] = membership is not None and membership.role == roles.Role.TEACHER
        ctx["viewer_id"] = self.request.user.pk
        return ctx

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):
            return Membership.objects.none()
        qs = Membership.objects.filter(organization=self.organization).select_related(
            "user", "branch"
        )
        # Filialga biriktirilgan xodim faqat o'z filiali xodimlarini ko'radi.
        return self.branch_scope(qs)

    @extend_schema(request=MemberUpdateSerializer, responses=MemberSerializer)
    def partial_update(self, request, *args, **kwargs):
        target = self.get_object()
        serializer = MemberUpdateSerializer(
            data=request.data, context=self.get_serializer_context()
        )
        serializer.is_valid(raise_exception=True)
        target = services.update_membership(
            target=target,
            actor_membership=self.membership,
            changes=serializer.validated_data,
            request=request,
        )
        return Response(MemberSerializer(target).data)


class InvitationViewSet(
    OrganizationScopedMixin,
    mixins.ListModelMixin,
    mixins.CreateModelMixin,
    mixins.DestroyModelMixin,
    viewsets.GenericViewSet,
):
    """Xodimlarni taklif qilish. DELETE taklifni bekor qiladi."""

    serializer_class = InvitationSerializer
    http_method_names = ["get", "post", "delete", "head", "options"]
    permission_map = {
        "GET": roles.MEMBERS_INVITE,
        "POST": roles.MEMBERS_INVITE,
        "DELETE": roles.MEMBERS_INVITE,
    }
    # Taklifni bekor qilish (kirishni yopish) obunasiz ham mumkin.
    subscription_exempt_methods = ("DELETE",)

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):
            return Invitation.objects.none()
        return self.branch_scope(Invitation.objects.filter(organization=self.organization))

    @extend_schema(request=InvitationCreateSerializer, responses=InvitationSerializer)
    def create(self, request, *args, **kwargs):
        serializer = InvitationCreateSerializer(
            data=request.data, context=self.get_serializer_context()
        )
        serializer.is_valid(raise_exception=True)
        # Filialga biriktirilgan xodim faqat o'z filialiga taklif qila oladi
        # (filial ko'rsatilmasa o'z filiali qo'yiladi, butun tashkilotga emas).
        data = self.enforce_branch(dict(serializer.validated_data))
        invitation, raw_token = services.create_invitation(
            organization=self.organization,
            inviter_membership=self.membership,
            email=data["email"],
            phone=data["phone"],
            role=data["role"],
            branch=data["branch"],
            request=request,
        )
        # Xom token faqat shu javobda ko'rinadi, keyin tiklab bo'lmaydi.
        # Email/SMS orqali yuborish 8-bosqichda qo'shiladi.
        body = {**InvitationSerializer(invitation).data, "token": raw_token}
        return Response(body, status=status.HTTP_201_CREATED)

    def perform_destroy(self, instance):
        services.revoke_invitation(
            invitation=instance, actor_membership=self.membership, request=self.request
        )


class AcceptInvitationView(APIView):
    permission_classes = [IsAuthenticated]
    throttle_classes = [InvitationAcceptThrottle]

    @extend_schema(
        request=AcceptInvitationSerializer, responses=OrganizationSerializer
    )
    def post(self, request):
        serializer = AcceptInvitationSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        membership = services.accept_invitation(
            user=request.user,
            raw_token=serializer.validated_data["token"],
            request=request,
        )
        organization = membership.organization
        organization.my_role = membership.role
        return Response(OrganizationSerializer(organization).data)


class MemberBranchTransferView(OrganizationScopedMixin, APIView):
    """Xodimni boshqa filialga o'tkazish (sabab va tarix bilan)."""

    http_method_names = ["post", "options"]
    permission_map = {"POST": roles.BRANCH_TRANSFER}

    @extend_schema(request=BranchTransferInputSerializer, responses={201: BranchTransferSerializer})
    def post(self, request, org_id, pk):
        member = get_object_or_404(Membership.objects.filter(organization=self.organization), pk=pk)
        data = BranchTransferInputSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        transfer = transfers.transfer_branch(
            kind=BranchTransfer.Kind.MEMBER,
            obj=member,
            to_branch_id=data.validated_data["to_branch"],
            reason=data.validated_data["reason"],
            actor_membership=self.membership,
            name=str(member.user),
            request=request,
            check=transfers.check_member_transfer(self.membership),
        )
        return Response(BranchTransferSerializer(transfer).data, status=status.HTTP_201_CREATED)


class BranchTransferListView(OrganizationScopedMixin, generics.ListAPIView):
    """Filial o'tkazishlar tarixi: `?kind=`, `?target=<id>`, `?branch=<id>` (kirish yoki chiqish filiali)."""

    serializer_class = BranchTransferSerializer
    permission_map = {"GET": roles.BRANCH_TRANSFER}

    @extend_schema(parameters=[
        OpenApiParameter("kind", str), OpenApiParameter("target", int), OpenApiParameter("branch", int)])
    def get(self, request, *args, **kwargs):
        return super().get(request, *args, **kwargs)

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):
            return BranchTransfer.objects.none()
        qs = BranchTransfer.objects.filter(organization=self.organization).select_related(
            "from_branch", "to_branch"
        )
        p = self.request.query_params
        if p.get("kind") in BranchTransfer.Kind.values:
            qs = qs.filter(kind=p["kind"])
        if p.get("target", "").isdigit():
            qs = qs.filter(target_id=int(p["target"]))
        if p.get("branch", "").isdigit():
            b = int(p["branch"])
            qs = qs.filter(Q(from_branch_id=b) | Q(to_branch_id=b))
        return qs
