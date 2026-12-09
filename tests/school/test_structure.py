import threading
from datetime import date

from django.contrib.auth import get_user_model
from django.db import connection
from django.test import TransactionTestCase
from django.urls import reverse

from apps.audit.models import AuditLog
from apps.organizations.models import Branch, Organization
from apps.organizations.roles import Role
from apps.school import services
from apps.school.models import AcademicYear
from tests.organizations.helpers import TenantTestCase


class SchoolBase(TenantTestCase):
    def setUp(self):
        self.owner = self.make_user("owner")
        self.org = self.make_org("Nur Maktab", owner=self.owner)
        Organization.objects.filter(pk=self.org.pk).update(type=Organization.Type.PRIVATE_SCHOOL)
        self.org.refresh_from_db()
        self.branch = Branch.objects.filter(organization=self.org).first()
        self.login(self.owner)

    def url(self, name, *args, org=None):
        return reverse(name, args=[(org or self.org).pk, *args])

    def year(self, name="2026-2027", start="2026-09-01", end="2027-05-31", **extra):
        r = self.client.post(self.url("school-year-list"), {"name": name, "starts_on": start, "ends_on": end, **extra})
        self.assertEqual(r.status_code, 201, r.content)
        return r.json()

    def term(self, year_id, number=1, start="2026-09-01", end="2026-10-31"):
        return self.client.post(
            self.url("school-term-list", year_id),
            {"number": number, "name": f"{number}-chorak", "starts_on": start, "ends_on": end},
        )

    def klass(self, year_id, grade=5, section="A", **extra):
        return self.client.post(
            self.url("school-class-list"),
            {"academic_year": year_id, "grade": grade, "section": section, **extra},
        )


class AccessTests(SchoolBase):
    def test_learning_center_is_rejected(self):
        Organization.objects.filter(pk=self.org.pk).update(type=Organization.Type.LEARNING_CENTER)
        r = self.client.get(self.url("school-year-list"))
        self.assertEqual(r.status_code, 403)
        self.assertEqual(self.error_code(r), "not_private_school")

    def test_roles(self):
        self.year()
        cases = ((Role.DIRECTOR, True), (Role.ADMIN, True), (Role.ACCOUNTANT, False), (Role.TEACHER, False))
        for index, (role, can_write) in enumerate(cases):
            user = self.make_user(role.value)
            self.join(user, self.org, role)
            self.login(user)
            self.assertEqual(self.client.get(self.url("school-year-list")).status_code, 200, role)
            start = 2030 + index * 2  # yillar kesishmasin
            r = self.client.post(self.url("school-year-list"), {"name": f"Y-{role.value}", "starts_on": f"{start}-09-01", "ends_on": f"{start + 1}-05-31"})
            self.assertEqual(r.status_code, 201 if can_write else 403, (role, r.content))

    def test_other_organization_is_hidden(self):
        outsider = self.make_user("outsider")
        other = self.make_org("Boshqa maktab", owner=outsider)
        Organization.objects.filter(pk=other.pk).update(type=Organization.Type.PRIVATE_SCHOOL)
        self.login(outsider)
        self.assertEqual(self.client.get(self.url("school-year-list")).status_code, 404)

    def test_expired_subscription_blocks_writes_only(self):
        from datetime import timedelta
        from django.utils import timezone
        from apps.billing.models import Subscription

        now = timezone.now()
        Subscription.objects.filter(organization=self.org).update(
            trial_started_at=now - timedelta(days=30), trial_ends_at=now - timedelta(days=1))
        self.assertEqual(self.client.get(self.url("school-year-list")).status_code, 200)
        r = self.client.post(self.url("school-year-list"), {"name": "X", "starts_on": "2026-09-01", "ends_on": "2027-05-31"})
        self.assertEqual(r.status_code, 403)
        self.assertEqual(self.error_code(r), "subscription_inactive")


