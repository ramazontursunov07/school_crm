"""Arizalar: foydalanuvchi e'longa ariza yuboradi, tashkilot uni ko'rib chiqadi."""

import re

from django.db import IntegrityError, transaction
from django.utils import timezone
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import generics, serializers, status
from rest_framework.exceptions import APIException, PermissionDenied, ValidationError
from rest_framework.generics import get_object_or_404
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.throttling import SimpleRateThrottle
from rest_framework.views import APIView

from apps.audit.services import log_action
from apps.organizations import roles
from apps.organizations.models import Membership
from apps.organizations.permissions import OrganizationScopedMixin

from .catalog import public_queryset
from .models import ACTIVE_APPLICATION_STATUSES, Application, ApplicationStatus

PHONE_RE = re.compile(r"^\+?\d{9,15}$")

# Tashkilot qo'ya oladigan holatlar va ruxsat etilgan o'tishlar.
OPERATOR_TRANSITIONS = {
    ApplicationStatus.NEW: {
        ApplicationStatus.CONTACTED,
        ApplicationStatus.ACCEPTED,
        ApplicationStatus.REJECTED,
    },
    ApplicationStatus.CONTACTED: {ApplicationStatus.ACCEPTED, ApplicationStatus.REJECTED},
}
OPERATOR_STATUSES = [
    ApplicationStatus.CONTACTED,
    ApplicationStatus.ACCEPTED,
    ApplicationStatus.REJECTED,
]


class ApplicationConflict(APIException):
    status_code = 409

    def __init__(self, code, detail):
        super().__init__(detail=detail, code=code)


class ApplicationCreateThrottle(SimpleRateThrottle):
    """Ariza yuborish: foydalanuvchi bo'yicha (spamga qarshi)."""

    scope = "application_create"

    def get_cache_key(self, request, view):
        if not request.user or not request.user.is_authenticated:
            return None
        return self.cache_format % {"scope": self.scope, "ident": request.user.pk}


# --- Serializerlar ---------------------------------------------------------


class ApplicationCreateSerializer(serializers.Serializer):
    name = serializers.CharField(min_length=2, max_length=100)
    phone = serializers.CharField(max_length=30)
    message = serializers.CharField(max_length=1000, required=False, allow_blank=True, default="")

    def validate_phone(self, value):
        phone = re.sub(r"[\s\-()]", "", value)
        if not PHONE_RE.match(phone):
            raise serializers.ValidationError("Telefon raqamini to'g'ri kiriting (masalan +998901234567).")
        return phone


class MyApplicationSerializer(serializers.ModelSerializer):
    listing_slug = serializers.CharField(source="listing.slug", read_only=True)
    listing_title = serializers.CharField(source="listing.title", read_only=True)
    organization_name = serializers.CharField(source="organization.name", read_only=True)

    class Meta:
        model = Application
        fields = [
            "id", "listing_slug", "listing_title", "organization_name", "name",
            "phone", "message", "status", "created_at", "updated_at",
        ]
        read_only_fields = fields


class OrgApplicationSerializer(serializers.ModelSerializer):
    listing_title = serializers.CharField(source="listing.title", read_only=True)

    class Meta:
        model = Application
        fields = [
            "id", "listing", "listing_title", "name", "phone", "message", "status",
            "handled_at", "created_at", "updated_at",
        ]
        read_only_fields = fields


class ApplicationStatusSerializer(serializers.Serializer):
    status = serializers.CharField(
        help_text="contacted, accepted yoki rejected"
    )

    def validate_status(self, value):
        if value not in [s.value for s in OPERATOR_STATUSES]:
            raise serializers.ValidationError(
                "Holat contacted, accepted yoki rejected bo'lishi kerak."
            )
        return value


# --- Qoidalar --------------------------------------------------------------


def create_application(*, listing, user, name, phone, message, request=None):
    # O'z tashkilotiga ariza yuborib bo'lmaydi.
    if Membership.objects.filter(
        user=user, organization_id=listing.organization_id, is_active=True
    ).exists():
        raise PermissionDenied(
            "O'z tashkilotingiz e'loniga ariza yuborib bo'lmaydi.", code="own_listing"
        )
    exists_error = ApplicationConflict(
        "application_exists",
        "Siz bu e'longa allaqachon ariza yuborgansiz. Tashkilot javobini kuting "
        "yoki avvalgi arizani qaytarib oling.",
    )
    try:
        with transaction.atomic():
            if Application.objects.filter(
                listing=listing, applicant=user, status__in=ACTIVE_APPLICATION_STATUSES
            ).exists():
                raise exists_error
            application = Application.objects.create(
                listing=listing,
                organization=listing.organization,
                applicant=user,
                name=name,
                phone=phone,
                message=message,
            )
    except IntegrityError:
        raise exists_error  # parallel so'rov bazadagi cheklovga urildi
    log_action(
        action="application.created",
        organization=listing.organization,
        actor=user,
        target=application,
        metadata={"listing": listing.pk},
        request=request,
    )
    from apps.notifications.services import notify_roles, safe_notify

    safe_notify(
        notify_roles, organization=listing.organization,
        roles=[roles.Role.OWNER, roles.Role.DIRECTOR, roles.Role.ADMIN], kind="application.received",
        title="Yangi ariza keldi", body=f"{name}: {listing.title}"[:500], target=application)
    return application


