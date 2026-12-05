from unittest import mock

from django.core.cache import cache
from django.db import IntegrityError, transaction
from django.urls import reverse
from rest_framework.test import APIClient

from apps.audit.models import AuditLog
from apps.marketplace.applications import ApplicationCreateThrottle
from apps.marketplace.models import Application, Listing
from apps.organizations.roles import Role
from tests.organizations.helpers import TenantTestCase


class ApplicationBase(TenantTestCase):
    def setUp(self):
        cache.clear()
        self.owner = self.make_user("owner")
        self.org = self.make_org("Nur Markaz", owner=self.owner)
        self.listing = self.make_listing("Ingliz tili")
        self.user = self.make_user("mijoz")
        self.anon = APIClient()

    def make_listing(self, title, status="published", org=None):
        return Listing.objects.create(
            organization=org or self.org, kind="center", title=title, description="Tavsif",
            region="tashkent_city", phone="+998900000000", status=status,
        )

    def create_url(self, listing=None):
        return reverse("application-create", args=[(listing or self.listing).slug])

    def apply(self, listing=None, **extra):
        data = {"name": "Aziz", "phone": "+998 90 123-45-67", "message": "Narxi qancha?"}
        data.update(extra)
        return self.client.post(self.create_url(listing), data)

    def org_url(self, name, *args, org=None):
        return reverse(name, args=[(org or self.org).pk, *args])

    def member(self, username, role):
        user = self.make_user(username)
        self.join(user, self.org, role)
        return user


class ApplyTests(ApplicationBase):
    def test_login_required(self):
        response = self.anon.post(self.create_url(), {"name": "A", "phone": "+998901234567"})
        self.assertEqual(response.status_code, 403)

    def test_apply_creates_new_application(self):
        self.login(self.user)

        response = self.apply()

        self.assertEqual(response.status_code, 201, response.content)
        data = response.json()
        self.assertEqual(data["status"], "new")
        self.assertEqual(data["phone"], "+998901234567")  # bo'sh joy va chiziqchalar olib tashlanadi
        self.assertEqual(data["listing_slug"], self.listing.slug)
        self.assertEqual(data["organization_name"], "Nur Markaz")
        app = Application.objects.get()
        self.assertEqual((app.applicant, app.organization, app.listing), (self.user, self.org, self.listing))

    def test_only_published_listing_accepts_applications(self):
        draft = self.make_listing("Qoralama", status="draft")
        self.login(self.user)
        self.assertEqual(self.apply(draft).status_code, 404)
        self.assertEqual(Application.objects.count(), 0)

    def test_invalid_input_rejected(self):
        self.login(self.user)
        for bad in (
            {"name": ""}, {"name": "A"}, {"phone": "abc"}, {"phone": "123"},
            {"phone": "+" + "9" * 20}, {"message": "x" * 1001},
        ):
            self.assertEqual(self.apply(**bad).status_code, 400, bad)
        self.assertEqual(Application.objects.count(), 0)

    def test_message_is_optional(self):
        self.login(self.user)
        response = self.client.post(self.create_url(), {"name": "Aziz", "phone": "+998901234567"})
        self.assertEqual(response.status_code, 201)

    def test_duplicate_active_application_gets_clear_message(self):
        self.login(self.user)
        self.apply()

        response = self.apply()

        self.assertEqual(response.status_code, 409)
        self.assertEqual(self.error_code(response), "application_exists")
        self.assertIn("allaqachon ariza yuborgansiz", response.json()["error"]["message"])
        self.assertEqual(Application.objects.count(), 1)

    def test_can_apply_again_after_final_or_withdrawn(self):
        self.login(self.user)
        for status in ("rejected", "accepted", "withdrawn"):
            self.apply()
            Application.objects.update(status=status)
        self.assertEqual(self.apply().status_code, 201)
        self.assertEqual(Application.objects.count(), 4)

    def test_own_organization_cannot_apply(self):
        self.login(self.owner)
        response = self.apply()
        self.assertEqual(response.status_code, 403)
        self.assertEqual(self.error_code(response), "own_listing")

    def test_database_allows_one_active_application_per_user_and_listing(self):
        kwargs = dict(listing=self.listing, organization=self.org, applicant=self.user,
                      name="A", phone="+998901234567")
        Application.objects.create(**kwargs)
        with self.assertRaises(IntegrityError), transaction.atomic():
            Application.objects.create(**kwargs)
        Application.objects.update(status="rejected")
        Application.objects.create(**kwargs)  # yakunlangandan keyin mumkin

    def test_creation_is_audited_to_the_listing_organization(self):
        self.login(self.user)
        self.apply()
        log = AuditLog.objects.get(action="application.created")
        self.assertEqual((log.organization, log.actor), (self.org, self.user))

    def test_creation_is_throttled_per_user(self):
        self.login(self.user)
        with mock.patch.object(
            ApplicationCreateThrottle, "THROTTLE_RATES", {"application_create": "2/hour"}
        ):
            codes = [self.apply().status_code for _ in range(3)]
        self.assertEqual(codes, [201, 409, 429])