class YearTests(SchoolBase):
    def test_first_year_becomes_current_and_is_audited(self):
        d = self.year()
        self.assertTrue(d["is_current"])
        self.assertFalse(self.year("2027-2028", "2027-09-01", "2028-05-31")["is_current"])
        self.assertTrue(AuditLog.objects.filter(action="school.year_created").exists())

    def test_validation(self):
        bad = [
            {"name": "A", "starts_on": "2026-09-01", "ends_on": "2027-05-31"},  # nom qisqa
            {"name": "2026-2027", "starts_on": "2026-09-01", "ends_on": "2026-09-01"},
            {"name": "2026-2027", "starts_on": "2026-09-01", "ends_on": "2026-09-10"},  # juda qisqa
            {"name": "2026-2027", "starts_on": "2026-09-01", "ends_on": "2029-09-01"},  # juda uzun
            {"name": "2026-2027", "starts_on": "2027-09-01", "ends_on": "2026-09-01"},
        ]
        for data in bad:
            self.assertEqual(self.client.post(self.url("school-year-list"), data).status_code, 400, data)

    def test_name_unique_case_insensitive_and_overlap(self):
        self.year("Yil-1")
        r = self.client.post(self.url("school-year-list"), {"name": "YIL-1", "starts_on": "2030-09-01", "ends_on": "2031-05-31"})
        self.assertEqual((r.status_code, self.error_code(r)), (409, "year_exists"))
        r = self.client.post(self.url("school-year-list"), {"name": "Yil-2", "starts_on": "2027-05-01", "ends_on": "2028-05-31"})
        self.assertEqual((r.status_code, self.error_code(r)), (409, "year_overlap"))
        # chegarada tegib turish kesishish emas (oldingi yil tugagan kun = keyingisi boshlangan kun)
        r = self.client.post(self.url("school-year-list"), {"name": "Yil-3", "starts_on": "2027-05-31", "ends_on": "2028-05-31"})
        self.assertEqual(r.status_code, 201, r.content)

    def test_same_name_in_other_organization_is_fine(self):
        self.year()
        other_owner = self.make_user("o2")
        other = self.make_org("Boshqa", owner=other_owner)
        Organization.objects.filter(pk=other.pk).update(type=Organization.Type.PRIVATE_SCHOOL)
        self.login(other_owner)
        r = self.client.post(self.url("school-year-list", org=other), {"name": "2026-2027", "starts_on": "2026-09-01", "ends_on": "2027-05-31"})
        self.assertEqual(r.status_code, 201, r.content)

    def test_make_current_switches_exactly_one(self):
        a = self.year()
        b = self.year("2027-2028", "2027-09-01", "2028-05-31")
        r = self.client.post(self.url("school-year-current", b["id"]))
        self.assertEqual(r.status_code, 200)
        self.assertEqual(list(AcademicYear.objects.filter(is_current=True).values_list("pk", flat=True)), [b["id"]])
        self.assertEqual(self.client.post(self.url("school-year-current", b["id"])).status_code, 200)  # takror zararsiz
        self.assertEqual(AcademicYear.objects.filter(is_current=True).count(), 1)
        self.assertEqual(self.client.post(self.url("school-year-current", 9999)).status_code, 404)
        self.assertNotEqual(a["id"], b["id"])

    def test_is_current_cannot_be_set_directly(self):
        a = self.year()
        b = self.year("2027-2028", "2027-09-01", "2028-05-31")
        self.client.patch(self.url("school-year-detail", b["id"]), {"is_current": True})
        self.assertFalse(AcademicYear.objects.get(pk=b["id"]).is_current)
        self.assertTrue(AcademicYear.objects.get(pk=a["id"]).is_current)

    def test_update_dates_keeps_terms_inside(self):
        y = self.year()
        self.assertEqual(self.term(y["id"]).status_code, 201)
        r = self.client.patch(self.url("school-year-detail", y["id"]), {"starts_on": "2026-10-15"})
        self.assertEqual((r.status_code, self.error_code(r)), (409, "terms_outside_year"))
        self.assertEqual(self.client.patch(self.url("school-year-detail", y["id"]), {"ends_on": "2027-06-15"}).status_code, 200)

    def test_update_cannot_overlap_other_year(self):
        a = self.year()
        b = self.year("2027-2028", "2027-09-01", "2028-05-31")
        r = self.client.patch(self.url("school-year-detail", b["id"]), {"starts_on": "2027-05-15"})
        self.assertEqual((r.status_code, self.error_code(r)), (409, "year_overlap"))
        self.assertNotEqual(a["id"], b["id"])

    def test_years_are_not_deletable(self):
        y = self.year()
        self.assertEqual(self.client.delete(self.url("school-year-detail", y["id"])).status_code, 405)


