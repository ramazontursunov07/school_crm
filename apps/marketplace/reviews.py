"""Sharhlar: yozish qoidalari va ommaviy/shaxsiy API."""

from django.db import transaction
from drf_spectacular.utils import extend_schema
from rest_framework import generics, serializers, status
from rest_framework.exceptions import PermissionDenied
from rest_framework.generics import get_object_or_404
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.throttling import SimpleRateThrottle
from rest_framework.views import APIView

from apps.audit.services import log_action
from apps.billing.throttles import CatalogThrottle
from apps.organizations.models import Membership

from .catalog import public_queryset
from .models import Review, ReviewStatus


class ReviewWriteThrottle(SimpleRateThrottle):
    """Sharh yozish/o'chirish: foydalanuvchi bo'yicha (spamga qarshi)."""

    scope = "review_write"

    def get_cache_key(self, request, view):
        if not request.user or not request.user.is_authenticated:
            return None
        return self.cache_format % {"scope": self.scope, "ident": request.user.pk}


class ReviewInputSerializer(serializers.Serializer):
    rating = serializers.IntegerField(min_value=1, max_value=5)
    text = serializers.CharField(
        max_length=2000, required=False, allow_blank=True, default=""
    )


class PublicReviewSerializer(serializers.ModelSerializer):
    """Ommaviy ko'rinish: faqat ism. Login, email, telefon va ID chiqmaydi."""

    author_name = serializers.SerializerMethodField()

    class Meta:
        model = Review
        fields = ["id", "rating", "text", "author_name", "created_at"]
        read_only_fields = fields

    def get_author_name(self, review) -> str:
        author = review.author
        name = (author.first_name or "").strip() if author else ""
        return name or "Foydalanuvchi"


class MyReviewSerializer(PublicReviewSerializer):
    class Meta(PublicReviewSerializer.Meta):
        fields = PublicReviewSerializer.Meta.fields + ["status", "updated_at"]
        read_only_fields = fields


def _ensure_can_write(listing, user):
    # O'z tashkilotining e'loniga sharh yozib baho oshirib bo'lmaydi.
    if Membership.objects.filter(
        user=user, organization_id=listing.organization_id, is_active=True
    ).exists():
        raise PermissionDenied(
            "O'z tashkilotingiz e'loniga sharh yozib bo'lmaydi.", code="own_listing"
        )


def _ensure_not_hidden(review):
    if review.status == ReviewStatus.HIDDEN:
        raise PermissionDenied(
            "Bu sharh moderator tomonidan yashirilgan.", code="review_hidden"
        )


@transaction.atomic
def save_review(*, listing, user, rating, text, request=None):
    """Sharh yaratadi yoki yangilaydi. (sharh, yaratildimi) qaytaradi."""
    _ensure_can_write(listing, user)
    review, created = Review.objects.select_for_update().get_or_create(
        listing=listing, author=user, defaults={"rating": rating, "text": text}
    )
    if created:
        action = "review.created"
    else:
        _ensure_not_hidden(review)
        if (review.rating, review.text) == (rating, text):
            return review, False  # takroriy so'rov: o'zgarish yo'q
        review.rating, review.text = rating, text
        review.save(update_fields=["rating", "text", "updated_at"])
        action = "review.updated"
    log_action(
        action=action,
        organization=listing.organization,
        actor=user,
        target=review,
        metadata={"listing": listing.pk, "rating": rating},
        request=request,
    )
    return review, created


@transaction.atomic
def delete_review(*, review, user, request=None):
    _ensure_not_hidden(review)  # yashirilgan sharhni o'chirib, moderatsiyani aylanib o'tib bo'lmaydi
    listing = review.listing
    log_action(
        action="review.deleted",
        organization=listing.organization,
        actor=user,
        target=review,
        metadata={"listing": listing.pk, "rating": review.rating},
        request=request,
    )
    review.delete()


class ReviewListView(generics.ListAPIView):
    """E'lonning ko'rinadigan sharhlari (kirishsiz)."""

    authentication_classes = []
    permission_classes = [AllowAny]
    throttle_classes = [CatalogThrottle]
    serializer_class = PublicReviewSerializer

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):
            return Review.objects.none()
        listing = get_object_or_404(public_queryset(), slug=self.kwargs["slug"])
        return Review.objects.filter(
            listing=listing, status=ReviewStatus.VISIBLE
        ).select_related("author")


class MyReviewView(APIView):
    """Foydalanuvchining shu e'londagi o'z sharhi: ko'rish, yozish/yangilash, o'chirish."""

    permission_classes = [IsAuthenticated]

    def get_throttles(self):
        throttles = super().get_throttles()
        if self.request.method in ("PUT", "DELETE"):
            throttles.append(ReviewWriteThrottle())
        return throttles

    def _listing(self, slug):
        return get_object_or_404(public_queryset(), slug=slug)

    def _review(self, listing, user):
        return get_object_or_404(
            Review.objects.select_related("author", "listing__organization"),
            listing=listing,
            author=user,
        )

    @extend_schema(responses=MyReviewSerializer)
    def get(self, request, slug):
        review = self._review(self._listing(slug), request.user)
        return Response(MyReviewSerializer(review).data)

    @extend_schema(
        request=ReviewInputSerializer,
        responses={200: MyReviewSerializer, 201: MyReviewSerializer},
    )
    def put(self, request, slug):
        listing = self._listing(slug)
        serializer = ReviewInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        review, created = save_review(
            listing=listing,
            user=request.user,
            rating=serializer.validated_data["rating"],
            text=serializer.validated_data["text"].strip(),
            request=request,
        )
        return Response(
            MyReviewSerializer(review).data,
            status=status.HTTP_201_CREATED if created else status.HTTP_200_OK,
        )

    @extend_schema(responses={204: None})
    def delete(self, request, slug):
        review = self._review(self._listing(slug), request.user)
        delete_review(review=review, user=request.user, request=request)
        return Response(status=status.HTTP_204_NO_CONTENT)
