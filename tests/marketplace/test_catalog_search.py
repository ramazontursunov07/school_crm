"""Katalog qidiruvi tezligi: indekslar mavjudligi va natijalar to'g'riligi."""

from django.core.cache import cache
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient

from apps.marketplace.catalog import public_queryset
from apps.marketplace.models import Listing, Review
from tests.organizations.helpers import TenantTestCase


class CatalogSearchTests(TenantTestCase):
    def setUp(self):
        cache.clear()
        self.owner = self.make_user("owner")
        self.org = self.make_org("Nur Markaz", owner=self.owner)
        self.anon = APIClient()
        self.url = reverse("catalog-list")

    def make(self, title, **extra):
        data = dict(
            organization=self.org, kind="center", title=title, description="Tavsif",
            region="tashkent_city", phone="+998900000000", status="published",
            published_at=timezone.now(),
        )
        data.update(extra)
        return Listing.objects.create(**data)

    def titles(self, **params):
        r = self.anon.get(self.url, params)
        self.assertEqual(r.status_code, 200, r.content)
        return sorted(x["title"] for x in r.json()["results"])

    # --- natijalar to'g'riligi (qidiruv UNION'ga o'tgandan keyin ham) ---

    def test_search_each_field(self):
        self.make("Ingliz tili")
        self.make("Boshqa", description="IELTS tayyorlov")
        self.make("Uchinchi", city="Samarqand")
        self.assertEqual(self.titles(q="ingliz"), ["Ingliz tili"])
        self.assertEqual(self.titles(q="ielts"), ["Boshqa"])
        self.assertEqual(self.titles(q="samarq"), ["Uchinchi"])

    def test_search_by_organization_name(self):
        other = self.make_org("Zukko Akademiya", owner=self.make_user("o2"))
        self.make("A")
        self.make("B", organization=other)
        self.assertEqual(self.titles(q="zukko"), ["B"])

    def test_search_matches_once_when_several_fields_match(self):
        self.make("Nur kurs", description="Nur", city="Nur")  # hamma maydon mos
        r = self.anon.get(self.url, {"q": "nur"}).json()
        self.assertEqual(r["count"], 1)

    def test_search_does_not_leak_unpublished_or_inactive(self):
        self.make("Qoralama kurs", status="draft")
        self.make("Ochiq kurs")
        self.assertEqual(self.titles(q="kurs"), ["Ochiq kurs"])
        self.org.is_active = False
        self.org.save()
        self.assertEqual(self.titles(q="kurs"), [])

    def test_search_wildcards_are_literal(self):
        self.make("100% kafolat")
        self.make("Oddiy")
        self.assertEqual(self.titles(q="%"), ["100% kafolat"])
        self.assertEqual(self.titles(q="_"), [])

    def test_search_combined_with_filters_and_ordering(self):
        self.make("Kurs 1", price_from=100)
        self.make("Kurs 2", price_from=300)
        self.make("Kurs 3", price_from=200, region="samarkand")
        r = self.anon.get(self.url, {"q": "kurs", "region": "tashkent_city", "ordering": "price_desc"})
        self.assertEqual([x["title"] for x in r.json()["results"]], ["Kurs 2", "Kurs 1"])

    # --- reyting (qism-so'rovga o'tgandan keyin ham o'zgarmagan) ---

    def test_rating_values_unchanged(self):
        item = self.make("Reytingli")
        empty = self.make("Reytingsiz")
        for i, (rating, status) in enumerate([(5, "visible"), (4, "visible"), (1, "hidden")]):
            Review.objects.create(
                listing=item, author=self.make_user(f"r{i}"), rating=rating, status=status
            )
        data = {x["title"]: x for x in self.anon.get(self.url).json()["results"]}
        self.assertEqual(data["Reytingli"]["rating_avg"], 4.5)
        self.assertEqual(data["Reytingli"]["rating_count"], 2)
        self.assertIsNone(data["Reytingsiz"]["rating_avg"])
        self.assertEqual(data["Reytingsiz"]["rating_count"], 0)
        self.assertIsNotNone(empty.pk)

    def test_count_query_skips_rating_subqueries(self):
        """Sahifalashdagi `count()` reyting hisoblarini bajarmasligi kerak."""
        self.make("Kurs")
        with CaptureQueriesContext(connection) as ctx:
            self.assertEqual(public_queryset().count(), 1)
        self.assertNotIn("marketplace_review", ctx.captured_queries[0]["sql"])

    def test_query_count_is_constant_with_search(self):
        for i in range(10):
            self.make(f"Kurs {i}")
        with self.assertNumQueries(2):
            self.anon.get(self.url, {"q": "kurs"})

    # --- indekslar ---

    def test_indexes_exist(self):
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT indexname FROM pg_indexes WHERE tablename IN "
                "('marketplace_listing', 'marketplace_promotion')"
            )
            names = {row[0] for row in cursor.fetchall()}
        for name in (
            "listing_title_trgm", "listing_desc_trgm", "listing_city_trgm",
            "listing_pub_newest_idx", "listing_pub_price_asc_idx",
            "listing_pub_price_desc_idx", "promotion_listing_live_idx",
        ):
            self.assertIn(name, names)

    def test_title_search_can_use_trigram_index(self):
        """Seq scan o'chirilganda planner trigram indeksni tanlay olishi kerak
        (ya'ni `icontains` SQL'i indeks ifodasiga mos keladi)."""
        for i in range(50):
            self.make(f"Kurs {i}")
        with connection.cursor() as cursor:
            cursor.execute("ANALYZE marketplace_listing")
            cursor.execute("SET LOCAL enable_seqscan = off")
            qs = Listing.objects.filter(title__icontains="kurs").values("pk")
            sql, params = qs.query.sql_with_params()
            cursor.execute("EXPLAIN " + sql, params)
            plan = "\n".join(row[0] for row in cursor.fetchall())
        self.assertIn("listing_title_trgm", plan)
