from django.contrib.auth.models import Group
from django.core.cache import cache
from django.core.management import call_command
from django.urls import reverse

from apps.audit.models import AuditLog
from apps.marketplace import moderation
from apps.marketplace.models import Listing, Report, Review
from tests.organizations.helpers import TenantTestCase


class ModeratorApiBase(TenantTestCase):
    def setUp(self):
        cache.clear()
        call_command("setup_moderators", verbosity=0)
        self.owner = self.make_user("owner")
        self.org = self.make_org("Nur Markaz", owner=self.owner)
        self.listing = self.make_listing("Ingliz tili")
        self.reporter = self.make_user("shikoyatchi")
        self.moderator = self.make_user("moderator")
        self.moderator.groups.add(Group.objects.get(name="Moderator"))

    def make_listing(self, title, org=None, status="published"):
        return Listing.objects.create(
            organization=org or self.org, kind="center", title=title, description="Tavsif",
            region="tashkent_city", phone="+998900000000", status=status,
        )

    def listing_report(self, listing=None, user=None):
        return moderation.report_listing(
            listing=listing or self.listing, user=user or self.reporter, reason="fraud", details="Soxta"
        )

    def review_report(self):
        review = Review.objects.create(
            listing=self.listing, author=self.make_user("sharhchi"), rating=1, text="Haqorat"
        )
        report = moderation.report_review(review=review, user=self.reporter, reason="inappropriate", details="")
        return review, report

    def as_moderator(self):
        self.login(self.moderator)


class AccessTests(ModeratorApiBase):
    def test_only_moderators_can_use_the_api(self):
        report = self.listing_report()
        urls = [
            ("get", reverse("mod-report-list")),
            ("get", reverse("mod-report-detail", args=[report.pk])),
            ("post", reverse("mod-report-resolve", args=[report.pk])),
            ("post", reverse("mod-listing-block", args=[self.listing.pk])),
            ("post", reverse("mod-listing-unblock", args=[self.listing.pk])),
            ("post", reverse("mod-review-hide", args=[1])),
        ]
        for who in (None, self.reporter, self.owner):  # kirmagan, oddiy foydalanuvchi, tashkilot egasi
            if who:
                self.login(who)
            for method, url in urls:
                self.assertEqual(getattr(self.client, method)(url, {}).status_code, 403, (who, url))
            self.client.force_authenticate(None)

    def test_inactive_moderator_is_rejected(self):
        self.moderator.is_active = False
        self.moderator.save()
        self.as_moderator()
        self.assertEqual(self.client.get(reverse("mod-report-list")).status_code, 403)

    def test_superuser_is_allowed(self):
        admin = self.make_user("admin", is_superuser=True, is_staff=True)
        self.login(admin)
        self.assertEqual(self.client.get(reverse("mod-report-list")).status_code, 200)

    def test_setup_command_is_idempotent(self):
        call_command("setup_moderators", verbosity=0)
        group = Group.objects.get(name="Moderator")
        self.assertEqual(group.permissions.count(), 6)


class ReportListTests(ModeratorApiBase):
    def test_lists_open_reports_from_all_organizations(self):
        other_org = self.make_org("Boshqa", owner=self.make_user("owner2"))
        self.listing_report()
        self.listing_report(listing=self.make_listing("Boshqa e'lon", org=other_org))
        self.as_moderator()
        data = self.client.get(reverse("mod-report-list")).json()
        self.assertEqual(data["count"], 2)
        self.assertEqual({row["organization"] for row in data["results"]}, {self.org.pk, other_org.pk})
        self.assertEqual(data["results"][0]["target_type"], "listing")

    def test_filters(self):
        self.listing_report()
        _, review_report = self.review_report()
        self.as_moderator()
        url = reverse("mod-report-list")
        self.assertEqual(self.client.get(url, {"target": "review"}).json()["count"], 1)
        self.assertEqual(self.client.get(url, {"target": "listing"}).json()["count"], 1)
        self.assertEqual(self.client.get(url, {"status": "dismissed"}).json()["count"], 0)
        self.assertEqual(self.client.get(url, {"status": "all"}).json()["count"], 2)
        self.assertEqual(self.client.get(url, {"status": "xato"}).status_code, 400)
        self.assertEqual(self.client.get(url, {"target": "xato"}).status_code, 400)

    def test_detail_shows_review_text_and_open_count(self):
        review, report = self.review_report()
        self.as_moderator()
        data = self.client.get(reverse("mod-report-detail", args=[report.pk])).json()
        self.assertEqual(data["target_type"], "review")
        self.assertEqual(data["review_text"], "Haqorat")
        self.assertEqual(data["open_reports_on_target"], 1)


