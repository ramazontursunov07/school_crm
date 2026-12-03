from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import generics, status
from rest_framework.exceptions import ValidationError
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.organizations import roles
from apps.organizations.models import Organization
from apps.organizations.permissions import OrganizationScopedMixin

from . import providers, services
from .models import Plan, SubscriptionInvoice, SubscriptionPayment
from .serializers import (
    CheckoutSerializer,
    InvoiceSerializer,
    PaymentSerializer,
    RenewSerializer,
    PlanSerializer,
    StartTrialSerializer,
    SubscriptionSerializer,
    SubscriptionStateSerializer,
)
from .throttles import CatalogThrottle, InvoiceCreateThrottle, WebhookThrottle


def sellable_plans():
    """Narxlar sahifasida ko'rinadigan tariflar."""
    return Plan.objects.filter(is_active=True, is_public=True)


class BillingMixin(OrganizationScopedMixin):
    # Obunasi tugagan tashkilot ham tarif tanlay, to'lay va bekor qila olishi kerak.
    allow_without_subscription = True


class PublicCatalogMixin:
    # Narxlar sahifasi kirishsiz ochiq. Autentifikatsiya o'chirilgan, shunda
    # eskirgan token yoki cookie ro'yxatni buzmaydi.
    authentication_classes = []
    permission_classes = [AllowAny]
    throttle_classes = [CatalogThrottle]
    serializer_class = PlanSerializer


class PlanListView(PublicCatalogMixin, generics.ListAPIView):
    """Sotuvdagi ochiq tariflar. `?organization_type=learning_center` bilan
    shu turga mos (va barcha turlar uchun) tariflar chiqadi."""

    pagination_class = None  # tariflar kam: oddiy ro'yxat

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):
            return Plan.objects.none()
        queryset = sellable_plans()
        org_type = self.request.query_params.get("organization_type")
        if org_type:
            if org_type not in Organization.Type.values:
                raise ValidationError(
                    {"organization_type": ["Noma'lum tashkilot turi."]}
                )
            queryset = queryset.filter(audience__in=[Plan.Audience.ANY, org_type])
        return queryset

    @extend_schema(
        parameters=[
            OpenApiParameter(
                "organization_type",
                str,
                enum=Organization.Type.values,
                description="Tashkilot turi bo'yicha saralash",
            )
        ]
    )
    def get(self, request, *args, **kwargs):
        return super().get(request, *args, **kwargs)


class PlanDetailView(PublicCatalogMixin, generics.RetrieveAPIView):
    lookup_field = "code"

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):
            return Plan.objects.none()
        return sellable_plans()


class SubscriptionView(BillingMixin, APIView):
    """Tashkilotning joriy obunasi, to'lov kutayotgan tanlovi va sinov boshlash mumkinligi."""

    permission_map = {"GET": roles.BILLING_VIEW}
    allow_inactive_org = True

    @extend_schema(responses=SubscriptionStateSerializer)
    def get(self, request, org_id):
        state = {
            "subscription": services.current_subscription(self.organization),
            "pending_checkout": services.pending_checkout(self.organization),
            "trial_available": services.trial_available(self.organization, request.user),
        }
        return Response(SubscriptionStateSerializer(state).data)


class StartTrialView(BillingMixin, APIView):
    """Tanlangan tarif bo'yicha sinov boshlash. Muddatni mijoz belgilay olmaydi."""

    permission_map = {"POST": roles.BILLING_MANAGE}

    @extend_schema(request=StartTrialSerializer, responses={201: SubscriptionSerializer})
    def post(self, request, org_id):
        serializer = StartTrialSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        subscription = services.start_trial(
            organization=self.organization,
            plan_code=serializer.validated_data["plan"],
            user=request.user,
            request=request,
        )
        return Response(
            SubscriptionSerializer(subscription).data, status=status.HTTP_201_CREATED
        )


class CheckoutView(BillingMixin, APIView):
    """Tarif va to'lov davrini (oylik/yillik) tanlash. Obuna to'lovdan keyin faollashadi.

    Bu manzil obunani faollashtirmaydi (faqat bepul tarifda). Faollashtirish
    to'lov tasdiqlanganda serverning o'zi tomonidan amalga oshiriladi.
    """

    permission_map = {"POST": roles.BILLING_MANAGE}

    @extend_schema(
        request=CheckoutSerializer,
        responses={201: SubscriptionSerializer, 200: SubscriptionSerializer},
    )
    def post(self, request, org_id):
        serializer = CheckoutSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        subscription, created = services.checkout(
            organization=self.organization,
            plan_code=serializer.validated_data["plan"],
            interval=serializer.validated_data["interval"],
            user=request.user,
            request=request,
        )
        return Response(
            SubscriptionSerializer(subscription).data,
            status=status.HTTP_201_CREATED if created else status.HTTP_200_OK,
        )


