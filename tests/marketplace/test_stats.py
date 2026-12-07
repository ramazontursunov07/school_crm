from datetime import datetime, time, timedelta
from decimal import Decimal

from django.core.cache import cache
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient

from apps.marketplace import promotions
from apps.marketplace.models import (
    AdPlacement,
    Application,
    Listing,
    ListingDailyStat,
    Promotion,
    Review,
    SavedListing,
)
from apps.organizations.roles import Role
from tests.organizations.helpers import TenantTestCase


class StatsBase(TenantTestCase):
    def setUp(self):
        cache.clear()
        self.owner = self.make_user("owner")
        self.org = self.make_org("Nur Markaz", owner=self.owner)
        self.listing = self.make_listing("Ingliz tili")
        self.url = reverse("catalog-detail", args=[self.listing.slug])

    def make_listing(self, title, org=None, status="published"):
        return Listing.objects.create(
            organization=org or self.org, kind="center", title=title, description="x",
            region="tashkent_city", phone="+998900000000", status=status,
        )

    def visit(self, ip="1.1.1.1", agent="a", url=None):
        return APIClient().get(url or self.url, REMOTE_ADDR=ip, HTTP_USER_AGENT=agent)

    def stats(self, listing=None, **params):
        self.login(self.owner)
        return self.client.get(
            reverse("listing-stats", args=[self.org.pk, (listing or self.listing).pk]), params)


class ViewCountTests(StatsBase):
    def test_view_counted_once_per_visitor_per_hour(self):
        self.assertEqual(self.visit().status_code, 200)
        self.visit()
        self.visit()
        self.assertEqual(ListingDailyStat.objects.get().views, 1)
        self.visit(ip="2.2.2.2")
        self.visit(ip="1.1.1.1", agent="boshqa")
        self.assertEqual(ListingDailyStat.objects.get().views, 3)

    def test_one_row_per_day(self):
        for i in range(5):
            self.visit(ip=f"3.3.3.{i}")
        self.assertEqual(ListingDailyStat.objects.count(), 1)
        self.assertEqual(ListingDailyStat.objects.get().views, 5)

    def test_unpublished_or_missing_not_counted(self):
        draft = self.make_listing("Qoralama", status="draft")
        self.assertEqual(self.visit(url=reverse("catalog-detail", args=[draft.slug])).status_code, 404)
        self.assertEqual(ListingDailyStat.objects.count(), 0)

    def test_list_endpoint_does_not_count(self):
        APIClient().get(reverse("catalog-list"))
        self.assertEqual(ListingDailyStat.objects.count(), 0)

    def test_no_personal_data_stored(self):
        self.visit(ip="9.9.9.9")
        fields = {f.name for f in ListingDailyStat._meta.get_fields()}
        self.assertEqual(fields, {"id", "listing", "date", "views", "promoted_views"})

    def test_counting_failure_does_not_break_page(self):
        from unittest import mock

        with mock.patch("apps.marketplace.stats.ListingDailyStat.objects.filter", side_effect=RuntimeError):
            self.assertEqual(self.visit(ip="7.7.7.7").status_code, 200)

    def test_promoted_views_counted_separately(self):
        placement = AdPlacement.objects.create(code="top", name="Top", price_per_day=Decimal("100"))
        self.login(self.owner)
        r = self.client.post(reverse("promotion-list", args=[self.org.pk]),
                             {"listing": self.listing.pk, "placement": "top", "days": 3})
        p = Promotion.objects.get(pk=r.json()["id"])
        self.visit(ip="1.1.1.1")  # hali to'lanmagan
        inv = p.invoice
        promotions.record_payment(invoice=inv, amount=inv.amount, currency=inv.currency,
                                  method="cash", external_id="C1")
        self.visit(ip="2.2.2.2")
        s = ListingDailyStat.objects.get()
        self.assertEqual((s.views, s.promoted_views), (2, 1))


