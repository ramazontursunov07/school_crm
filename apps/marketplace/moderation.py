"""Shikoyatlar va moderatsiya.

Foydalanuvchi e'lon yoki sharh haqida shikoyat yuboradi (API). Shikoyatni faqat moderator
(Django admin) ko'rib chiqadi: asossiz deb topadi yoki chora ko'radi (e'lonni bloklaydi /
sharhni yashiradi). Shikoyatchi shaxsi e'lon egasiga hech qachon ko'rinmaydi.
"""

from django.db import IntegrityError, transaction
from django.utils import timezone
from drf_spectacular.utils import extend_schema
from rest_framework import generics, serializers, status
from rest_framework.exceptions import APIException, PermissionDenied
from rest_framework.generics import get_object_or_404
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.throttling import SimpleRateThrottle
from rest_framework.views import APIView

from apps.audit.services import log_action
from apps.organizations.models import Membership

from .catalog import public_queryset
from .models import (
    Listing,
    ListingStatus,
    Report,
    ReportReason,
    ReportStatus,
    Review,
    ReviewStatus,
)


class ReportConflict(APIException):
    status_code = 409

    def __init__(self, code, detail):
        super().__init__(detail=detail, code=code)


class ReportCreateThrottle(SimpleRateThrottle):
    """Shikoyat yuborish: foydalanuvchi bo'yicha (spamga qarshi)."""

    scope = "report_create"

    def get_cache_key(self, request, view):
        if not request.user or not request.user.is_authenticated:
            return None
        return self.cache_format % {"scope": self.scope, "ident": request.user.pk}


# --- Moderator amallari (admin ishlatadi) ----------------------------------


def block_listing(*, listing, note, actor, request=None):
    """E'lonni bloklaydi: katalogdan yo'qoladi, egasi uni o'zgartira olmaydi."""
    with transaction.atomic():
        listing = Listing.objects.select_for_update().select_related("organization").get(pk=listing.pk)
        if listing.status == ListingStatus.BLOCKED:
            return listing
        old = listing.status
        listing.status = ListingStatus.BLOCKED
        listing.moderation_note = note
        listing.save(update_fields=["status", "moderation_note", "updated_at"])
        log_action(
            action="listing.blocked",
            organization=listing.organization,
            actor=actor,
            target=listing,
            metadata={"from": old, "note": note[:200]},
            request=request,
        )
    return listing


def unblock_listing(*, listing, actor, request=None):
    """Blokdan chiqaradi: e'lon qoralamaga qaytadi (egasi o'zi qayta nashr qiladi)."""
    with transaction.atomic():
        listing = Listing.objects.select_for_update().select_related("organization").get(pk=listing.pk)
        if listing.status != ListingStatus.BLOCKED:
            return listing
        listing.status = ListingStatus.DRAFT
        listing.moderation_note = ""
        listing.save(update_fields=["status", "moderation_note", "updated_at"])
        log_action(
            action="listing.unblocked",
            organization=listing.organization,
            actor=actor,
            target=listing,
            request=request,
        )
    return listing


def hide_review(*, review, actor, request=None):
    with transaction.atomic():
        review = Review.objects.select_for_update().select_related("listing__organization").get(pk=review.pk)
        if review.status == ReviewStatus.HIDDEN:
            return review
        review.status = ReviewStatus.HIDDEN
        review.save(update_fields=["status", "updated_at"])
        log_action(
            action="review.moderated",
            organization=review.listing.organization,
            actor=actor,
            target=review,
            metadata={"from": ReviewStatus.VISIBLE, "to": ReviewStatus.HIDDEN},
            request=request,
        )
    return review


def resolve_report(*, report, action_taken, note, actor, request=None):
    """Shikoyatni yopadi.

    `action_taken=True`: e'lon bloklanadi (yoki sharh yashiriladi); shu e'lon/sharh haqidagi
    boshqa ochiq shikoyatlar ham yopiladi. Izoh majburiy (e'lon egasi sababni ko'radi).
    `action_taken=False`: faqat shu shikoyat asossiz deb yopiladi.
    """
    note = (note or "").strip()
    if action_taken and not note:
        raise ValueError("Chora ko'rilganda izoh yozish shart.")
    with transaction.atomic():
        report = Report.objects.select_for_update().get(pk=report.pk)
        if report.status != ReportStatus.OPEN:
            raise ValueError("Shikoyat allaqachon ko'rib chiqilgan.")
        if action_taken:
            if report.listing_id:
                block_listing(listing=report.listing, note=note, actor=actor, request=request)
                same_target = Report.objects.filter(listing_id=report.listing_id)
                organization = report.listing.organization
            else:
                hide_review(review=report.review, actor=actor, request=request)
                same_target = Report.objects.filter(review_id=report.review_id)
                organization = report.review.listing.organization
            new_status = ReportStatus.ACTION_TAKEN
            to_close = same_target.filter(status=ReportStatus.OPEN)
        else:
            new_status = ReportStatus.DISMISSED
            to_close = Report.objects.filter(pk=report.pk)
            organization = (report.listing or report.review.listing).organization
        now = timezone.now()
        closed = to_close.update(
            status=new_status, resolution_note=note, resolved_by=actor,
            resolved_at=now, updated_at=now,
        )
        log_action(
            action="report.resolved",
            organization=organization,
            actor=actor,
            target=report,
            metadata={"decision": new_status, "closed": closed},
            request=request,
        )
    report.refresh_from_db()
    return report


