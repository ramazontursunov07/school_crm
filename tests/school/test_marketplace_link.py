import threading
from datetime import date

from django.db import connection
from django.test import TransactionTestCase

from apps.audit.models import AuditLog
from apps.marketplace.models import Application, Listing
from apps.organizations.models import Membership, Organization
from apps.organizations.roles import Role
from apps.school import marketplace_link, services
from apps.school.models import Admission
from tests.school.test_admissions import BIRTH, Helpers


class LinkHelpers(Helpers):
    def setUp(self):
        super().setUp()
        self.listing = Listing.objects.create(
            organization=self.org, kind="school", title="Nur maktab", description="x",
            region="tashkent_city", phone="+998900000000", status="published")
        self.applicant = self.make_user("ariza")
        self.app = self.application()

    def application(self, name="Sardor Aka", phone="+998 95 000 11 22", message="Narx qancha?", **extra):
        return Application.objects.create(
            listing=self.listing, organization=self.org, applicant=extra.pop("applicant", self.applicant),
            name=name, phone=phone, message=message, **extra)

    def convert(self, app=None, expect=201, **extra):
        data = {"year": self.y["id"], "level": self.lvl["id"], "first_name": "Vali", "last_name": "Karimov",
                "birth_date": BIRTH, **extra}
        r = self.client.post(self.url("school-application-to-admission", (app or self.app).pk), data)
        self.assertEqual(r.status_code, expect, r.content)
        return r.json()


class ConversionTests(LinkHelpers):
    def test_creates_admission_once_from_application(self):
        d = self.convert()
        self.assertEqual((d["source"], d["application"], d["status"]), ("marketplace", self.app.pk, "new"))
        self.assertEqual((d["guardian_name"], d["guardian_phone"], d["note"]),
                         ("Sardor Aka", "+998950001122", "Narx qancha?"))
        self.app.refresh_from_db()
        self.assertEqual(self.app.status, "contacted")
        again = self.convert(expect=200)
        self.assertEqual(again["id"], d["id"])
        self.assertEqual(Admission.objects.count(), 1)
        self.admission("Boshqa")  # oddiy ariza
        def g(**p):
            d = self.client.get(self.url("school-admission-list"), p).json()
            return len(d["results"] if isinstance(d, dict) else d)
        self.assertEqual((g(), g(source="marketplace")), (2, 1))
        self.assertTrue(AuditLog.objects.filter(action="school.admission_created").exists())

    def test_guardian_overrides_and_validation(self):
        d = self.convert(guardian_name="Aka Sardorov", guardian_relation="father")
        self.assertEqual((d["guardian_name"], d["guardian_relation"]), ("Aka Sardorov", "father"))
        app2 = self.application(phone="+998 95 000 33 44", applicant=self.make_user("ariza2"))
        url = self.url("school-application-to-admission", app2.pk)
        full = {"year": self.y["id"], "level": self.lvl["id"], "first_name": "A", "last_name": "B", "birth_date": BIRTH}
        for missing in ("year", "level", "first_name", "last_name", "birth_date"):
            body = {k: v for k, v in full.items() if k != missing}
            self.assertEqual(self.client.post(url, body).status_code, 400, missing)
        for bad in ({"birth_date": "2999-01-01"}, {"year": 999999}, {"level": 999999}, {"guardian_relation": "x"}):
            self.assertEqual(self.client.post(url, {**full, **bad}).status_code, 400, bad)
        app2.refresh_from_db()
        self.assertEqual((app2.status, Admission.objects.count()), ("new", 1))  # xato bo'lsa ariza o'zgarmaydi

    def test_closed_applications_cannot_be_converted(self):
        withdrawn = self.application(phone="+998950000001", applicant=self.make_user("a1"), status="withdrawn")
        rejected = self.application(phone="+998950000002", applicant=self.make_user("a2"), status="rejected")
        for app in (withdrawn, rejected):
            r = self.client.post(self.url("school-application-to-admission", app.pk), {
                "year": self.y["id"], "level": self.lvl["id"], "first_name": "A", "last_name": "B", "birth_date": BIRTH})
            self.assertEqual((r.status_code, self.error_code(r)), (409, "application_closed"))
        self.assertEqual(Admission.objects.count(), 0)

    def test_accepted_application_can_still_be_converted(self):
        accepted = self.application(phone="+998950000003", applicant=self.make_user("a3"), status="accepted")
        self.convert(accepted)
        accepted.refresh_from_db()
        self.assertEqual(accepted.status, "accepted")

    def test_duplicate_child_conflicts_and_keeps_application(self):
        self.admission(guardian_phone="+998950001122")  # xuddi shu bola/telefon uchun ochiq ariza bor
        r = self.client.post(self.url("school-application-to-admission", self.app.pk), {
            "year": self.y["id"], "level": self.lvl["id"], "first_name": "Vali", "last_name": "K", "birth_date": BIRTH})
        self.assertEqual((r.status_code, self.error_code(r)), (409, "duplicate_admission"))
        self.app.refresh_from_db()
        self.assertEqual(self.app.status, "new")

    def test_isolation_and_roles(self):
        other_owner = self.make_user("o2")
        other = self.make_school("Boshqa", other_owner)
        self.login(other_owner)
        r = self.client.post(self.url("school-application-to-admission", self.app.pk, org=other), {})
        self.assertEqual(r.status_code, 404)
        self.login(self.owner)
        self.as_role("acc", Role.ACCOUNTANT)
        self.assertEqual(self.client.post(self.url("school-application-to-admission", self.app.pk), {}).status_code, 403)
        self.as_role("tch", Role.TEACHER)
        self.assertEqual(self.client.post(self.url("school-application-to-admission", self.app.pk), {}).status_code, 403)
        self.as_role("adm", Role.ADMIN)
        self.convert()

    def test_learning_center_cannot_use_school_endpoint(self):
        center_owner = self.make_user("c1")
        center = self.make_org("Markaz", owner=center_owner)
        self.login(center_owner)
        r = self.client.post(self.url("school-application-to-admission", self.app.pk, org=center), {})
        self.assertIn(r.status_code, (403, 404))