class MyApplicationsTests(ApplicationBase):
    def test_list_shows_only_my_applications(self):
        self.login(self.user)
        self.apply()
        self.login(self.make_user("boshqa"))
        self.apply()
        self.login(self.user)

        response = self.client.get(reverse("application-mine"))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()["results"]), 1)
        self.assertEqual(self.anon.get(reverse("application-mine")).status_code, 403)

    def test_status_filter(self):
        self.login(self.user)
        self.apply()
        url = reverse("application-mine")
        self.assertEqual(len(self.client.get(url, {"status": "new"}).json()["results"]), 1)
        self.assertEqual(len(self.client.get(url, {"status": "rejected"}).json()["results"]), 0)
        self.assertEqual(self.client.get(url, {"status": "xato"}).status_code, 400)

    def test_withdraw(self):
        self.login(self.user)
        app_id = self.apply().json()["id"]
        url = reverse("application-withdraw", args=[app_id])

        first = self.client.post(url)
        second = self.client.post(url)

        self.assertEqual(first.json()["status"], "withdrawn")
        self.assertEqual(second.status_code, 200)  # takroriy so'rov zararsiz
        self.assertEqual(AuditLog.objects.filter(action="application.withdrawn").count(), 1)

    def test_cannot_withdraw_after_decision(self):
        self.login(self.user)
        app_id = self.apply().json()["id"]
        Application.objects.update(status="accepted")

        response = self.client.post(reverse("application-withdraw", args=[app_id]))

        self.assertEqual(response.status_code, 409)
        self.assertEqual(self.error_code(response), "invalid_transition")
        self.assertEqual(Application.objects.get().status, "accepted")

    def test_cannot_withdraw_someone_elses_application(self):
        self.login(self.user)
        app_id = self.apply().json()["id"]
        self.login(self.make_user("boshqa"))
        response = self.client.post(reverse("application-withdraw", args=[app_id]))
        self.assertEqual(response.status_code, 404)
        self.assertEqual(Application.objects.get().status, "new")


