"""Ommaviy katalog: kirishsiz, faqat nashr etilgan e'lonlar."""

from decimal import Decimal, InvalidOperation

from django.db.models import Avg, Count, Exists, OuterRef, Q
from django.utils import timezone
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import generics, serializers
from rest_framework.exceptions import ValidationError
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.billing.throttles import CatalogThrottle

from . import stats
from .models import (
    Listing,
    ListingKind,
    ListingStatus,
    Promotion,
    PromotionStatus,
    Region,
    ReviewStatus,
)

ORDERINGS = {
    "newest": ("-published_at", "-id"),
    "oldest": ("published_at", "id"),
    "price_asc": ("price_from", "id"),
    "price_desc": ("-price_from", "id"),
    "promoted": ("-is_promoted", "-published_at", "-id"),
}


class PublicListingSerializer(serializers.ModelSerializer):
    """Ommaviy ko'rinish: tashkilot ID'si, yaratuvchi va ichki maydonlar yo'q."""

    organization_name = serializers.CharField(source="organization.name")
    region_display = serializers.CharField(source="get_region_display")
    rating_avg = serializers.SerializerMethodField()
    rating_count = serializers.SerializerMethodField()
    is_promoted = serializers.SerializerMethodField()

    class Meta:
        model = Listing
        fields = [
            "slug", "kind", "title", "description", "region", "region_display",
            "city", "address", "phone", "price_from", "currency",
            "organization_name", "published_at", "rating_avg", "rating_count", "is_promoted",
        ]
        read_only_fields = fields

    def get_rating_avg(self, listing) -> float | None:
        # `public_queryset()` hisoblab qo'ygan (qo'shimcha so'rov yo'q).
        value = getattr(listing, "rating_avg", None)
        return None if value is None else round(float(value), 1)

    def get_is_promoted(self, listing) -> bool:
        return bool(getattr(listing, "is_promoted", False))

    def get_rating_count(self, listing) -> int:
        return getattr(listing, "rating_count", 0)


class _ChoiceSerializer(serializers.Serializer):
    value = serializers.CharField()
    label = serializers.CharField()


class CatalogOptionsSerializer(serializers.Serializer):
    kinds = _ChoiceSerializer(many=True)
    regions = _ChoiceSerializer(many=True)
    orderings = serializers.ListField(child=serializers.CharField())


def public_queryset():
    visible = Q(reviews__status=ReviewStatus.VISIBLE)
    return (
        Listing.objects.filter(status=ListingStatus.PUBLISHED, organization__is_active=True)
        .select_related("organization")
        .annotate(
            rating_avg=Avg("reviews__rating", filter=visible),
            rating_count=Count("reviews", filter=visible),
            is_promoted=Exists(
                Promotion.objects.filter(
                    listing=OuterRef("pk"),
                    status=PromotionStatus.ACTIVE,
                    ends_at__gt=timezone.now(),
                )
            ),
        )
    )


def _decimal(params, name):
    raw = params.get(name)
    if raw in (None, ""):
        return None
    try:
        value = Decimal(raw)
    except InvalidOperation:
        raise ValidationError({name: "Son kiriting."})
    if not value.is_finite() or value < 0:
        raise ValidationError({name: "Manfiy bo'lmagan son kiriting."})
    return value


def apply_filters(queryset, params):
    kind = params.get("kind")
    if kind:
        if kind not in ListingKind.values:
            raise ValidationError({"kind": "Noto'g'ri tur."})
        queryset = queryset.filter(kind=kind)
    region = params.get("region")
    if region:
        if region not in Region.values:
            raise ValidationError({"region": "Noto'g'ri hudud."})
        queryset = queryset.filter(region=region)
    city = params.get("city", "").strip()
    if city:
        queryset = queryset.filter(city__icontains=city[:100])
    q = params.get("q", "").strip()
    if q:
        q = q[:100]
        queryset = queryset.filter(
            Q(title__icontains=q)
            | Q(description__icontains=q)
            | Q(city__icontains=q)
            | Q(organization__name__icontains=q)
        )
    price_min = _decimal(params, "price_min")
    price_max = _decimal(params, "price_max")
    if price_min is not None:
        queryset = queryset.filter(price_from__gte=price_min)
    if price_max is not None:
        queryset = queryset.filter(price_from__lte=price_max)
    ordering = params.get("ordering", "newest")
    if ordering not in ORDERINGS:
        raise ValidationError({"ordering": "Noto'g'ri saralash."})
    return queryset.order_by(*ORDERINGS[ordering])


class _PublicMixin:
    authentication_classes = []
    permission_classes = [AllowAny]
    throttle_classes = [CatalogThrottle]


@extend_schema(
    parameters=[
        OpenApiParameter("q", str, description="Sarlavha, tavsif, shahar, tashkilot nomi bo'yicha qidiruv"),
        OpenApiParameter("kind", str, enum=ListingKind.values),
        OpenApiParameter("region", str, enum=Region.values),
        OpenApiParameter("city", str),
        OpenApiParameter("price_min", float),
        OpenApiParameter("price_max", float),
        OpenApiParameter("ordering", str, enum=list(ORDERINGS)),
    ]
)
class CatalogListView(_PublicMixin, generics.ListAPIView):
    serializer_class = PublicListingSerializer

    def get_queryset(self):
        return apply_filters(public_queryset(), self.request.query_params)


class CatalogDetailView(_PublicMixin, generics.RetrieveAPIView):
    serializer_class = PublicListingSerializer
    lookup_field = "slug"

    def get_queryset(self):
        return public_queryset()

    def retrieve(self, request, *args, **kwargs):
        listing = self.get_object()
        stats.record_view(request, listing)
        return Response(self.get_serializer(listing).data)


class CatalogOptionsView(_PublicMixin, APIView):
    """Filtr qiymatlari: hududlar va turlar."""

    @extend_schema(responses=CatalogOptionsSerializer)
    def get(self, request):
        return Response(
            {
                "kinds": [{"value": v, "label": l} for v, l in ListingKind.choices],
                "regions": [{"value": v, "label": l} for v, l in Region.choices],
                "orderings": list(ORDERINGS),
            }
        )