class DuplicateViewTests(StatsBase):
    def views(self):
        row = ListingDailyStat.objects.first()
        return row.views if row else 0

    def test_bots_and_empty_agents_not_counted(self):
        for agent in ("Googlebot/2.1", "curl/8.0", "python-requests/2.31", "HeadlessChrome", ""):
            self.visit(ip="5.5.5.5", agent=agent)
        self.assertEqual(self.views(), 0)

    def test_head_request_not_counted(self):
        APIClient().head(self.url, REMOTE_ADDR="6.6.6.6", HTTP_USER_AGENT="Mozilla/5.0")
        self.assertEqual(self.views(), 0)

    def test_rotating_user_agents_from_one_ip_is_capped(self):
        from apps.marketplace import stats

        for i in range(stats.MAX_VIEWS_PER_IP_PER_HOUR + 20):
            self.visit(ip="8.8.8.8", agent=f"Mozilla/5.0 v{i}")
        self.assertEqual(self.views(), stats.MAX_VIEWS_PER_IP_PER_HOUR)

    def test_forged_forwarded_header_is_ignored_without_proxies(self):
        for i in range(3):
            APIClient().get(self.url, REMOTE_ADDR="4.4.4.4", HTTP_USER_AGENT="Mozilla/5.0",
                            HTTP_X_FORWARDED_FOR=f"10.0.0.{i}")
        self.assertEqual(self.views(), 1)

    def test_failed_write_does_not_lock_visitor_out(self):
        from unittest import mock

        with mock.patch("apps.marketplace.stats.ListingDailyStat.objects.filter", side_effect=RuntimeError):
            self.visit(ip="7.7.7.7")
        self.visit(ip="7.7.7.7")
        self.assertEqual(self.views(), 1)


class StatsApiTests(StatsBase):
    def test_listing_stats_totals_and_daily(self):
        self.visit(ip="1.1.1.1")
        self.visit(ip="1.1.1.2")
        yesterday = timezone.localdate() - timedelta(days=1)
        ListingDailyStat.objects.create(listing=self.listing, date=yesterday, views=10, promoted_views=4)
        u1, u2 = self.make_user("u1"), self.make_user("u2")
        SavedListing.objects.create(user=u1, listing=self.listing)
        SavedListing.objects.create(user=u2, listing=self.listing)
        Application.objects.create(listing=self.listing, organization=self.org, applicant=u1,
                                   name="Ali", phone="+998901112233")
        Review.objects.create(listing=self.listing, author=u1, rating=5)
        Review.objects.create(listing=self.listing, author=u2, rating=1, status="hidden")
        d = self.stats(days=7).json()
        self.assertEqual(d["period"]["days"], 7)
        self.assertEqual(len(d["daily"]), 7)
        self.assertEqual(d["totals"], {"views": 12, "promoted_views": 4, "saves": 2,
                                       "applications": 1, "reviews": 1})
        self.assertEqual(d["daily"][-1]["views"], 2)
        self.assertEqual(d["daily"][-2]["views"], 10)

    def test_period_boundaries(self):
        old = timezone.localdate() - timedelta(days=40)
        ListingDailyStat.objects.create(listing=self.listing, date=old, views=99)
        self.assertEqual(self.stats(days=30).json()["totals"]["views"], 0)
        self.assertEqual(self.stats(days=60).json()["totals"]["views"], 99)

    def test_days_validation(self):
        for v in ("0", "366", "abc", "-1"):
            self.assertEqual(self.stats(days=v).status_code, 400, v)

    def test_org_summary(self):
        other = self.make_listing("Ikkinchi")
        ListingDailyStat.objects.create(listing=self.listing, date=timezone.localdate(), views=5)
        ListingDailyStat.objects.create(listing=other, date=timezone.localdate(), views=9)
        self.login(self.owner)
        d = self.client.get(reverse("org-stats", args=[self.org.pk])).json()
        self.assertEqual(d["totals"]["views"], 14)
        self.assertEqual([x["title"] for x in d["listings"]], ["Ikkinchi", "Ingliz tili"])

    def test_roles(self):
        teacher = self.make_user("teacher")
        self.join(teacher, self.org, Role.TEACHER)
        self.login(teacher)
        self.assertEqual(self.client.get(reverse("org-stats", args=[self.org.pk])).status_code, 200)
        self.client.force_authenticate(None)
        self.assertIn(self.client.get(reverse("org-stats", args=[self.org.pk])).status_code, (401, 403))

    def test_isolation(self):
        self.visit()
        other_owner = self.make_user("o2")
        other = self.make_org("Boshqa", owner=other_owner)
        self.login(other_owner)
        r = self.client.get(reverse("listing-stats", args=[other.pk, self.listing.pk]))
        self.assertEqual(r.status_code, 404)
        r = self.client.get(reverse("listing-stats", args=[self.org.pk, self.listing.pk]))
        self.assertEqual(r.status_code, 404)  # a'zo emas
        self.assertEqual(self.client.get(reverse("org-stats", args=[other.pk])).json()["totals"]["views"], 0)

    def test_stats_available_for_unpublished_and_without_subscription(self):
        from apps.billing.models import Subscription

        Subscription.objects.filter(organization=self.org).delete()
        Listing.objects.filter(pk=self.listing.pk).update(status="archived")
        self.assertEqual(self.stats().status_code, 200)