class TermTests(SchoolBase):
    def test_create_list_and_update(self):
        y = self.year()
        self.assertEqual(self.term(y["id"], 1, "2026-09-01", "2026-10-31").status_code, 201)
        self.assertEqual(self.term(y["id"], 2, "2026-11-10", "2026-12-28").status_code, 201)
        data = self.client.get(self.url("school-term-list", y["id"])).json()
        self.assertEqual([t["number"] for t in data], [1, 2])
        detail = self.client.get(self.url("school-year-detail", y["id"])).json()
        self.assertEqual(len(detail["terms"]), 2)
        t1 = data[0]["id"]
        r = self.client.patch(self.url("school-term-detail", t1), {"name": "Birinchi chorak", "ends_on": "2026-11-01"})
        self.assertEqual(r.status_code, 200, r.content)
        self.assertTrue(AuditLog.objects.filter(action="school.term_updated").exists())

    def test_rules(self):
        y = self.year()
        self.term(y["id"], 1, "2026-09-01", "2026-10-31")
        r = self.term(y["id"], 1, "2026-11-10", "2026-12-28")  # raqam band
        self.assertEqual((r.status_code, self.error_code(r)), (409, "term_exists"))
        r = self.term(y["id"], 2, "2026-10-20", "2026-12-28")  # kesishadi
        self.assertEqual((r.status_code, self.error_code(r)), (409, "term_overlap"))
        r = self.term(y["id"], 2, "2026-11-05", "2026-11-01")  # tugash < boshlanish
        self.assertEqual(r.status_code, 400)
        r = self.term(y["id"], 2, "2026-08-01", "2026-12-28")  # yildan tashqarida
        self.assertEqual(r.status_code, 400)
        r = self.term(y["id"], 7, "2026-11-10", "2026-12-28")  # raqam 1..6
        self.assertEqual(r.status_code, 400)

    def test_number_follows_chronology(self):
        y = self.year()
        self.term(y["id"], 2, "2026-11-10", "2026-12-28")
        r = self.term(y["id"], 1, "2026-12-01", "2027-01-20")  # 1-chorak 2-chorakdan keyin bo'lib qoldi
        self.assertEqual((r.status_code, self.error_code(r)), (409, "term_overlap"))

    def test_number_cannot_change_and_other_org_hidden(self):
        y = self.year()
        t = self.term(y["id"]).json()
        self.assertEqual(self.client.patch(self.url("school-term-detail", t["id"]), {"number": 2}).status_code, 400)
        outsider = self.make_user("outsider")
        other = self.make_org("Boshqa", owner=outsider)
        Organization.objects.filter(pk=other.pk).update(type=Organization.Type.PRIVATE_SCHOOL)
        self.login(outsider)
        self.assertEqual(self.client.get(self.url("school-term-detail", t["id"], org=other)).status_code, 404)
        self.assertEqual(self.client.get(self.url("school-term-list", y["id"], org=other)).status_code, 404)


