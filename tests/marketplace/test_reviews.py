from django.core.cache import cache
from django.db import IntegrityError, transaction
from django.urls import reverse
from rest_framework.test import APIClient

from apps.audit.models import AuditLog
from apps.marketplace.models import Listing, Review
from tests.organizations.helpers import TenantTestCase


class ReviewTests(TenantTestCase):
    def setUp(self):
        cache.clear()
        self.owner = self.make_user("owner")
        self.org = self.make_org("Nur Markaz", owner=self.owner)
        self.listing = self.make_listing("Ingliz tili")
        self.reviewer = self.make_user("sharhchi", first_name="Aziz")
        self.anon = APIClient()
        self.mine = reverse("review-mine", args=[self.listing.slug])
        self.public = reverse("review-list", args=[self.listing.slug])

    def make_listing(self, title, status="published"):
        return Listing.objects.create(
            organization=self.org, kind="center", title=title, description="Tavsif",
            region="tashkent_city", phone="+998900000000", status=status,
        )

    def put(self, rating=5, text="Yaxshi markaz", url=None):
        return self.client.put(url or self.mine, {"rating": rating, "text": text})

    def public_reviews(self):
        r = self.anon.get(self.public)
        self.assertEqual(r.status_code, 200, r.content)
        return r.json()["results"]

    def test_create_then_update_keeps_single_review(self):
        self.login(self.reviewer)
        first = self.put(5)
        second = self.put(3, "O'rtacha")

        self.assertEqual((first.status_code, second.status_code), (201, 200))
        self.assertEqual(Review.objects.count(), 1)
        self.assertEqual(Review.objects.get().rating, 3)

    def test_repeating_same_request_changes_nothing(self):
        self.login(self.reviewer)
        self.put(4, "Yaxshi")
        before = AuditLog.objects.count()

        response = self.put(4, "Yaxshi")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(AuditLog.objects.count(), before)

    def test_login_required_to_write(self):
        self.assertEqual(self.anon.put(self.mine, {"rating": 5}).status_code, 401)

    def test_invalid_rating_rejected(self):
        self.login(self.reviewer)
        for bad in (0, 6, -1, "yaxshi", None):
            self.assertEqual(self.put(bad).status_code, 400, bad)
        self.assertEqual(self.put(5, "x" * 2001).status_code, 400)
        self.assertEqual(Review.objects.count(), 0)

    def test_rating_only_review_is_allowed(self):
        self.login(self.reviewer)
        self.assertEqual(self.client.put(self.mine, {"rating": 4}).status_code, 201)

    def test_own_organization_cannot_review(self):
        self.login(self.owner)
        response = self.put()
        self.assertEqual(response.status_code, 403)
        self.assertEqual(self.error_code(response), "own_listing")
        self.assertEqual(Review.objects.count(), 0)

    def test_unpublished_listing_cannot_be_reviewed(self):
        draft = self.make_listing("Qoralama", status="draft")
        self.login(self.reviewer)
        self.assertEqual(self.put(url=reverse("review-mine", args=[draft.slug])).status_code, 404)
        self.assertEqual(
            self.anon.get(reverse("review-list", args=[draft.slug])).status_code, 404
        )

    def test_public_list_shows_name_only(self):
        self.login(self.reviewer)
        self.put(5, "Zo'r")

        data = self.public_reviews()

        self.assertEqual(len(data), 1)
        self.assertEqual(data[0]["author_name"], "Aziz")
        self.assertEqual(set(data[0]), {"id", "rating", "text", "author_name", "created_at"})
        self.assertNotIn("sharhchi", str(data))
        self.assertNotIn("@", str(data))

    def test_author_without_first_name_is_anonymous(self):
        other = self.make_user("ismsiz")
        self.login(other)
        self.put()
        self.assertEqual(self.public_reviews()[0]["author_name"], "Foydalanuvchi")

    def test_catalog_shows_average_and_count(self):
        for name, rating in (("a1", 5), ("a2", 4), ("a3", 4)):
            self.login(self.make_user(name))
            self.put(rating)

        detail = self.anon.get(reverse("catalog-detail", args=[self.listing.slug])).json()
        listed = self.anon.get(reverse("catalog-list")).json()["results"][0]

        self.assertEqual(detail["rating_count"], 3)
        self.assertEqual(detail["rating_avg"], 4.3)
        self.assertEqual(listed["rating_count"], 3)

    def test_catalog_without_reviews(self):
        detail = self.anon.get(reverse("catalog-detail", args=[self.listing.slug])).json()
        self.assertEqual((detail["rating_avg"], detail["rating_count"]), (None, 0))

    def test_hidden_review_is_excluded_everywhere(self):
        self.login(self.reviewer)
        self.put(1, "Yomon")
        Review.objects.update(status="hidden")

        detail = self.anon.get(reverse("catalog-detail", args=[self.listing.slug])).json()

        self.assertEqual(self.public_reviews(), [])
        self.assertEqual((detail["rating_avg"], detail["rating_count"]), (None, 0))

    def test_author_cannot_edit_or_delete_hidden_review(self):
        self.login(self.reviewer)
        self.put(1, "Yomon")
        Review.objects.update(status="hidden")

        edit = self.put(5, "Tuzatdim")
        remove = self.client.delete(self.mine)

        self.assertEqual((edit.status_code, remove.status_code), (403, 403))
        self.assertEqual(self.error_code(edit), "review_hidden")
        self.assertEqual(Review.objects.get().rating, 1)

    def test_get_and_delete_own_review(self):
        self.login(self.reviewer)
        self.assertEqual(self.client.get(self.mine).status_code, 404)
        self.put(4)

        mine = self.client.get(self.mine)
        removed = self.client.delete(self.mine)

        self.assertEqual(mine.json()["rating"], 4)
        self.assertEqual(removed.status_code, 204)
        self.assertEqual(Review.objects.count(), 0)
        self.assertEqual(self.client.delete(self.mine).status_code, 404)

    def test_users_cannot_touch_each_others_reviews(self):
        self.login(self.reviewer)
        self.put(5)
        other = self.make_user("boshqa")
        self.login(other)

        self.assertEqual(self.client.get(self.mine).status_code, 404)
        self.assertEqual(self.client.delete(self.mine).status_code, 404)
        self.assertEqual(Review.objects.count(), 1)

    def test_database_allows_one_review_per_author(self):
        Review.objects.create(listing=self.listing, author=self.reviewer, rating=5)
        with self.assertRaises(IntegrityError), transaction.atomic():
            Review.objects.create(listing=self.listing, author=self.reviewer, rating=4)

    def test_database_rejects_rating_out_of_range(self):
        for bad in (0, 6):
            with self.assertRaises(IntegrityError), transaction.atomic():
                Review.objects.create(listing=self.listing, author=self.reviewer, rating=bad)

    def test_review_survives_author_deletion(self):
        Review.objects.create(listing=self.listing, author=self.reviewer, rating=5)
        self.reviewer.delete()
        self.assertEqual(self.public_reviews()[0]["author_name"], "Foydalanuvchi")

    def test_actions_are_audited(self):
        self.login(self.reviewer)
        self.put(5)
        self.put(2, "Fikrim o'zgardi")
        self.client.delete(self.mine)

        actions = list(
            AuditLog.objects.filter(action__startswith="review.")
            .order_by("id")
            .values_list("action", flat=True)
        )

        self.assertEqual(actions, ["review.created", "review.updated", "review.deleted"])
        self.assertEqual(AuditLog.objects.filter(action="review.created").get().organization, self.org)
        