class DateBoundaryTests(StatsBase):
    """Davr chegaralari: mahalliy vaqt bo'yicha [boshlanish 00:00, oxirgi kun+1 00:00)."""

    def at(self, day, hour, minute, second=0):
        return timezone.make_aware(datetime.combine(day, time(hour, minute, second)))

    def make_events(self):
        today = timezone.localdate()
        start = today - timedelta(days=2)  # days=3
        moments = {
            "before": self.at(start - timedelta(days=1), 23, 59, 59),  # davrga kirmaydi
            "first": self.at(start, 0, 0, 0),  # kiradi
            "last": self.at(today, 23, 59, 59),  # kiradi
        }
        for index, (name, moment) in enumerate(moments.items()):
            user = self.make_user(f"u{index}")
            SavedListing.objects.filter(pk=SavedListing.objects.create(user=user, listing=self.listing).pk).update(
                created_at=moment)
            application = Application.objects.create(
                listing=self.listing, organization=self.org, applicant=user, name=name, phone="+998901112233")
            Application.objects.filter(pk=application.pk).update(created_at=moment)
            review = Review.objects.create(listing=self.listing, author=user, rating=5)
            Review.objects.filter(pk=review.pk).update(created_at=moment)
        return start, today

    def test_listing_stats_include_edges_exclude_outside(self):
        start, today = self.make_events()
        data = self.stats(days=3).json()
        self.assertEqual(data["period"]["start"], start.isoformat())
        self.assertEqual(data["totals"]["saves"], 2)
        self.assertEqual(data["totals"]["applications"], 2)
        self.assertEqual(data["totals"]["reviews"], 2)
        self.assertEqual(data["daily"][0]["saves"], 1)  # kun boshi 00:00
        self.assertEqual(data["daily"][-1]["saves"], 1)  # kun oxiri 23:59:59

    def test_org_summary_matches_listing_stats(self):
        self.make_events()
        listing_totals = self.stats(days=3).json()["totals"]
        self.login(self.owner)
        org = self.client.get(reverse("org-stats", args=[self.org.pk]), {"days": 3}).json()
        self.assertEqual(org["totals"], listing_totals)

    def test_one_day_period_is_today_only(self):
        today = timezone.localdate()
        ListingDailyStat.objects.create(listing=self.listing, date=today - timedelta(days=1), views=5)
        ListingDailyStat.objects.create(listing=self.listing, date=today, views=2)
        data = self.stats(days=1).json()
        self.assertEqual(len(data["daily"]), 1)
        self.assertEqual(data["totals"]["views"], 2)
