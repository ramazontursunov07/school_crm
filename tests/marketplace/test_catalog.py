from django.core.cache import cache
from django.urls import reverse
from rest_framework.test import APIClient

from apps.marketplace.models import Listing
from tests.organizations.helpers import TenantTestCase


class CatalogTests(TenantTestCase):
    def setUp(self):
        cache.clear()
        self.owner = self.make_user("owner")
        self.org = self.make_org("Nur Markaz", owner=self.owner)
        self.anon = APIClient()
        self.url = reverse("catalog-list")

    def make(self, title, status="published", **extra):
        data = dict(organization=self.org, kind="center", title=title,
                    description="Tavsif", region="tashkent_city", phone="+998900000000",
                    status=status)
        data.update(extra)
        return Listing.objects.create(**data)

    def titles(self, **params):
        r = self.anon.get(self.url, params)
        self.assertEqual(r.status_code, 200, r.content)
        return [x["title"] for x in r.json()["results"]]

    def test_only_published_and_public_without_login(self):
        self.make("Ochiq")
        self.make("Qoralama", status="draft")
        self.make("Arxiv", status="archived")
        self.assertEqual(self.titles(), ["Ochiq"])

    def test_inactive_organization_hidden(self):
        self.make("Ochiq")
        self.org.is_active = False
        self.org.save()
        self.assertEqual(self.titles(), [])

    def test_no_internal_fields(self):
        item = self.make("Ochiq")
        d = self.anon.get(reverse("catalog-detail", args=[item.slug])).json()
        for key in ("id", "organization", "created_by", "status"):
            self.assertNotIn(key, d)
        self.assertEqual(d["organization_name"], "Nur Markaz")

    def test_detail_hides_unpublished(self):
        item = self.make("Qoralama", status="draft")
        self.assertEqual(self.anon.get(reverse("catalog-detail", args=[item.slug])).status_code, 404)

    def test_filters(self):
        self.make("Ingliz tili", region="samarkand", city="Samarqand", price_from=300000)
        self.make("Matematika", kind="course", region="tashkent_city", price_from=500000)
        self.assertEqual(self.titles(region="samarkand"), ["Ingliz tili"])
        self.assertEqual(self.titles(kind="course"), ["Matematika"])
        self.assertEqual(self.titles(q="ingliz"), ["Ingliz tili"])
        self.assertEqual(self.titles(q="nur markaz").__len__(), 2)  # tashkilot nomi bo'yicha
        self.assertEqual(self.titles(city="samarq"), ["Ingliz tili"])
        self.assertEqual(self.titles(price_min="400000"), ["Matematika"])
        self.assertEqual(self.titles(price_max="400000"), ["Ingliz tili"])

    def test_ordering(self):
        self.make("A", price_from=300)
        self.make("B", price_from=100)
        self.assertEqual(self.titles(ordering="price_asc"), ["B", "A"])
        self.assertEqual(self.titles(ordering="price_desc"), ["A", "B"])

    def test_invalid_params_rejected(self):
        for params in ({"kind": "x"}, {"region": "mars"}, {"price_min": "abc"},
                       {"price_max": "-5"}, {"price_min": "NaN"}, {"ordering": "random"}):
            self.assertEqual(self.anon.get(self.url, params).status_code, 400, params)

    def test_search_wildcards_are_literal(self):
        self.make("Oddiy")
        self.assertEqual(self.titles(q="%"), [])
        self.assertEqual(self.titles(q="_"), [])

    def test_stale_credentials_do_not_break_public_list(self):
        self.make("Ochiq")
        r = self.anon.get(self.url, HTTP_AUTHORIZATION="Bearer eskirgan")
        self.assertEqual(r.status_code, 200)

    def test_options(self):
        d = self.anon.get(reverse("catalog-options")).json()
        self.assertEqual(len(d["regions"]), 14)
        self.assertEqual(len(d["kinds"]), 4)

    def test_pagination(self):
        for i in range(25):
            self.make(f"E{i}")
        self.assertEqual(self.anon.get(self.url).json()["count"], 25)
        self.assertEqual(len(self.anon.get(self.url).json()["results"]), 20)

    def test_query_count_is_constant(self):
        for i in range(10):
            self.make(f"E{i}")
        with self.assertNumQueries(2):
            self.anon.get(self.url)