# --- Shikoyat yuborish -----------------------------------------------------


def _create_report(*, user, reason, details, request, listing=None, review=None):
    organization = (listing or review.listing).organization
    exists = ReportConflict(
        "report_exists",
        "Siz bu haqida allaqachon shikoyat yuborgansiz. Moderator ko'rib chiqmoqda.",
    )
    target = {"listing": listing} if listing else {"review": review}
    try:
        with transaction.atomic():
            if Report.objects.filter(reporter=user, status=ReportStatus.OPEN, **target).exists():
                raise exists
            report = Report.objects.create(
                reporter=user, reason=reason, details=details, **target
            )
    except IntegrityError:
        raise exists  # parallel so'rov bazadagi cheklovga urildi
    log_action(
        action="report.created",
        organization=organization,
        actor=user,
        target=report,
        metadata={"reason": reason, "target": "listing" if listing else "review"},
        request=request,
    )
    return report


def report_listing(*, listing, user, reason, details, request=None):
    # O'z e'loningiz ustidan shikoyat yozib bo'lmaydi.
    if Membership.objects.filter(
        user=user, organization_id=listing.organization_id, is_active=True
    ).exists():
        raise PermissionDenied(
            "O'z tashkilotingiz e'loni ustidan shikoyat yuborib bo'lmaydi.", code="own_listing"
        )
    return _create_report(user=user, reason=reason, details=details, request=request, listing=listing)


def report_review(*, review, user, reason, details, request=None):
    if review.author_id == user.pk:
        raise PermissionDenied(
            "O'z sharhingiz ustidan shikoyat yuborib bo'lmaydi.", code="own_review"
        )
    # E'lon egasi o'z e'loniga yozilgan soxta/haqoratli sharh ustidan shikoyat qila oladi.
    return _create_report(user=user, reason=reason, details=details, request=request, review=review)


class ReportCreateSerializer(serializers.Serializer):
    reason = serializers.ChoiceField(choices=ReportReason.choices)
    details = serializers.CharField(max_length=500, required=False, allow_blank=True, default="")


class MyReportSerializer(serializers.ModelSerializer):
    """Shikoyatchi o'z shikoyatining holatini ko'radi. Moderator izohi chiqmaydi."""

    target_type = serializers.SerializerMethodField()
    listing_slug = serializers.SerializerMethodField()
    listing_title = serializers.SerializerMethodField()

    class Meta:
        model = Report
        fields = [
            "id", "target_type", "listing_slug", "listing_title", "review",
            "reason", "details", "status", "created_at", "resolved_at",
        ]
        read_only_fields = fields

    def _listing(self, report):
        return report.listing or report.review.listing

    def get_target_type(self, report) -> str:
        return "listing" if report.listing_id else "review"

    def get_listing_slug(self, report) -> str:
        return self._listing(report).slug

    def get_listing_title(self, report) -> str:
        return self._listing(report).title


class ListingReportView(APIView):
    """E'lon ustidan shikoyat (kirgan foydalanuvchi, nashr etilgan e'lon)."""

    permission_classes = [IsAuthenticated]
    throttle_classes = [ReportCreateThrottle]

    @extend_schema(request=ReportCreateSerializer, responses={201: MyReportSerializer})
    def post(self, request, slug):
        listing = get_object_or_404(public_queryset(), slug=slug)
        serializer = ReportCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        report = report_listing(
            listing=listing, user=request.user, request=request, **serializer.validated_data
        )
        return Response(MyReportSerializer(report).data, status=status.HTTP_201_CREATED)


class ReviewReportView(APIView):
    """Sharh ustidan shikoyat (faqat ko'rinadigan sharh)."""

    permission_classes = [IsAuthenticated]
    throttle_classes = [ReportCreateThrottle]

    @extend_schema(request=ReportCreateSerializer, responses={201: MyReportSerializer})
    def post(self, request, slug, review_id):
        listing = get_object_or_404(public_queryset(), slug=slug)
        review = get_object_or_404(
            Review.objects.select_related("listing__organization"),
            pk=review_id, listing=listing, status=ReviewStatus.VISIBLE,
        )
        serializer = ReportCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        report = report_review(
            review=review, user=request.user, request=request, **serializer.validated_data
        )
        return Response(MyReportSerializer(report).data, status=status.HTTP_201_CREATED)


class MyReportListView(generics.ListAPIView):
    permission_classes = [IsAuthenticated]
    serializer_class = MyReportSerializer

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):
            return Report.objects.none()
        return Report.objects.filter(reporter=self.request.user).select_related(
            "listing", "review__listing"
        )