def _move(application_id, user, *, new_status, allowed_from, action, request):
    with transaction.atomic():
        application = (
            Application.objects.select_for_update()
            .select_related("listing", "organization")
            .get(pk=application_id)
        )
        old = application.status
        if old == new_status:
            return application  # takroriy so'rov: o'zgarish yo'q
        if old not in allowed_from:
            raise ApplicationConflict(
                "invalid_transition",
                "Arizaning hozirgi holatida bu amalni bajarib bo'lmaydi.",
            )
        application.status = new_status
        update = ["status", "updated_at"]
        if action == "application.status_changed":
            application.handled_by = user
            application.handled_at = timezone.now()
            update += ["handled_by", "handled_at"]
        application.save(update_fields=update)
    log_action(
        action=action,
        organization=application.organization,
        actor=user,
        target=application,
        metadata={"from": old, "to": new_status},
        request=request,
    )
    return application


def change_status(*, application, new_status, user, request=None):
    """Tashkilot arizani ko'rib chiqadi. Yakuniy holatlar (qabul/rad/qaytarilgan) o'zgarmaydi."""
    allowed_from = {old for old, targets in OPERATOR_TRANSITIONS.items() if new_status in targets}
    return _move(
        application.pk, user, new_status=new_status, allowed_from=allowed_from,
        action="application.status_changed", request=request,
    )


def withdraw_application(*, application, user, request=None):
    """Foydalanuvchi o'z arizasini qaytarib oladi (faqat ko'rib chiqilmagan/jarayondagi)."""
    return _move(
        application.pk, user, new_status=ApplicationStatus.WITHDRAWN,
        allowed_from=set(ACTIVE_APPLICATION_STATUSES),
        action="application.withdrawn", request=request,
    )


def _filter_status(queryset, params):
    value = params.get("status")
    if value:
        if value not in ApplicationStatus.values:
            raise ValidationError({"status": "Noto'g'ri holat."})
        queryset = queryset.filter(status=value)
    return queryset


# --- Foydalanuvchi tomoni --------------------------------------------------


class ApplicationCreateView(APIView):
    """E'longa ariza yuborish (faqat kirgan foydalanuvchi, faqat nashr etilgan e'lon)."""

    permission_classes = [IsAuthenticated]
    throttle_classes = [ApplicationCreateThrottle]

    @extend_schema(request=ApplicationCreateSerializer, responses={201: MyApplicationSerializer})
    def post(self, request, slug):
        listing = get_object_or_404(public_queryset(), slug=slug)
        serializer = ApplicationCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        application = create_application(
            listing=listing, user=request.user, request=request, **serializer.validated_data
        )
        return Response(MyApplicationSerializer(application).data, status=status.HTTP_201_CREATED)


class MyApplicationListView(generics.ListAPIView):
    permission_classes = [IsAuthenticated]
    serializer_class = MyApplicationSerializer

    @extend_schema(parameters=[OpenApiParameter("status", str, enum=ApplicationStatus.values)])
    def get(self, request, *args, **kwargs):
        return super().get(request, *args, **kwargs)

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):
            return Application.objects.none()
        queryset = Application.objects.filter(applicant=self.request.user).select_related(
            "listing", "organization"
        )
        return _filter_status(queryset, self.request.query_params)


class MyApplicationWithdrawView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(request=None, responses=MyApplicationSerializer)
    def post(self, request, pk):
        application = get_object_or_404(Application, pk=pk, applicant=request.user)
        application = withdraw_application(
            application=application, user=request.user, request=request
        )
        return Response(MyApplicationSerializer(application).data)


# --- Tashkilot tomoni ------------------------------------------------------


class _OrgApplicationBase(OrganizationScopedMixin):
    # Arizalarni ko'rish CRM obunasiga bog'liq emas.
    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):
            return Application.objects.none()
        return Application.objects.filter(organization=self.organization).select_related("listing")


class OrgApplicationListView(_OrgApplicationBase, generics.ListAPIView):
    serializer_class = OrgApplicationSerializer
    permission_map = {"GET": roles.APPLICATION_VIEW}

    @extend_schema(
        parameters=[
            OpenApiParameter("status", str, enum=ApplicationStatus.values),
            OpenApiParameter("listing", int, description="E'lon ID'si bo'yicha"),
        ]
    )
    def get(self, request, *args, **kwargs):
        return super().get(request, *args, **kwargs)

    def get_queryset(self):
        queryset = _filter_status(super().get_queryset(), self.request.query_params)
        listing = self.request.query_params.get("listing")
        if listing:
            if not listing.isdigit():
                raise ValidationError({"listing": "Son kiriting."})
            queryset = queryset.filter(listing_id=int(listing))
        return queryset


class OrgApplicationDetailView(_OrgApplicationBase, generics.RetrieveAPIView):
    serializer_class = OrgApplicationSerializer
    permission_map = {"GET": roles.APPLICATION_VIEW}


class OrgApplicationStatusView(_OrgApplicationBase, APIView):
    permission_map = {"POST": roles.APPLICATION_MANAGE}

    @extend_schema(request=ApplicationStatusSerializer, responses=OrgApplicationSerializer)
    def post(self, request, org_id, pk):
        application = get_object_or_404(self.get_queryset(), pk=pk)
        serializer = ApplicationStatusSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        application = change_status(
            application=application,
            new_status=serializer.validated_data["status"],
            user=request.user,
            request=request,
        )
        return Response(OrgApplicationSerializer(application).data)