class StatusSyncTests(LinkHelpers):
    def test_enrolling_marks_application_accepted(self):
        adm = self.convert()
        k = self.klass(self.y, self.lvl, "A")
        self.set_status(adm, "accepted")
        r = self.client.post(self.url("school-admission-enroll", adm["id"]), {"school_class": k["id"]})
        self.assertEqual(r.status_code, 200, r.content)
        self.app.refresh_from_db()
        self.assertEqual(self.app.status, "accepted")

    def test_rejecting_marks_application_rejected(self):
        adm = self.convert()
        self.set_status(adm, "rejected", note="Joy yo'q")
        self.app.refresh_from_db()
        self.assertEqual(self.app.status, "rejected")

    def test_applicant_withdrawal_does_not_break_admission(self):
        adm = self.convert()
        Application.objects.filter(pk=self.app.pk).update(status="withdrawn")
        k = self.klass(self.y, self.lvl, "A")
        self.set_status(adm, "accepted")
        r = self.client.post(self.url("school-admission-enroll", adm["id"]), {"school_class": k["id"]})
        self.assertEqual(r.status_code, 200, r.content)
        self.app.refresh_from_db()
        self.assertEqual(self.app.status, "withdrawn")  # foydalanuvchi qaytarib olgan: o'zgarmaydi

    def test_regular_admission_has_no_application_and_is_unaffected(self):
        adm = self.admission()
        self.assertIsNone(adm["application"])
        self.set_status(adm, "rejected", note="Sabab")
        self.app.refresh_from_db()
        self.assertEqual(self.app.status, "new")


class LinkConcurrencyTests(TransactionTestCase):
    def test_parallel_conversion_creates_one_admission(self):
        from django.contrib.auth import get_user_model

        user = get_user_model().objects.create_user("u", password="x")
        org = Organization.objects.create(name="O", type=Organization.Type.PRIVATE_SCHOOL)
        Membership.objects.create(user=user, organization=org, role=Role.OWNER)
        year = services.create_year(organization=org, user=user, data={
            "name": "Y", "start_date": date(2026, 9, 1), "end_date": date(2027, 5, 31)})
        level = services.create_level(organization=org, user=user, data={"name": "5", "ordinal": 5})
        listing = Listing.objects.create(organization=org, kind="school", title="M", description="x",
                                         region="tashkent_city", phone="+998900000000", status="published")
        app = Application.objects.create(listing=listing, organization=org, name="Ota", phone="+998950001122")
        results = []

        def worker():
            try:
                marketplace_link.admission_from_application(
                    application=app, user=user,
                    data={"year": year, "level": level, "first_name": "V", "last_name": "K",
                          "birth_date": date(2018, 1, 1)})
                results.append("ok")
            except Exception as e:  # noqa: BLE001
                results.append(type(e).__name__)
            finally:
                connection.close()

        threads = [threading.Thread(target=worker) for _ in range(5)]
        [t.start() for t in threads]
        [t.join() for t in threads]
        self.assertEqual(results.count("ok"), 5, results)  # takroriy so'rovlar mavjudini qaytaradi, xato emas
        self.assertEqual(Admission.objects.filter(application=app).count(), 1)
