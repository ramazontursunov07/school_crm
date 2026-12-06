from unittest import mock

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.db import IntegrityError, transaction
from django.test import TestCase
from django.urls import reverse
from rest_framework.test import APIClient

from apps.audit.models import AuditLog
from apps.marketplace import moderation
from apps.marketplace.models import Listing, Report, Review
from apps.organizations.models import Organization
from tests.organizations.helpers import TenantTestCase

User = get_user_model()


class ModerationBase(TenantTestCase):
    def setUp(self):
        cache.clear()
        self.owner = self.make_user("owner")
        self.org = self.make_org("Nur Markaz", owner=self.owner)
        self.listing = self.make_listing("Ingliz tili")
        self.user = self.make_user("mijoz")
        self.moderator = self.make_user("moderator", is_staff=True)
        self.anon = APIClient()

    def make_listing(self, title, status="published"):
        return Listing.objects.create(
            organization=self.org, kind="center", title=title, description="Tavsif",
            region="tashkent_city", phone="+998900000000", status=status,
        )

    def report_url(self, listing=None):
        return reverse("report-listing", args=[(listing or self.listing).slug])

    def review_report_url(self, review, listing=None):
        return reverse("report-review", args=[(listing or self.listing).slug, review.pk])

    def report(self, user=None, listing=None, reason="fraud", details="Soxta ma'lumot"):
        if user:
            self.login(user)
        return self.client.post(self.report_url(listing), {"reason": reason, "details": details})

    def make_review(self, author=None, listing=None, text="Yomon markaz"):
        author = author or self.make_user("sharhchi")
        return Review.objects.create(listing=listing or self.listing, author=author, rating=1, text=text)

    def resolve(self, report, action_taken, note="Aldov tasdiqlandi"):
        return moderation.resolve_report(
            report=report, action_taken=action_taken, note=note, actor=self.moderator
        )

    def org_listing_url(self, name="listing-detail"):
        return reverse(name, args=[self.org.pk, self.listing.pk])


