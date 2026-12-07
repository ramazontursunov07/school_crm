from unittest import mock

from django.core.cache import cache
import threading

from django.contrib.auth import get_user_model
from django.db import IntegrityError, connection, transaction
from django.test import TransactionTestCase
from django.urls import reverse
from rest_framework.test import APIClient

from apps.marketplace.models import Listing, SavedListing
from tests.organizations.helpers import TenantTestCase


class SavedListingTests(TenantTestCase):
    def setUp(self):
        cache.clear()
        self.owner = self.make_user("owner")
        self.org = self.make_org("Nur Markaz", owner=self.owner)
        self.listing = self.make_listing("Ingliz tili")
        self.user = self.make_user("mijoz")
        self.anon = APIClient()
        self.list_url = reverse("saved-list")

    def make_listing(self, title, status="published"):
        return Listing.objects.create(
            organization=self.org, kind="center", title=title, description="Tavsif",
            region="tashkent_city", phone="+998900000000", status=status,
        )

    def url(self, listing=None):
        return reverse("saved-toggle", args=[(listing or self.listing).slug])

    def titles(self):
        r = self.client.get(self.list_url)
        self.assertEqual(r.status_code, 200, r.content)
        return [x["title"] for x in r.json()["results"]]

    def test_login_required(self):
        self.assertEqual(self.anon.put(self.url()).status_code, 403)
        self.assertEqual(self.anon.delete(self.url()).status_code, 403)
        self.assertEqual(self.anon.get(self.url()).status_code, 403)
        self.assertEqual(self.anon.get(self.list_url).status_code, 403)

    def test_save_is_idempotent(self):
        self.login(self.user)

        first = self.client.put(self.url())
        second = self.client.put(self.url())

        self.assertEqual((first.status_code, second.status_code), (201, 200))
        self.assertEqual(first.json(), {"saved": True})
        self.assertEqual(SavedListing.objects.count(), 1)

    def test_status_endpoint(self):
        self.login(self.user)
        self.assertEqual(self.client.get(self.url()).json(), {"saved": False})
        self.client.put(self.url())
        self.assertEqual(self.client.get(self.url()).json(), {"saved": True})

    def test_unsave_is_idempotent(self):
        self.login(self.user)
        self.client.put(self.url())

        first = self.client.delete(self.url())
        second = self.client.delete(self.url())

        self.assertEqual((first.status_code, second.status_code), (204, 204))
        self.assertEqual(SavedListing.objects.count(), 0)

    def test_only_published_listings_can_be_saved(self):
        draft = self.make_listing("Qoralama", status="draft")
        self.login(self.user)
        self.assertEqual(self.client.put(self.url(draft)).status_code, 404)
        self.assertEqual(self.client.put("/api/v1/catalog/listings/yoq-slug/save/").status_code, 404)
        self.assertEqual(SavedListing.objects.count(), 0)

    def test_list_is_newest_first_with_public_fields_only(self):
        second = self.make_listing("Matematika")
        self.login(self.user)
        self.client.put(self.url())
        self.client.put(self.url(second))

        self.assertEqual(self.titles(), ["Matematika", "Ingliz tili"])
        item = self.client.get(self.list_url).json()["results"][0]
        self.assertIn("saved_at", item)
        self.assertIn("rating_count", item)
        for key in ("id", "organization", "created_by", "status"):
            self.assertNotIn(key, item)

    def test_lists_are_private_per_user(self):
        self.login(self.user)
        self.client.put(self.url())
        self.login(self.make_user("boshqa"))
        self.assertEqual(self.titles(), [])

    def test_unpublished_listing_disappears_but_can_be_removed(self):
        self.login(self.user)
        self.client.put(self.url())
        Listing.objects.update(status="draft")

        self.assertEqual(self.titles(), [])
        self.assertEqual(SavedListing.objects.count(), 1)
        self.assertEqual(self.client.delete(self.url()).status_code, 204)
        self.assertEqual(SavedListing.objects.count(), 0)

    def test_inactive_organization_listing_is_hidden(self):
        self.login(self.user)
        self.client.put(self.url())
        self.org.is_active = False
        self.org.save()
        self.assertEqual(self.titles(), [])

    def test_limit_per_user(self):
        other = self.make_listing("Boshqa")
        third = self.make_listing("Uchinchi")
        self.login(self.user)
        with mock.patch("apps.marketplace.saved.MAX_SAVED", 2):
            self.assertEqual(self.client.put(self.url()).status_code, 201)
            self.assertEqual(self.client.put(self.url(other)).status_code, 201)
            blocked = self.client.put(self.url(third))
            again = self.client.put(self.url())  # allaqachon saqlangan: limitga to'sqinlik qilmaydi

        self.assertEqual(blocked.status_code, 400)
        self.assertEqual(again.status_code, 200)
        self.assertEqual(SavedListing.objects.count(), 2)

    def test_limit_does_not_affect_other_users(self):
        self.login(self.user)
        with mock.patch("apps.marketplace.saved.MAX_SAVED", 1):
            self.client.put(self.url())
            self.login(self.make_user("boshqa"))
            self.assertEqual(self.client.put(self.url()).status_code, 201)

    def test_database_allows_one_row_per_user_and_listing(self):
        SavedListing.objects.create(user=self.user, listing=self.listing)
        with self.assertRaises(IntegrityError), transaction.atomic():
            SavedListing.objects.create(user=self.user, listing=self.listing)

    def test_deleting_listing_or_user_removes_saved_rows(self):
        SavedListing.objects.create(user=self.user, listing=self.listing)
        self.listing.delete()
        self.assertEqual(SavedListing.objects.count(), 0)

        other = self.make_listing("Yangi")
        SavedListing.objects.create(user=self.user, listing=other)
        self.user.delete()
        self.assertEqual(SavedListing.objects.count(), 0)


class SavedLimitRaceTests(TransactionTestCase):
    def test_parallel_saves_do_not_exceed_limit(self):
        from apps.marketplace import saved
        from apps.organizations.models import Organization

        user = get_user_model().objects.create_user(username="u", password="Test-parol-12345")
        org = Organization.objects.create(name="O", type=Organization.Type.LEARNING_CENTER)
        listings = [
            Listing.objects.create(
                organization=org, kind="center", title=f"E{i}", description="x",
                region="tashkent_city", phone="+998900000000", status="published",
            )
            for i in range(8)
        ]
        results = []

        def worker(listing):
            try:
                saved.save_listing(user, listing)
                results.append("ok")
            except saved.SavedLimitReached:
                results.append("limit")
            finally:
                connection.close()

        with mock.patch("apps.marketplace.saved.MAX_SAVED", 3):
            threads = [threading.Thread(target=worker, args=(item,)) for item in listings]
            [t.start() for t in threads]
            [t.join() for t in threads]

        self.assertEqual(results.count("ok"), 3, results)
        self.assertEqual(SavedListing.objects.filter(user=user).count(), 3)