class ActionTests(ModeratorApiBase):
    def test_resolve_with_action_blocks_listing_and_closes_other_reports(self):
        first = self.listing_report()
        second = self.listing_report(user=self.make_user("ikkinchi"))
        self.as_moderator()
        r = self.client.post(reverse("mod-report-resolve", args=[first.pk]),
                             {"action_taken": True, "note": "Aldov tasdiqlandi"})
        self.assertEqual(r.status_code, 200, r.content)
        self.listing.refresh_from_db()
        self.assertEqual(self.listing.status, "blocked")
        self.assertEqual(self.listing.moderation_note, "Aldov tasdiqlandi")
        second.refresh_from_db()
        self.assertEqual(second.status, "action_taken")
        self.assertTrue(AuditLog.objects.filter(action="report.resolved", actor=self.moderator).exists())
        self.assertTrue(AuditLog.objects.filter(action="listing.blocked", actor=self.moderator).exists())

    def test_action_requires_note(self):
        report = self.listing_report()
        self.as_moderator()
        r = self.client.post(reverse("mod-report-resolve", args=[report.pk]), {"action_taken": True, "note": " "})
        self.assertEqual(r.status_code, 400)
        self.listing.refresh_from_db()
        self.assertEqual(self.listing.status, "published")

    def test_dismiss_leaves_listing_alone(self):
        report = self.listing_report()
        self.as_moderator()
        r = self.client.post(reverse("mod-report-resolve", args=[report.pk]), {"action_taken": False})
        self.assertEqual(r.status_code, 200)
        report.refresh_from_db()
        self.assertEqual(report.status, "dismissed")
        self.assertEqual(report.resolved_by, self.moderator)
        self.listing.refresh_from_db()
        self.assertEqual(self.listing.status, "published")

    def test_resolving_twice_conflicts(self):
        report = self.listing_report()
        self.as_moderator()
        url = reverse("mod-report-resolve", args=[report.pk])
        self.assertEqual(self.client.post(url, {"action_taken": False}).status_code, 200)
        r = self.client.post(url, {"action_taken": False})
        self.assertEqual(r.status_code, 409)
        self.assertEqual(self.error_code(r), "report_closed")

    def test_review_report_hides_review(self):
        review, report = self.review_report()
        self.as_moderator()
        r = self.client.post(reverse("mod-report-resolve", args=[report.pk]),
                             {"action_taken": True, "note": "Haqorat"})
        self.assertEqual(r.status_code, 200)
        review.refresh_from_db()
        self.assertEqual(review.status, "hidden")

    def test_block_and_unblock_listing(self):
        self.as_moderator()
        url = reverse("mod-listing-block", args=[self.listing.pk])
        self.assertEqual(self.client.post(url, {}).status_code, 400)  # izoh shart
        r = self.client.post(url, {"note": "Qoidabuzarlik"})
        self.assertEqual((r.status_code, r.json()["status"]), (200, "blocked"))
        # qayta bloklash zararsiz
        self.assertEqual(self.client.post(url, {"note": "Qoidabuzarlik"}).status_code, 200)
        r = self.client.post(reverse("mod-listing-unblock", args=[self.listing.pk]))
        self.assertEqual((r.status_code, r.json()["status"]), (200, "draft"))

    def test_hide_review(self):
        review, _ = self.review_report()
        self.as_moderator()
        r = self.client.post(reverse("mod-review-hide", args=[review.pk]))
        self.assertEqual((r.status_code, r.json()["status"]), (200, "hidden"))

    def test_unknown_objects_are_404(self):
        self.as_moderator()
        self.assertEqual(self.client.post(reverse("mod-listing-block", args=[9999]), {"note": "x"}).status_code, 404)
        self.assertEqual(self.client.post(reverse("mod-review-hide", args=[9999])).status_code, 404)
        self.assertEqual(self.client.get(reverse("mod-report-detail", args=[9999])).status_code, 404)
