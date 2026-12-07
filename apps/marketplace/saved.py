"""Saqlangan e'lonlar (sevimlilar): faqat kirgan foydalanuvchi uchun."""

from django.contrib.auth import get_user_model
from django.db import transaction
from django.db.models import OuterRef, Subquery
from drf_spectacular.utils import extend_schema, inline_serializer
from rest_framework import generics, serializers, status
from rest_framework.exceptions import ValidationError
from rest_framework.generics import get_object_or_404
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.throttling import SimpleRateThrottle
from rest_framework.views import APIView

from .catalog import PublicListingSerializer, public_queryset
from .models import Listing, SavedListing

# Bitta foydalanuvchi ko'pi bilan shuncha e'lon saqlay oladi (suiiste'molga qarshi).
MAX_SAVED = 200

class SavedLimitReached(ValidationError):
    pass


def save_listing(user, listing):
    """E'lonni saqlaydi: `(yozuv, yangimi)`. Limit parallel so'rovlarda ham oshib ketmaydi.

    Foydalanuvchi qatori qulflanadi, shundan KEYIN sanaladi: aks holda bir vaqtdagi ikki
    so'rov ikkalasi ham "199 ta" ko'rib, 201 ta saqlab yuborardi."""
    with transaction.atomic():
        get_user_model().objects.select_for_update().get(pk=user.pk)
        existing = SavedListing.objects.filter(user=user, listing=listing).first()
        if existing is not None:
            return existing, False
        if SavedListing.objects.filter(user=user).count() >= MAX_SAVED:
            raise SavedLimitReached({"detail": f"Ko'pi bilan {MAX_SAVED} ta e'lon saqlash mumkin."})
        return SavedListing.objects.create(user=user, listing=listing), True


_SavedState = inline_serializer("SavedState", {"saved": serializers.BooleanField()})


class SavedWriteThrottle(SimpleRateThrottle):
    scope = "saved_write"

    def get_cache_key(self, request, view):
        if not request.user or not request.user.is_authenticated:
            return None
        return self.cache_format % {"scope": self.scope, "ident": request.user.pk}


class SavedListingSerializer(PublicListingSerializer):
    saved_at = serializers.DateTimeField(read_only=True)

    class Meta(PublicListingSerializer.Meta):
        fields = PublicListingSerializer.Meta.fields + ["saved_at"]
        read_only_fields = fields


class SavedListingListView(generics.ListAPIView):
    """Saqlagan e'lonlarim (oxirgi saqlanganlari birinchi). Hozir nashrda bo'lmagan
    e'lonlar ro'yxatda ko'rinmaydi, lekin saqlanganlik yozuvi o'chmaydi."""

    permission_classes = [IsAuthenticated]
    serializer_class = SavedListingSerializer

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):
            return Listing.objects.none()
        mine = SavedListing.objects.filter(user=self.request.user)
        saved_at = mine.filter(listing=OuterRef("pk")).values("created_at")[:1]
        return (
            public_queryset()
            .filter(pk__in=mine.values("listing_id"))
            .annotate(saved_at=Subquery(saved_at))
            .order_by("-saved_at", "-id")
        )


class SaveListingView(APIView):
    """Bitta e'lonni saqlash holati. `PUT` va `DELETE` takrorlansa ham xavfsiz."""

    permission_classes = [IsAuthenticated]

    def get_throttles(self):
        throttles = super().get_throttles()
        if self.request.method in ("PUT", "DELETE"):
            throttles.append(SavedWriteThrottle())
        return throttles

    @extend_schema(responses=_SavedState)
    def get(self, request, slug):
        saved = SavedListing.objects.filter(user=request.user, listing__slug=slug).exists()
        return Response({"saved": saved})

    @extend_schema(request=None, responses={200: _SavedState, 201: _SavedState})
    def put(self, request, slug):
        listing = get_object_or_404(public_queryset(), slug=slug)
        _, created = save_listing(request.user, listing)
        return Response(
            {"saved": True},
            status=status.HTTP_201_CREATED if created else status.HTTP_200_OK,
        )

    @extend_schema(responses={204: None})
    def delete(self, request, slug):
        # Nashrdan olingan e'lonni ham saqlanganlardan chiqarish mumkin.
        SavedListing.objects.filter(user=request.user, listing__slug=slug).delete()
        return Response(status=status.HTTP_204_NO_CONTENT)