class OrganizationSideTests(ApplicationBase):
    def setUp(self):
        super().setUp()
        self.login(self.user)
        self.app_id = self.apply().json()["id"]

    def set_status(self, user, status, app_id=None):
        self.login(user)
        return self.client.post(
            self.org_url("application-status", app_id or self.app_id), {"status": status}
        )

    def test_owner_sees_application_with_contact_details(self):
        self.login(self.owner)

        listing = self.client.get(self.org_url("application-list"))
        detail = self.client.get(self.org_url("application-detail", self.app_id))

        self.assertEqual(listing.status_code, 200)
        self.assertEqual(listing.json()["results"][0]["name"], "Aziz")
        self.assertEqual(detail.json()["phone"], "+998901234567")
        self.assertEqual(detail.json()["listing_title"], "Ingliz tili")
        self.assertNotIn("applicant", detail.json())

    def test_roles(self):
        director = self.member("direktor", Role.DIRECTOR)
        admin = self.member("admin", Role.ADMIN)
        accountant = self.member("hisobchi", Role.ACCOUNTANT)
        teacher = self.member("ustoz", Role.TEACHER)
        view = self.org_url("application-list")
        results = {}
        for user in (director, admin, accountant, teacher):
            self.login(user)
            results[user.username] = self.client.get(view).status_code
        self.assertEqual(results, {"direktor": 200, "admin": 200, "hisobchi": 403, "ustoz": 403})
        self.assertEqual(self.set_status(admin, "contacted").status_code, 200)
        self.assertEqual(self.set_status(accountant, "accepted").status_code, 403)
        self.assertEqual(self.set_status(teacher, "accepted").status_code, 403)

    def test_other_organization_cannot_see_or_change(self):
        other_owner = self.make_user("boshqa-egasi")
        other_org = self.make_org("Boshqa", owner=other_owner)
        self.login(other_owner)

        self.assertEqual(
            self.client.get(self.org_url("application-list", org=other_org)).json()["results"], []
        )
        self.assertEqual(
            self.client.get(self.org_url("application-detail", self.app_id, org=other_org)).status_code, 404
        )
        response = self.client.post(
            self.org_url("application-status", self.app_id, org=other_org), {"status": "accepted"}
        )
        self.assertEqual(response.status_code, 404)
        # Boshqa tashkilot a'zosi bu tashkilot manzilini ham ko'ra olmaydi (a'zo emas).
        self.assertEqual(self.client.get(self.org_url("application-list")).status_code, 404)
        self.assertEqual(Application.objects.get().status, "new")

    def test_status_flow_and_audit(self):
        self.assertEqual(self.set_status(self.owner, "contacted").json()["status"], "contacted")
        done = self.set_status(self.owner, "accepted")

        self.assertEqual(done.json()["status"], "accepted")
        self.assertIsNotNone(done.json()["handled_at"])
        app = Application.objects.get()
        self.assertEqual(app.handled_by, self.owner)
        log = AuditLog.objects.filter(action="application.status_changed").order_by("id").last()
        self.assertEqual(log.metadata, {"from": "contacted", "to": "accepted"})

    def test_final_status_is_locked(self):
        self.set_status(self.owner, "rejected")

        response = self.set_status(self.owner, "accepted")

        self.assertEqual(response.status_code, 409)
        self.assertEqual(self.error_code(response), "invalid_transition")
        self.assertEqual(Application.objects.get().status, "rejected")

    def test_cannot_move_back_to_contacted(self):
        self.set_status(self.owner, "contacted")
        self.assertEqual(self.set_status(self.owner, "contacted").status_code, 200)  # takror zararsiz
        Application.objects.update(status="accepted")
        self.assertEqual(self.set_status(self.owner, "contacted").status_code, 409)

    def test_withdrawn_cannot_be_reopened(self):
        self.login(self.user)
        self.client.post(reverse("application-withdraw", args=[self.app_id]))
        self.assertEqual(self.set_status(self.owner, "accepted").status_code, 409)

    def test_operator_cannot_set_arbitrary_status(self):
        for bad in ("new", "withdrawn", "xato", ""):
            self.assertEqual(self.set_status(self.owner, bad).status_code, 400, bad)
        self.assertEqual(Application.objects.get().status, "new")

    def test_filters(self):
        other_listing = self.make_listing("Matematika")
        self.login(self.make_user("ikkinchi"))
        self.apply(other_listing)
        self.set_status(self.owner, "rejected")
        self.login(self.owner)
        url = self.org_url("application-list")

        def count(**params):
            r = self.client.get(url, params)
            self.assertEqual(r.status_code, 200, r.content)
            return len(r.json()["results"])

        self.assertEqual(count(), 2)
        self.assertEqual(count(status="rejected"), 1)
        self.assertEqual(count(listing=other_listing.pk), 1)
        self.assertEqual(self.client.get(url, {"status": "xato"}).status_code, 400)
        self.assertEqual(self.client.get(url, {"listing": "abc"}).status_code, 400)

    def test_works_when_organization_has_no_subscription(self):
        # Arizalar CRM obunasiga bog'liq emas.
        self.login(self.owner)
        self.assertEqual(self.client.get(self.org_url("application-list")).status_code, 200)