class ReportCreateTests(ModerationBase):
    def test_login_required(self):
        self.assertEqual(self.anon.post(self.report_url(), {"reason": "spam"}).status_code, 403)
        self.assertEqual(self.anon.get(reverse("report-mine")).status_code, 403)

    def test_report_listing(self):
        response = self.report(self.user)

        self.assertEqual(response.status_code, 201, response.content)
        data = response.json()
        self.assertEqual((data["status"], data["target_type"]), ("open", "listing"))
        self.assertEqual(data["listing_slug"], self.listing.slug)
        report = Report.objects.get()
        self.assertEqual((report.reporter, report.listing, report.review), (self.user, self.listing, None))

    def test_own_organization_cannot_report_its_listing(self):
        response = self.report(self.owner)
        self.assertEqual(response.status_code, 403)
        self.assertEqual(self.error_code(response), "own_listing")

    def test_only_published_listing_can_be_reported(self):
        draft = self.make_listing("Qoralama", status="draft")
        self.assertEqual(self.report(self.user, listing=draft).status_code, 404)

    def test_invalid_input_rejected(self):
        self.login(self.user)
        for payload in ({}, {"reason": "xato"}, {"reason": "spam", "details": "x" * 501}):
            self.assertEqual(self.client.post(self.report_url(), payload).status_code, 400, payload)
        self.assertEqual(Report.objects.count(), 0)

    def test_details_are_optional(self):
        self.login(self.user)
        self.assertEqual(self.client.post(self.report_url(), {"reason": "spam"}).status_code, 201)

    def test_duplicate_open_report_gets_clear_message(self):
        self.report(self.user)

        response = self.report(self.user)

        self.assertEqual(response.status_code, 409)
        self.assertEqual(self.error_code(response), "report_exists")
        self.assertIn("allaqachon shikoyat yuborgansiz", response.json()["error"]["message"])
        self.assertEqual(Report.objects.count(), 1)

    def test_can_report_again_after_it_was_resolved(self):
        self.report(self.user)
        self.resolve(Report.objects.get(), action_taken=False)
        Listing.objects.update(status="published")  # e'lon hali ham nashrda
        self.assertEqual(self.report(self.user).status_code, 201)
        self.assertEqual(Report.objects.count(), 2)

    def test_creation_is_audited_for_the_listing_organization(self):
        self.report(self.user)
        log = AuditLog.objects.get(action="report.created")
        self.assertEqual((log.organization, log.actor), (self.org, self.user))

    def test_creation_is_throttled_per_user(self):
        self.login(self.user)
        with mock.patch.object(
            moderation.ReportCreateThrottle, "THROTTLE_RATES", {"report_create": "2/hour"}
        ):
            codes = [self.report().status_code for _ in range(3)]
        self.assertEqual(codes, [201, 409, 429])

    def test_report_review(self):
        review = self.make_review()
        self.login(self.user)

        response = self.client.post(self.review_report_url(review), {"reason": "inappropriate"})

        self.assertEqual(response.status_code, 201, response.content)
        self.assertEqual(response.json()["target_type"], "review")
        self.assertEqual(Report.objects.get().review, review)

    def test_listing_owner_can_report_a_review_of_its_listing(self):
        review = self.make_review()
        self.login(self.owner)
        response = self.client.post(self.review_report_url(review), {"reason": "fraud"})
        self.assertEqual(response.status_code, 201)

    def test_cannot_report_own_review(self):
        review = self.make_review(author=self.user)
        self.login(self.user)
        response = self.client.post(self.review_report_url(review), {"reason": "spam"})
        self.assertEqual(response.status_code, 403)
        self.assertEqual(self.error_code(response), "own_review")

    def test_hidden_or_foreign_review_not_found(self):
        review = self.make_review()
        other = self.make_listing("Matematika")
        self.login(self.user)

        wrong_listing = self.client.post(self.review_report_url(review, listing=other), {"reason": "spam"})
        Review.objects.update(status="hidden")
        hidden = self.client.post(self.review_report_url(review), {"reason": "spam"})

        self.assertEqual((wrong_listing.status_code, hidden.status_code), (404, 404))

    def test_duplicate_review_report_conflicts(self):
        review = self.make_review()
        self.login(self.user)
        self.client.post(self.review_report_url(review), {"reason": "spam"})
        response = self.client.post(self.review_report_url(review), {"reason": "fraud"})
        self.assertEqual(self.error_code(response), "report_exists")

    def test_database_requires_exactly_one_target(self):
        review = self.make_review()
        for kwargs in ({}, {"listing": self.listing, "review": review}):
            with self.assertRaises(IntegrityError), transaction.atomic():
                Report.objects.create(reporter=self.user, reason="spam", **kwargs)

    def test_database_allows_one_open_report_per_user_and_listing(self):
        Report.objects.create(reporter=self.user, listing=self.listing, reason="spam")
        with self.assertRaises(IntegrityError), transaction.atomic():
            Report.objects.create(reporter=self.user, listing=self.listing, reason="fraud")

    def test_my_reports_are_private_and_hide_moderator_note(self):
        self.report(self.user)
        self.resolve(Report.objects.get(), action_taken=True, note="Ichki izoh")
        self.login(self.make_user("boshqa"))
        self.assertEqual(self.client.get(reverse("report-mine")).json()["results"], [])

        self.login(self.user)
        item = self.client.get(reverse("report-mine")).json()["results"][0]

        self.assertEqual(item["status"], "action_taken")
        self.assertNotIn("resolution_note", item)
        self.assertNotIn("Ichki izoh", str(item))


