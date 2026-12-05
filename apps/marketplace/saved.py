"""Saqlangan e'lonlar (sevimlilar): faqat kirgan foydalanuvchi uchun."""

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
        exists = SavedListing.objects.filter(user=request.user, listing=listing).exists()
        if not exists and SavedListing.objects.filter(user=request.user).count() >= MAX_SAVED:
            raise ValidationError(
                {"detail": f"Ko'pi bilan {MAX_SAVED} ta e'lon saqlash mumkin."}
            )
        _, created = SavedListing.objects.get_or_create(user=request.user, listing=listing)
        return Response(
            {"saved": True},
            status=status.HTTP_201_CREATED if created else status.HTTP_200_OK,
        )

    @extend_schema(responses={204: None})
    def delete(self, request, slug):
        # Nashrdan olingan e'lonni ham saqlanganlardan chiqarish mumkin.
        SavedListing.objects.filter(user=request.user, listing__slug=slug).delete()
        return Response(status=status.HTTP_204_NO_CONTENT)