class RenewView(BillingMixin, APIView):
    """Joriy tarifni uzaytirish (yangi davr uchun hisob). Tarifni almashtirib bo'lmaydi
    (to'langan davr tugaguncha)."""

    permission_map = {"POST": roles.BILLING_MANAGE}

    @extend_schema(request=RenewSerializer, responses={201: SubscriptionSerializer, 200: SubscriptionSerializer})
    def post(self, request, org_id):
        serializer = RenewSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        running = services.entitlement(self.organization)
        if running is None or not running.is_paid:
            raise services.BillingConflict("nothing_to_renew", "Uzaytiriladigan pullik obuna yo'q.")
        subscription, created = services.checkout(
            organization=self.organization,
            plan_code=running.plan.code,
            interval=serializer.validated_data["interval"],
            user=request.user,
            request=request,
            renew=True,
        )
        return Response(
            SubscriptionSerializer(subscription).data,
            status=status.HTTP_201_CREATED if created else status.HTTP_200_OK,
        )


class CancelView(BillingMixin, APIView):
    permission_map = {"POST": roles.BILLING_MANAGE}

    @extend_schema(request=None, responses=SubscriptionSerializer)
    def post(self, request, org_id):
        row = services.cancel_subscription(
            organization=self.organization, actor=request.user, request=request
        )
        return Response(SubscriptionSerializer(row).data)


class ResumeView(BillingMixin, APIView):
    permission_map = {"POST": roles.BILLING_MANAGE}

    @extend_schema(request=None, responses=SubscriptionSerializer)
    def post(self, request, org_id):
        row = services.resume_subscription(
            organization=self.organization, actor=request.user, request=request
        )
        return Response(SubscriptionSerializer(row).data)


class InvoiceListCreateView(BillingMixin, generics.ListCreateAPIView):
    """Hisob-fakturalar. POST to'lov kutayotgan tanlov uchun hisob ochadi (summa
    mijozdan olinmaydi, tanlovdan olinadi). To'lovni faqat server qayd etadi."""

    serializer_class = InvoiceSerializer
    permission_map = {"GET": roles.BILLING_VIEW, "POST": roles.BILLING_MANAGE}

    def get_throttles(self):
        return [InvoiceCreateThrottle()] if self.request.method == "POST" else []

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):
            return SubscriptionInvoice.objects.none()
        return SubscriptionInvoice.objects.filter(organization=self.organization)

    @extend_schema(request=None, responses={201: InvoiceSerializer, 200: InvoiceSerializer})
    def post(self, request, org_id):
        invoice, created = services.create_invoice(
            organization=self.organization, user=request.user, request=request
        )
        return Response(
            InvoiceSerializer(invoice).data,
            status=status.HTTP_201_CREATED if created else status.HTTP_200_OK,
        )


class InvoiceDetailView(BillingMixin, generics.RetrieveAPIView):
    serializer_class = InvoiceSerializer
    permission_map = {"GET": roles.BILLING_VIEW}

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):
            return SubscriptionInvoice.objects.none()
        return SubscriptionInvoice.objects.filter(organization=self.organization)


class InvoiceVoidView(BillingMixin, APIView):
    permission_map = {"POST": roles.BILLING_MANAGE}

    @extend_schema(request=None, responses=InvoiceSerializer)
    def post(self, request, org_id, pk):
        invoice = services.void_invoice(
            organization=self.organization, invoice_id=pk, actor=request.user, request=request
        )
        return Response(InvoiceSerializer(invoice).data)


class PaymentListView(BillingMixin, generics.ListAPIView):
    """To'lovlar tarixi (faqat o'qish)."""

    serializer_class = PaymentSerializer
    permission_map = {"GET": roles.BILLING_VIEW}

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):
            return SubscriptionPayment.objects.none()
        return SubscriptionPayment.objects.filter(
            invoice__organization=self.organization
        ).select_related("invoice")


class PaymentWebhookView(APIView):
    """To'lov xizmatidan keladigan xabar. Autentifikatsiya o'rniga HMAC imzo
    (`providers.py`). Sozlanmagan xizmat uchun 404."""

    authentication_classes = []
    permission_classes = [AllowAny]
    throttle_classes = [WebhookThrottle]

    @extend_schema(request=None, responses={200: None})
    def post(self, request, provider):
        return providers.handle_webhook(provider, request)
