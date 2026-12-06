"""Pullik e'lonlar (reklama): API."""

import hashlib
import hmac
import time

from django.conf import settings
from django.db.models import Exists, OuterRef, Subquery
from django.http import Http404
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import generics, serializers
from rest_framework.exceptions import PermissionDenied
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.throttling import SimpleRateThrottle
from rest_framework.views import APIView

from apps.billing.providers import parse_payload, sign
from apps.billing.throttles import CatalogThrottle
from apps.organizations import roles
from apps.organizations.permissions import OrganizationScopedMixin

from . import promotions
from .catalog import PublicListingSerializer, public_queryset
from .models import (
    AdPlacement,
    Promotion,
    PromotionInvoice,
    PromotionPayment,
)


class _UserThrottle(SimpleRateThrottle):
    def get_cache_key(self, request, view):
        if not request.user or not request.user.is_authenticated:
            return None
        return self.cache_format % {"scope": self.scope, "ident": request.user.pk}


class PromotionCreateThrottle(_UserThrottle):
    scope = "promotion_create"


class AdsWebhookThrottle(SimpleRateThrottle):
    scope = "ads_webhook"

    def get_cache_key(self, request, view):
        return self.cache_format % {"scope": self.scope, "ident": self.get_ident(request)}


# --- Ommaviy: reklama joylari va reklama qilinayotgan e'lonlar -----------------


class PlacementSerializer(serializers.ModelSerializer):
    free_slots = serializers.SerializerMethodField()

    class Meta:
        model = AdPlacement
        fields = ["code", "name", "description", "price_per_day", "currency",
                  "max_days", "max_slots", "free_slots"]
        read_only_fields = fields

    def get_free_slots(self, placement) -> int:
        return promotions.free_slots(placement)


class PlacementListView(generics.ListAPIView):
    authentication_classes = []
    permission_classes = [AllowAny]
    throttle_classes = [CatalogThrottle]
    serializer_class = PlacementSerializer
    pagination_class = None

    def get_queryset(self):
        return AdPlacement.objects.filter(is_active=True)


class PlacementListingsView(generics.ListAPIView):
    """Shu reklama joyida hozir ko'rsatilayotgan e'lonlar (eng avval to'langanlari)."""

    authentication_classes = []
    permission_classes = [AllowAny]
    throttle_classes = [CatalogThrottle]
    serializer_class = PublicListingSerializer
    pagination_class = None

    @extend_schema(parameters=[OpenApiParameter("region", str), OpenApiParameter("kind", str)])
    def get_queryset(self):
        from django.utils import timezone

        placement = AdPlacement.objects.filter(code=self.kwargs["code"], is_active=True).first()
        if placement is None:
            raise Http404()
        # Qo'shimcha JOIN o'rniga ichki so'rov: sharh hisoblari ikkilanmasligi uchun.
        live = Promotion.objects.filter(
            listing=OuterRef("pk"), placement=placement, status="active",
            ends_at__gt=timezone.now(),
        )
        qs = public_queryset().filter(Exists(live)).annotate(
            promo_started=Subquery(live.values("starts_at")[:1])
        )
        region = self.request.query_params.get("region")
        kind = self.request.query_params.get("kind")
        if region:
            qs = qs.filter(region=region)
        if kind:
            qs = qs.filter(kind=kind)
        return qs.order_by("promo_started", "id")[: placement.max_slots]


# --- Tashkilot: buyurtmalar --------------------------------------------------


class PromotionInvoiceSerializer(serializers.ModelSerializer):
    class Meta:
        model = PromotionInvoice
        fields = ["number", "amount", "currency", "status", "created_at", "paid_at"]
        read_only_fields = fields


class PromotionSerializer(serializers.ModelSerializer):
    listing_title = serializers.CharField(source="listing.title", read_only=True)
    listing_slug = serializers.CharField(source="listing.slug", read_only=True)
    placement = serializers.CharField(source="placement.code", read_only=True)
    invoice = PromotionInvoiceSerializer(read_only=True)

    class Meta:
        model = Promotion
        fields = ["id", "listing", "listing_title", "listing_slug", "placement", "days",
                  "status", "reserved_until", "starts_at", "ends_at", "invoice", "created_at"]
        read_only_fields = fields


