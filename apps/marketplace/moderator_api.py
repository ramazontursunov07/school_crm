"""Platforma moderatori uchun API.

Moderator tashkilotga bog'liq emas: barcha tashkilotlarning shikoyatlarini ko'radi va
e'lon/sharhlar ustida chora ko'radi. Huquq Django ruxsatiga tayanadi (`marketplace.change_report`),
ya'ni admin paneldagi bilan bir xil: moderatorni "Moderator" guruhiga qo'shish yetarli
(`python manage.py setup_moderators`). Tashkilot a'zosi bo'lish bu huquqni bermaydi.
Hamma amallar `moderation.py` xizmatlari orqali o'tadi va tarixga (audit) yoziladi.
"""


from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import generics, serializers, status

from rest_framework.generics import get_object_or_404
from rest_framework.permissions import BasePermission, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from . import moderation
from .models import Listing, Report, ReportStatus, Review
from .moderation import ReportConflict

PERMISSION = "marketplace.change_report"


class IsPlatformModerator(BasePermission):
    message = "Bu amal faqat moderatorlar uchun."

    def has_permission(self, request, view):
        user = request.user
        return bool(user and user.is_authenticated and user.is_active and user.has_perm(PERMISSION))


class _Base:
    permission_classes = [IsAuthenticated, IsPlatformModerator]


class ModerationReportSerializer(serializers.ModelSerializer):
    target_type = serializers.SerializerMethodField()
    listing_id = serializers.SerializerMethodField()
    listing_title = serializers.SerializerMethodField()
    listing_status = serializers.SerializerMethodField()
    review_text = serializers.SerializerMethodField()
    organization = serializers.SerializerMethodField()
    open_reports_on_target = serializers.IntegerField(read_only=True, default=0)

    class Meta:
        model = Report
        fields = [
            "id", "target_type", "listing_id", "listing_title", "listing_status", "review",
            "review_text", "organization", "reason", "details", "status", "reporter",
            "resolution_note", "resolved_by", "resolved_at", "created_at", "open_reports_on_target",
        ]
        read_only_fields = fields

    def _listing(self, report):
        return report.listing or report.review.listing

    def get_target_type(self, report) -> str:
        return "listing" if report.listing_id else "review"

    def get_listing_id(self, report) -> int:
        return self._listing(report).pk

    def get_listing_title(self, report) -> str:
        return self._listing(report).title

    def get_listing_status(self, report) -> str:
        return self._listing(report).status

    def get_review_text(self, report) -> str:
        return report.review.text[:500] if report.review_id else ""

    def get_organization(self, report) -> int:
        return self._listing(report).organization_id


class ReportListView(_Base, generics.ListAPIView):
    """Shikoyatlar ro'yxati (standart: ochiqlari, eskisi birinchi)."""

    serializer_class = ModerationReportSerializer

    @extend_schema(
        parameters=[
            OpenApiParameter("status", str, enum=ReportStatus.values),
            OpenApiParameter("target", str, enum=["listing", "review"]),
        ]
    )
    def get(self, request, *args, **kwargs):
        return super().get(request, *args, **kwargs)

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):
            return Report.objects.none()
        params = self.request.query_params
        queryset = Report.objects.select_related("listing", "review__listing")
        value = params.get("status", ReportStatus.OPEN)
        if value != "all":
            if value not in ReportStatus.values:
                raise serializers.ValidationError({"status": "Noto'g'ri holat."})
            queryset = queryset.filter(status=value)
        target = params.get("target")
        if target == "listing":
            queryset = queryset.filter(listing__isnull=False)
        elif target == "review":
            queryset = queryset.filter(review__isnull=False)
        elif target:
            raise serializers.ValidationError({"target": "Noto'g'ri qiymat."})
        return queryset.order_by("created_at", "id") if value == ReportStatus.OPEN else queryset


class ReportDetailView(_Base, generics.RetrieveAPIView):
    serializer_class = ModerationReportSerializer

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):
            return Report.objects.none()
        return Report.objects.select_related("listing", "review__listing")

    def get_object(self):
        report = super().get_object()
        target = {"listing_id": report.listing_id} if report.listing_id else {"review_id": report.review_id}
        report.open_reports_on_target = Report.objects.filter(status=ReportStatus.OPEN, **target).count()
        return report


class ResolveSerializer(serializers.Serializer):
    action_taken = serializers.BooleanField()
    note = serializers.CharField(max_length=1000, required=False, allow_blank=True, default="")


class NoteSerializer(serializers.Serializer):
    note = serializers.CharField(max_length=1000)


class ReportResolveView(_Base, APIView):
    @extend_schema(request=ResolveSerializer, responses=ModerationReportSerializer)
    def post(self, request, pk):
        report = get_object_or_404(Report.objects.select_related("listing", "review__listing"), pk=pk)
        serializer = ResolveSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        if data["action_taken"] and not data["note"].strip():
            raise serializers.ValidationError({"note": ["Chora ko'rilganda izoh yozish shart."]})
        try:
            report = moderation.resolve_report(
                report=report, action_taken=data["action_taken"], note=data["note"],
                actor=request.user, request=request,
            )
        except ValueError as error:  # boshqa moderator shu paytda yopib qo'ygan
            raise ReportConflict("report_closed", str(error))
        return Response(ModerationReportSerializer(report).data)


class ListingBlockView(_Base, APIView):
    @extend_schema(request=NoteSerializer, responses={200: None})
    def post(self, request, pk):
        listing = get_object_or_404(Listing, pk=pk)
        serializer = NoteSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        note = serializer.validated_data["note"].strip()
        if not note:
            raise serializers.ValidationError({"note": ["Izoh yozish shart."]})
        listing = moderation.block_listing(listing=listing, note=note, actor=request.user, request=request)
        return Response({"id": listing.pk, "status": listing.status})


class ListingUnblockView(_Base, APIView):
    @extend_schema(request=None, responses={200: None})
    def post(self, request, pk):
        listing = get_object_or_404(Listing, pk=pk)
        listing = moderation.unblock_listing(listing=listing, actor=request.user, request=request)
        return Response({"id": listing.pk, "status": listing.status})


class ReviewHideView(_Base, APIView):
    @extend_schema(request=None, responses={200: None})
    def post(self, request, pk):
        review = get_object_or_404(Review, pk=pk)
        review = moderation.hide_review(review=review, actor=request.user, request=request)
        return Response({"id": review.pk, "status": review.status})