class ModerationTests(ModerationBase):
    def test_action_taken_blocks_listing_and_closes_sibling_reports(self):
        self.report(self.user)
        self.report(self.make_user("ikkinchi"), reason="spam")
        other = self.make_listing("Matematika")
        self.report(self.user, listing=other)
        first = Report.objects.filter(listing=self.listing).first()

        self.resolve(first, action_taken=True, note="Aldov tasdiqlandi")

        self.listing.refresh_from_db()
        self.assertEqual((self.listing.status, self.listing.moderation_note), ("blocked", "Aldov tasdiqlandi"))
        self.assertEqual(
            set(Report.objects.filter(listing=self.listing).values_list("status", flat=True)),
            {"action_taken"},
        )
        self.assertEqual(Report.objects.get(listing=other).status, "open")  # boshqa e'lon tegilmaydi
        first.refresh_from_db()
        self.assertEqual((first.resolved_by, first.resolution_note), (self.moderator, "Aldov tasdiqlandi"))
        self.assertIsNotNone(first.resolved_at)

    def test_blocked_listing_leaves_the_catalog(self):
        self.report(self.user)
        self.resolve(Report.objects.get(), action_taken=True)
        self.assertEqual(self.anon.get(reverse("catalog-detail", args=[self.listing.slug])).status_code, 404)
        self.assertEqual(self.anon.get(reverse("catalog-list")).json()["results"], [])
        self.assertEqual(self.report(self.user).status_code, 404)  # bloklangan e'londan shikoyat kerak emas

    def test_actions_are_audited(self):
        self.report(self.user)
        self.resolve(Report.objects.get(), action_taken=True)
        actions = set(AuditLog.objects.values_list("action", flat=True))
        self.assertTrue({"report.created", "listing.blocked", "report.resolved"} <= actions)
        log = AuditLog.objects.get(action="report.resolved")
        self.assertEqual(log.organization, self.org)
        self.assertEqual(log.metadata, {"decision": "action_taken", "closed": 1})

    def test_note_is_required_when_taking_action(self):
        self.report(self.user)
        with self.assertRaises(ValueError):
            self.resolve(Report.objects.get(), action_taken=True, note="   ")
        self.listing.refresh_from_db()
        self.assertEqual((self.listing.status, Report.objects.get().status), ("published", "open"))

    def test_dismissed_report_changes_nothing_else(self):
        self.report(self.user)
        self.report(self.make_user("ikkinchi"))
        first = Report.objects.order_by("id").first()

        self.resolve(first, action_taken=False, note="")

        self.listing.refresh_from_db()
        self.assertEqual(self.listing.status, "published")
        self.assertEqual(
            list(Report.objects.order_by("id").values_list("status", flat=True)),
            ["dismissed", "open"],
        )

    def test_report_cannot_be_resolved_twice(self):
        self.report(self.user)
        report = Report.objects.get()
        self.resolve(report, action_taken=False)
        with self.assertRaises(ValueError):
            self.resolve(report, action_taken=True)
        self.listing.refresh_from_db()
        self.assertEqual(self.listing.status, "published")

    def test_review_report_hides_review(self):
        review = self.make_review()
        self.login(self.user)
        self.client.post(self.review_report_url(review), {"reason": "inappropriate"})

        self.resolve(Report.objects.get(), action_taken=True, note="Haqoratli")

        review.refresh_from_db()
        self.assertEqual(review.status, "hidden")
        self.assertEqual(self.anon.get(reverse("review-list", args=[self.listing.slug])).json()["results"], [])
        self.listing.refresh_from_db()
        self.assertEqual(self.listing.status, "published")  # e'longa tegilmaydi
        self.assertTrue(AuditLog.objects.filter(action="review.moderated").exists())

    def test_owner_sees_block_reason_but_cannot_change_listing(self):
        self.report(self.user)
        self.resolve(Report.objects.get(), action_taken=True, note="Aldov tasdiqlandi")
        self.login(self.owner)

        detail = self.client.get(self.org_listing_url())
        self.assertEqual(detail.status_code, 200)
        self.assertEqual((detail.json()["status"], detail.json()["moderation_note"]), ("blocked", "Aldov tasdiqlandi"))

        attempts = {
            "patch": self.client.patch(self.org_listing_url(), {"title": "Yangi nom"}),
            "publish": self.client.post(self.org_listing_url("listing-publish")),
            "unpublish": self.client.post(self.org_listing_url("listing-unpublish")),
            "archive": self.client.post(self.org_listing_url("listing-archive")),
        }
        for name, response in attempts.items():
            self.assertEqual(response.status_code, 409, name)
            self.assertEqual(self.error_code(response), "listing_blocked", name)
            self.assertIn("Aldov tasdiqlandi", response.json()["error"]["message"], name)
        self.listing.refresh_from_db()
        self.assertEqual((self.listing.status, self.listing.title), ("blocked", "Ingliz tili"))

    def test_report_details_and_reporter_never_reach_the_owner(self):
        self.report(self.user, details="Maxfiy tafsilot")
        self.login(self.owner)
        body = self.client.get(self.org_listing_url()).content.decode()
        self.assertNotIn("Maxfiy tafsilot", body)
        self.assertNotIn("mijoz", body)

    def test_unblock_returns_listing_to_draft_and_owner_can_republish(self):
        self.report(self.user)
        self.resolve(Report.objects.get(), action_taken=True)

        moderation.unblock_listing(listing=self.listing, actor=self.moderator)

        self.listing.refresh_from_db()
        self.assertEqual((self.listing.status, self.listing.moderation_note), ("draft", ""))
        self.assertEqual(self.anon.get(reverse("catalog-detail", args=[self.listing.slug])).status_code, 404)
        self.login(self.owner)
        self.assertEqual(self.client.post(self.org_listing_url("listing-publish")).status_code, 200)
        self.assertEqual(self.anon.get(reverse("catalog-detail", args=[self.listing.slug])).status_code, 200)
        self.assertTrue(AuditLog.objects.filter(action="listing.unblocked").exists())

    def test_unblock_of_normal_listing_does_nothing(self):
        moderation.unblock_listing(listing=self.listing, actor=self.moderator)
        self.listing.refresh_from_db()
        self.assertEqual(self.listing.status, "published")
        self.assertFalse(AuditLog.objects.filter(action="listing.unblocked").exists())