class PromotionCreateSerializer(serializers.Serializer):
    listing = serializers.IntegerField()
    placement = serializers.SlugField()
    days = serializers.IntegerField(min_value=1, max_value=365)


class _PromotionBase(OrganizationScopedMixin):
    # Reklama to'lovi CRM obunasiga bog'liq emas.
    allow_without_subscription = True

    def get_queryset(self):
        return Promotion.objects.filter(organization=self.organization).select_related(
            "listing", "placement", "invoice"
        )


class PromotionListCreateView(_PromotionBase, generics.ListCreateAPIView):
    serializer_class = PromotionSerializer
    permission_map = {"GET": roles.PROMOTION_VIEW, "POST": roles.PROMOTION_MANAGE}

    def get_throttles(self):
        return [PromotionCreateThrottle()] if self.request.method == "POST" else []

    def get_serializer_class(self):
        return PromotionCreateSerializer if self.request.method == "POST" else PromotionSerializer

    @extend_schema(request=PromotionCreateSerializer, responses={201: PromotionSerializer})
    def post(self, request, *args, **kwargs):
        data = PromotionCreateSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        promotion = promotions.create_promotion(
            organization=self.organization, user=request.user,
            listing_id=data.validated_data["listing"],
            placement_code=data.validated_data["placement"],
            days=data.validated_data["days"], request=request,
        )
        promotion = self.get_queryset().get(pk=promotion.pk)
        return Response(PromotionSerializer(promotion).data, status=201)


class PromotionDetailView(_PromotionBase, generics.RetrieveAPIView):
    serializer_class = PromotionSerializer
    permission_map = {"GET": roles.PROMOTION_VIEW}


class PromotionCancelView(_PromotionBase, APIView):
    http_method_names = ["post", "options"]
    permission_map = {"POST": roles.PROMOTION_MANAGE}

    @extend_schema(request=None, responses=PromotionSerializer)
    def post(self, request, org_id, pk):
        promotion = promotions.cancel_promotion(
            organization=self.organization, promotion_id=pk, user=request.user, request=request
        )
        promotion = self.get_queryset().get(pk=promotion.pk)
        return Response(PromotionSerializer(promotion).data)


# --- To'lov xizmati xabari -----------------------------------------------------


class AdsWebhookView(APIView):
    """Reklama to'lovi xabari (CRM obunasidan ALOHIDA manzil va kalitlar:
    `ADS_WEBHOOK_SECRETS`). Shartnoma `apps/billing/providers.py` dagi bilan bir xil."""

    authentication_classes = []
    permission_classes = [AllowAny]
    throttle_classes = [AdsWebhookThrottle]

    @extend_schema(request=None, responses={200: None})
    def post(self, request, provider):
        secret = settings.ADS_WEBHOOK_SECRETS.get(provider)
        if not secret:
            raise Http404()
        body = request.body
        signature = request.META.get("HTTP_X_SIGNATURE", "")
        if not hmac.compare_digest(sign(secret, body), signature):
            raise PermissionDenied("Imzo noto'g'ri.")
        invoice_number, amount, currency, transaction_id, timestamp = parse_payload(body)
        if abs(time.time() - timestamp) > settings.BILLING_WEBHOOK_TOLERANCE_SECONDS:
            raise PermissionDenied("Xabar eskirgan.")
        invoice = PromotionInvoice.objects.filter(number=invoice_number).first()
        if invoice is None:
            from rest_framework.exceptions import ValidationError

            raise ValidationError({"invoice_number": ["Hisob topilmadi."]})
        _, created = promotions.record_payment(
            invoice=invoice, amount=amount, currency=currency,
            method=PromotionPayment.Method.ONLINE, external_id=transaction_id, provider=provider,
        )
        return Response({"status": "ok", "created": created})