class ClassTests(SchoolBase):
    def test_create_title_and_filters(self):
        y = self.year()
        r = self.klass(y["id"], 5, "A")
        self.assertEqual(r.status_code, 201, r.content)
        self.assertEqual(r.json()["title"], "5-A")
        self.assertEqual(self.klass(y["id"], 0, "B").json()["title"], "Tayyorlov-B")
        self.klass(y["id"], 6, "A")
        url = self.url("school-class-list")
        self.assertEqual(self.client.get(url).json()["count"], 3)  # standart: joriy yil
        self.assertEqual(self.client.get(url, {"grade": 5}).json()["count"], 1)
        self.assertEqual(AuditLog.objects.filter(action="school.class_created").count(), 3)

    def test_default_list_is_current_year_only(self):
        a = self.year()
        b = self.year("2027-2028", "2027-09-01", "2028-05-31")
        self.klass(a["id"], 5, "A")
        self.klass(b["id"], 5, "A")  # boshqa yilda bir xil sinf — mumkin
        url = self.url("school-class-list")
        self.assertEqual(self.client.get(url).json()["count"], 1)
        self.assertEqual(self.client.get(url, {"year": b["id"]}).json()["count"], 1)
        self.assertEqual(self.client.get(url, {"year": "all"}).json()["count"], 2)

    def test_validation_and_uniqueness(self):
        y = self.year()
        self.assertEqual(self.klass(y["id"], 13, "A").status_code, 400)
        self.assertEqual(self.klass(y["id"], 5, " ").status_code, 400)
        self.assertEqual(self.klass(y["id"], 5, "A", capacity=0).status_code, 400)
        self.assertEqual(self.klass(y["id"], 5, "A", capacity=101).status_code, 400)
        self.assertEqual(self.klass(y["id"], 5, "A").status_code, 201)
        r = self.klass(y["id"], 5, "a")
        self.assertEqual((r.status_code, self.error_code(r)), (409, "class_exists"))

    def test_references_must_belong_to_organization(self):
        y = self.year()
        outsider = self.make_user("outsider")
        other = self.make_org("Boshqa", owner=outsider)
        Organization.objects.filter(pk=other.pk).update(type=Organization.Type.PRIVATE_SCHOOL)
        foreign_year = AcademicYear.objects.create(organization=other, name="X", starts_on=date(2026, 9, 1), ends_on=date(2027, 5, 31))
        foreign_branch = Branch.objects.filter(organization=other).first()
        self.assertEqual(self.klass(foreign_year.pk, 5, "A").status_code, 400)
        self.assertEqual(self.klass(y["id"], 5, "A", branch=foreign_branch.pk).status_code, 400)
        self.assertEqual(self.klass(y["id"], 5, "A", homeroom_teacher=outsider.pk).status_code, 400)
        self.assertEqual(self.klass(y["id"], 5, "A", branch=self.branch.pk, homeroom_teacher=self.owner.pk).status_code, 201)

    def test_homeroom_teacher_leads_one_class_per_year(self):
        y = self.year()
        teacher = self.make_user("ustoz")
        self.join(teacher, self.org, Role.TEACHER)
        a = self.klass(y["id"], 5, "A", homeroom_teacher=teacher.pk)
        self.assertEqual(a.status_code, 201, a.content)
        r = self.klass(y["id"], 5, "B", homeroom_teacher=teacher.pk)
        self.assertEqual((r.status_code, self.error_code(r)), (409, "homeroom_busy"))
        # faolsizlantirilgach, sinf rahbarligi bo'shaydi
        self.client.patch(self.url("school-class-detail", a.json()["id"]), {"is_active": False})
        self.assertEqual(self.klass(y["id"], 5, "B", homeroom_teacher=teacher.pk).status_code, 201)

    def test_update_and_year_cannot_change(self):
        a = self.year()
        b = self.year("2027-2028", "2027-09-01", "2028-05-31")
        c = self.klass(a["id"], 5, "A").json()
        url = self.url("school-class-detail", c["id"])
        r = self.client.patch(url, {"capacity": 25, "section": "B"})
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.json()["title"], "5-B")
        self.assertEqual(self.client.patch(url, {"academic_year": b["id"]}).status_code, 400)
        self.assertEqual(self.client.patch(url, {"academic_year": a["id"], "capacity": 20}).status_code, 200)
        self.assertEqual(self.client.delete(url).status_code, 405)
        self.assertTrue(AuditLog.objects.filter(action="school.class_updated").exists())

    def test_other_organization_class_is_404(self):
        y = self.year()
        c = self.klass(y["id"], 5, "A").json()
        outsider = self.make_user("outsider")
        other = self.make_org("Boshqa", owner=outsider)
        Organization.objects.filter(pk=other.pk).update(type=Organization.Type.PRIVATE_SCHOOL)
        self.login(outsider)
        self.assertEqual(self.client.get(self.url("school-class-detail", c["id"], org=other)).status_code, 404)
        self.assertEqual(self.client.patch(self.url("school-class-detail", c["id"], org=other), {"capacity": 5}).status_code, 404)


class ConcurrencyTests(TransactionTestCase):
    """Parallel so'rovlar o'quv yillarini kesishtirib yubora olmaydi."""

    def test_overlapping_years_in_parallel(self):
        user = get_user_model().objects.create_user(username="owner", password="Test-parol-12345")
        org = Organization.objects.create(name="Nur Maktab", type=Organization.Type.PRIVATE_SCHOOL)
        results = []

        def worker(i):
            try:
                services.create_year(
                    organization=org, user=user,
                    data={"name": f"Y{i}", "starts_on": date(2026, 9, 1), "ends_on": date(2027, 5, 31)},
                )
                results.append("ok")
            except services.SchoolConflict:
                results.append("conflict")
            finally:
                connection.close()

        threads = [threading.Thread(target=worker, args=(i,)) for i in range(4)]
        [t.start() for t in threads]
        [t.join() for t in threads]
        self.assertEqual(results.count("ok"), 1, results)
        self.assertEqual(AcademicYear.objects.filter(organization=org).count(), 1)
        self.assertEqual(AcademicYear.objects.filter(organization=org, is_current=True).count(), 1)
