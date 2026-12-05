from django.urls import reverse

from apps.audit.models import AuditLog
from apps.marketplace.models import Listing
from apps.organizations.roles import Role
from tests.organizations.helpers import TenantTestCase


class ListingTests(TenantTestCase):
    def setUp(self):
        self.owner = self.make_user("owner")
        self.org = self.make_org("Markaz", owner=self.owner)
        self.login(self.owner)
        self.url = reverse("listing-list", args=[self.org.pk])

    def payload(self, **extra):
        data = {"kind": "center", "title": "Ingliz tili markazi", "region": "tashkent_city",
                "description": "Yaxshi markaz", "phone": "+998901234567"}
        data.update(extra)
        return data

    def create(self, **extra):
        r = self.client.post(self.url, self.payload(**extra))
        self.assertEqual(r.status_code, 201, r.content)
        return r.json()

    def test_create_is_draft_with_slug_and_audit(self):
        d = self.create()
        self.assertEqual(d["status"], "draft")
        self.assertTrue(d["slug"])
        self.assertTrue(AuditLog.objects.filter(action="listing.created").exists())

    def test_status_and_slug_cannot_be_set_by_client(self):
        d = self.create(status="published", slug="x", published_at="2020-01-01T00:00:00Z")
        self.assertEqual(d["status"], "draft")
        self.assertNotEqual(d["slug"], "x")
        self.assertIsNone(d["published_at"])

    def test_duplicate_titles_get_unique_slugs(self):
        self.assertNotEqual(self.create()["slug"], self.create()["slug"])

    def test_invalid_region_and_price(self):
        self.assertEqual(self.client.post(self.url, self.payload(region="mars")).status_code, 400)
        self.assertEqual(self.client.post(self.url, self.payload(price_from="-1")).status_code, 400)

    def test_publish_requires_fields(self):
        d = self.create(description="", phone="")
        r = self.client.post(reverse("listing-publish", args=[self.org.pk, d["id"]]))
        self.assertEqual(r.status_code, 400)
        self.assertEqual(Listing.objects.get(pk=d["id"]).status, "draft")

    def test_publish_unpublish_archive_flow(self):
        d = self.create()
        args = [self.org.pk, d["id"]]
        r = self.client.post(reverse("listing-publish", args=args))
        self.assertEqual(r.json()["status"], "published")
        self.assertIsNotNone(r.json()["published_at"])
        r = self.client.post(reverse("listing-unpublish", args=args))
        self.assertEqual(r.json()["status"], "draft")
        r = self.client.post(reverse("listing-archive", args=args))
        self.assertEqual(r.json()["status"], "archived")
        self.assertEqual(self.client.post(reverse("listing-publish", args=args)).status_code, 400)
        r = self.client.patch(reverse("listing-detail", args=args), {"title": "Yangi nom"})
        self.assertEqual(r.status_code, 400)

    def test_cannot_blank_required_field_on_published(self):
        d = self.create()
        args = [self.org.pk, d["id"]]
        self.client.post(reverse("listing-publish", args=args))
        r = self.client.patch(reverse("listing-detail", args=args), {"phone": ""})
        self.assertEqual(r.status_code, 400)

    def test_kind_cannot_change(self):
        d = self.create()
        r = self.client.patch(reverse("listing-detail", args=[self.org.pk, d["id"]]), {"kind": "school"})
        self.assertEqual(r.status_code, 400)

    def test_works_without_crm_subscription(self):
        from apps.billing.models import Subscription
        Subscription.objects.filter(organization=self.org).delete()
        self.create()

    def test_roles(self):
        d = self.create()
        teacher = self.make_user("teacher")
        self.join(teacher, self.org, Role.TEACHER)
        admin = self.make_user("adm")
        self.join(admin, self.org, Role.ADMIN)
        self.login(teacher)
        self.assertEqual(self.client.get(self.url).status_code, 200)
        self.assertEqual(self.client.post(self.url, self.payload()).status_code, 403)
        self.assertEqual(
            self.client.post(reverse("listing-publish", args=[self.org.pk, d["id"]])).status_code, 403)
        self.login(admin)
        self.assertEqual(self.client.post(self.url, self.payload()).status_code, 201)

    def test_isolation_between_organizations(self):
        d = self.create()
        other_owner = self.make_user("other")
        other = self.make_org("Boshqa", owner=other_owner)
        self.login(other_owner)
        self.assertEqual(self.client.get(self.url).status_code, 404)  # a'zo emas
        r = self.client.get(reverse("listing-detail", args=[other.pk, d["id"]]))
        self.assertEqual(r.status_code, 404)
        r = self.client.post(reverse("listing-publish", args=[other.pk, d["id"]]))
        self.assertEqual(r.status_code, 404)
        self.assertEqual(self.client.get(reverse("listing-list", args=[other.pk])).json()["count"], 0)

    def test_status_filter_and_anonymous(self):
        a = self.create(title="Birinchi")
        self.create(title="Ikkinchi")
        self.client.post(reverse("listing-publish", args=[self.org.pk, a["id"]]))
        r = self.client.get(self.url, {"status": "published"})
        self.assertEqual(r.json()["count"], 1)
        self.client.force_authenticate(None)
        self.assertIn(self.client.get(self.url).status_code, (401, 403))
