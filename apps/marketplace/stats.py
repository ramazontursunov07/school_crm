"""E'lon statistikasi: ko'rishlar va tashkilot uchun hisobotlar."""

import hashlib
import logging
import re
from datetime import datetime, time, timedelta

from django.core.cache import cache
from django.db import IntegrityError, transaction
from django.db.models import Count, F, Sum
from django.db.models.functions import TruncDate
from django.utils import timezone
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import serializers
from rest_framework.exceptions import ValidationError
from rest_framework.generics import get_object_or_404
from rest_framework.response import Response
from rest_framework.throttling import BaseThrottle
from rest_framework.views import APIView

from apps.organizations import roles
from apps.organizations.permissions import OrganizationScopedMixin

from .models import (
    Application,
    Listing,
    ListingDailyStat,
    ReviewStatus,
    SavedListing,
    Review,
)

logger = logging.getLogger(__name__)

# Bir mehmon bir e'lonni soatiga bir marta "ko'rgan" hisoblanadi (sahifani yangilash
# hisoblagichni oshirmaydi). IP bazaga yozilmaydi: kesh kaliti uchun xeshlanadi.
VIEW_DEDUP_SECONDS = 3600
MAX_DAYS = 365


# Bitta IP bir soatda ko'pi bilan shuncha ko'rishni hisoblatadi (User-Agent'ni almashtirib
# hisoblagichni sun'iy oshirishga qarshi).
MAX_VIEWS_PER_IP_PER_HOUR = 60
_BOT = re.compile(
    r"bot|crawl|spider|slurp|curl|wget|python-requests|httpclient|headless|monitor|preview|facebookexternalhit",
    re.IGNORECASE,
)


def _client_ip(request):
    # Proksi ortida `REMOTE_ADDR` proksining o'zi bo'ladi: DRF'ning `NUM_PROXIES` sozlamasiga
    # asoslangan usuli ishlatiladi (soxta X-Forwarded-For'ga ishonmaydi).
    return BaseThrottle().get_ident(request)


def _digest(*parts):
    return hashlib.sha256("|".join(parts).encode()).hexdigest()[:32]


def _visitor_key(request, listing):
    agent = request.META.get("HTTP_USER_AGENT", "")[:200]
    return f"listing-view:{listing.pk}:{_digest(_client_ip(request), agent)}"


def _ip_over_limit(request):
    key = f"listing-view-ip:{_digest(_client_ip(request))}"
    if cache.add(key, 1, VIEW_DEDUP_SECONDS):
        return False
    try:
        return cache.incr(key) > MAX_VIEWS_PER_IP_PER_HOUR
    except ValueError:  # kalit shu orada tugab qoldi
        return False


def is_countable(request):
    """Faqat oddiy GET va haqiqiy brauzerga o'xshash so'rovlar hisoblanadi."""
    if request.method != "GET":
        return False
    agent = request.META.get("HTTP_USER_AGENT", "")
    return bool(agent) and not _BOT.search(agent)


def record_view(request, listing):
    """Ommaviy e'lon ochilishini sanaydi. Xato bo'lsa ham sahifa ochilishiga halal bermaydi.

    Takroriy hisoblashdan himoya: (1) botlar va HEAD so'rovlari sanalmaydi; (2) bir mehmon
    (IP + User-Agent) bir e'lonni soatiga bir marta; (3) bitta IP soatiga cheklangan sondagi
    ko'rishni; (4) hisoblash bazaga yozilmasa, mehmon "ko'rgan" deb belgilanib qolmaydi."""
    key = None
    try:
        if not is_countable(request):
            return False
        key = _visitor_key(request, listing)
        if not cache.add(key, 1, VIEW_DEDUP_SECONDS):
            return False
        if _ip_over_limit(request):
            return False
        promoted = 1 if getattr(listing, "is_promoted", False) else 0
        today = timezone.localdate()
        with transaction.atomic():
            updated = ListingDailyStat.objects.filter(listing_id=listing.pk, date=today).update(
                views=F("views") + 1, promoted_views=F("promoted_views") + promoted
            )
            if not updated:
                try:
                    with transaction.atomic():
                        ListingDailyStat.objects.create(
                            listing_id=listing.pk, date=today, views=1, promoted_views=promoted
                        )
                except IntegrityError:  # parallel so'rov qatorni yaratib ulgurdi
                    ListingDailyStat.objects.filter(listing_id=listing.pk, date=today).update(
                        views=F("views") + 1, promoted_views=F("promoted_views") + promoted
                    )
        return True
    except Exception:  # noqa: BLE001 - statistika asosiy so'rovni buzmasligi kerak
        if key is not None:
            try:
                cache.delete(key)
            except Exception:  # noqa: BLE001
                logger.warning("Ko'rish kaliti keshdan o'chirilmadi", exc_info=True)
        return False


def _period(params):
    raw = params.get("days", "30")
    try:
        days = int(raw)
    except (TypeError, ValueError):
        raise ValidationError({"days": "Butun son kiriting."})
    if not 1 <= days <= MAX_DAYS:
        raise ValidationError({"days": f"Kunlar 1 dan {MAX_DAYS} gacha."})
    end = timezone.localdate()
    return end - timedelta(days=days - 1), end, days