class ModerationAdminTests(TestCase):
    def setUp(self):
        self.boss = User.objects.create_superuser(
            username="boss", email="boss@example.com", password="Test-parol-12345"
        )
        self.client.force_login(self.boss)
        self.reporter = User.objects.create_user(username="shikoyatchi", password="Test-parol-12345")
        org = Organization.objects.create(name="Markaz", type=Organization.Type.LEARNING_CENTER)
        self.listing = Listing.objects.create(
            organization=org, kind="center", title="Ingliz tili", description="T",
            region="tashkent_city", phone="+998900000000", status="published",
        )
        self.report = Report.objects.create(reporter=self.reporter, listing=self.listing, reason="fraud")
        self.url = reverse("admin:marketplace_report_change", args=[self.report.pk])

    def test_action_taken_with_note_blocks_listing(self):
        response = self.client.post(self.url, {"status": "action_taken", "resolution_note": "Aldov"})

        self.assertEqual(response.status_code, 302)
        self.listing.refresh_from_db()
        self.report.refresh_from_db()
        self.assertEqual((self.listing.status, self.listing.moderation_note), ("blocked", "Aldov"))
        self.assertEqual((self.report.status, self.report.resolved_by), ("action_taken", self.boss))

    def test_action_taken_without_note_is_rejected(self):
        response = self.client.post(self.url, {"status": "action_taken", "resolution_note": ""})

        self.assertEqual(response.status_code, 200)  # forma xato bilan qayta ochiladi
        self.listing.refresh_from_db()
        self.report.refresh_from_db()
        self.assertEqual((self.listing.status, self.report.status), ("published", "open"))

    def test_dismissed_keeps_listing(self):
        self.client.post(self.url, {"status": "dismissed", "resolution_note": ""})
        self.listing.refresh_from_db()
        self.report.refresh_from_db()
        self.assertEqual((self.listing.status, self.report.status), ("published", "dismissed"))

    def test_resolved_report_cannot_be_reopened_or_changed(self):
        self.client.post(self.url, {"status": "dismissed", "resolution_note": "Asossiz"})
        self.client.post(self.url, {"status": "open", "resolution_note": "Boshqa"})
        self.report.refresh_from_db()
        self.assertEqual((self.report.status, self.report.resolution_note), ("dismissed", "Asossiz"))

    def test_dismiss_action(self):
        response = self.client.post(
            reverse("admin:marketplace_report_changelist"),
            {"action": "dismiss_reports", "_selected_action": [self.report.pk]},
        )
        self.assertEqual(response.status_code, 302)
        self.report.refresh_from_db()
        self.assertEqual(self.report.status, "dismissed")

    def test_unblock_action(self):
        moderation.block_listing(listing=self.listing, note="Sabab", actor=self.boss)
        response = self.client.post(
            reverse("admin:marketplace_listing_changelist"),
            {"action": "unblock_listings", "_selected_action": [self.listing.pk]},
        )
        self.assertEqual(response.status_code, 302)
        self.listing.refresh_from_db()
        self.assertEqual(self.listing.status, "draft")

    def test_listing_status_cannot_be_edited_directly_in_admin(self):
        url = reverse("admin:marketplace_listing_change", args=[self.listing.pk])
        self.client.post(url, {
            "organization": self.listing.organization_id, "kind": "center", "title": "Ingliz tili",
            "description": "T", "region": "tashkent_city", "city": "", "address": "",
            "phone": "+998900000000", "currency": "UZS", "status": "blocked",
            "created_by": self.reporter.pk,
        })
        self.listing.refresh_from_db()
        self.assertEqual(self.listing.status, "published")

    def test_cannot_add_or_delete_reports(self):
        self.assertEqual(self.client.get(reverse("admin:marketplace_report_add")).status_code, 403)
        self.assertEqual(
            self.client.post(reverse("admin:marketplace_report_delete", args=[self.report.pk]), {"post": "yes"}).status_code,
            403,
        )
        self.assertEqual(Report.objects.count(), 1)