def _window(start, end):
    """[start 00:00, end+1 kun 00:00) oralig'i (mahalliy vaqtda). Yuqori chegara ochiq:
    oxirgi kunning 23:59:59 dagi yozuvi kiradi, ertangi kun 00:00 kirmaydi. Quyi chegara
    ham aniq: oldingi kunning oxiri hech qachon hisobga olinmaydi."""
    tz = timezone.get_current_timezone()
    since = timezone.make_aware(datetime.combine(start, time.min), tz)
    until = timezone.make_aware(datetime.combine(end + timedelta(days=1), time.min), tz)
    return since, until


def _daily_counts(queryset, field):
    return {
        row["d"]: row["n"]
        for row in queryset.annotate(d=TruncDate(field, tzinfo=timezone.get_current_timezone()))
        .values("d")
        .annotate(n=Count("id"))
    }


# --- Serializerlar (faqat hujjat uchun) --------------------------------------


class _DaySerializer(serializers.Serializer):
    date = serializers.DateField()
    views = serializers.IntegerField()
    promoted_views = serializers.IntegerField()
    saves = serializers.IntegerField()
    applications = serializers.IntegerField()


class _TotalsSerializer(serializers.Serializer):
    views = serializers.IntegerField()
    promoted_views = serializers.IntegerField()
    saves = serializers.IntegerField()
    applications = serializers.IntegerField()
    reviews = serializers.IntegerField()


class _PeriodSerializer(serializers.Serializer):
    start = serializers.DateField()
    end = serializers.DateField()
    days = serializers.IntegerField()


class ListingStatsSerializer(serializers.Serializer):
    listing = serializers.IntegerField()
    period = _PeriodSerializer()
    totals = _TotalsSerializer()
    daily = _DaySerializer(many=True)


class _ListingTotalsSerializer(_TotalsSerializer):
    listing = serializers.IntegerField()
    title = serializers.CharField()
    status = serializers.CharField()


class OrgStatsSerializer(serializers.Serializer):
    period = _PeriodSerializer()
    totals = _TotalsSerializer()
    listings = _ListingTotalsSerializer(many=True)


_DAYS_PARAM = OpenApiParameter("days", int, description="Oxirgi necha kun (1–365, standart 30)")


class ListingStatsView(OrganizationScopedMixin, APIView):
    allow_without_subscription = True
    http_method_names = ["get", "head", "options"]
    permission_map = {"GET": roles.LISTING_VIEW}

    @extend_schema(operation_id="listing_stats_retrieve", parameters=[_DAYS_PARAM], responses=ListingStatsSerializer)
    def get(self, request, org_id, pk):
        listing = get_object_or_404(Listing, pk=pk, organization=self.organization)
        start, end, days = _period(request.query_params)
        stats = {s.date: s for s in ListingDailyStat.objects.filter(
            listing=listing, date__gte=start, date__lte=end)}
        since, until = _window(start, end)
        saves = _daily_counts(SavedListing.objects.filter(
            listing=listing, created_at__gte=since, created_at__lt=until), "created_at")
        apps_ = _daily_counts(Application.objects.filter(
            listing=listing, created_at__gte=since, created_at__lt=until), "created_at")
        daily = []
        for i in range(days):
            d = start + timedelta(days=i)
            s = stats.get(d)
            daily.append({
                "date": d,
                "views": s.views if s else 0,
                "promoted_views": s.promoted_views if s else 0,
                "saves": saves.get(d, 0),
                "applications": apps_.get(d, 0),
            })
        totals = {k: sum(x[k] for x in daily) for k in ("views", "promoted_views", "saves", "applications")}
        totals["reviews"] = Review.objects.filter(
            listing=listing, status=ReviewStatus.VISIBLE, created_at__gte=since, created_at__lt=until
        ).count()
        return Response({"listing": listing.pk, "period": {"start": start, "end": end, "days": days},
                         "totals": totals, "daily": daily})


class OrgStatsView(OrganizationScopedMixin, APIView):
    """Tashkilotning barcha e'lonlari bo'yicha yig'ma (har e'lon uchun jami)."""

    allow_without_subscription = True
    http_method_names = ["get", "head", "options"]
    permission_map = {"GET": roles.LISTING_VIEW}

    @extend_schema(operation_id="organization_listing_stats_retrieve", parameters=[_DAYS_PARAM], responses=OrgStatsSerializer)
    def get(self, request, org_id):
        start, end, days = _period(request.query_params)
        since, until = _window(start, end)
        rows = {}
        for listing in Listing.objects.filter(organization=self.organization):
            rows[listing.pk] = {"listing": listing.pk, "title": listing.title, "status": listing.status,
                                "views": 0, "promoted_views": 0, "saves": 0, "applications": 0, "reviews": 0}
        for r in ListingDailyStat.objects.filter(
            listing__organization=self.organization, date__gte=start, date__lte=end
        ).values("listing").annotate(v=Sum("views"), p=Sum("promoted_views")):
            rows[r["listing"]]["views"] = r["v"]
            rows[r["listing"]]["promoted_views"] = r["p"]
        for model, key, extra in (
            (SavedListing, "saves", {}),
            (Application, "applications", {}),
            (Review, "reviews", {"status": ReviewStatus.VISIBLE}),
        ):
            for r in model.objects.filter(
                listing__organization=self.organization,
                created_at__gte=since, created_at__lt=until, **extra
            ).values("listing").annotate(n=Count("id")):
                rows[r["listing"]][key] = r["n"]
        listings = sorted(rows.values(), key=lambda x: (-x["views"], x["listing"]))
        totals = {k: sum(x[k] for x in listings)
                  for k in ("views", "promoted_views", "saves", "applications", "reviews")}
        return Response({"period": {"start": start, "end": end, "days": days},
                         "totals": totals, "listings": listings})
