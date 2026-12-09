import threading
from datetime import date, timedelta

from django.db import connection
from django.test import TransactionTestCase
from django.urls import reverse

from apps.audit.models import AuditLog
from apps.billing.models import Subscription
from apps.organizations.models import Branch, Membership, Organization
from apps.organizations.roles import Role
from apps.school import services
from apps.school.models import AcademicYear, SchoolClass, Term
from tests.organizations.helpers import TenantTestCase


class Base(TenantTestCase):
    def setUp(self):
        self.owner = self.make_user("owner")
        self.org = self.make_school("Nur Maktab", self.owner)
        self.login(self.owner)

    def make_school(self, name, owner):
        org = self.make_org(name, owner=owner)
        Organization.objects.filter(pk=org.pk).update(type="private_school")
        org.refresh_from_db()
        return org

    def url(self, name, *args, org=None):
        return reverse(name, args=[(org or self.org).pk, *args])

    def year(self, name="2026-2027", start="2026-09-01", end="2027-05-31", expect=201):
        r = self.client.post(self.url("school-year-list"), {"name": name, "start_date": start, "end_date": end})
        self.assertEqual(r.status_code, expect, r.content)
        return r.json()

    def level(self, name="5-sinf", ordinal=5, expect=201):
        r = self.client.post(self.url("school-level-list"), {"name": name, "ordinal": ordinal})
        self.assertEqual(r.status_code, expect, r.content)
        return r.json()

    def klass(self, year, level, section="A", expect=201, **extra):
        data = {"year": year["id"], "level": level["id"], "section": section}
        data.update(extra)
        r = self.client.post(self.url("school-class-list"), data)
        self.assertEqual(r.status_code, expect, r.content)
        return r.json()

    def as_role(self, name, role):
        u = self.make_user(name)
        self.join(u, self.org, role)
        self.login(u)
        return u


class SettingsTests(Base):
    def test_defaults_presets_and_update(self):
        d = self.client.get(self.url("school-settings")).json()
        self.assertEqual((d["country"], d["grading_scale"], d["period_type"], d["currency"]),
                         ("uz", "five_point", "quarter", "UZS"))
        self.assertEqual(d["grading_scale_info"]["max"], 5)
        r = self.client.patch(self.url("school-settings"), {"country": "us", "apply_preset": True})
        d = r.json()
        self.assertEqual((d["grading_scale"], d["period_type"], d["currency"], d["lesson_minutes"]),
                         ("letter_us", "semester", "USD", 50))
        self.assertEqual(d["grading_scale_info"]["kind"], "letter")
        self.assertTrue(AuditLog.objects.filter(action="school_settings.updated").exists())

    def test_explicit_values_beat_preset(self):
        d = self.client.patch(self.url("school-settings"),
                              {"country": "ru", "apply_preset": True, "lesson_minutes": 40}).json()
        self.assertEqual((d["country"], d["lesson_minutes"], d["school_week_days"]), ("ru", 40, 5))

    def test_scale_change_resets_pass_score_and_validates(self):
        d = self.client.patch(self.url("school-settings"), {"grading_scale": "hundred_point"}).json()
        self.assertEqual((d["grading_scale"], d["pass_score"]), ("hundred_point", "56.00"))
        r = self.client.patch(self.url("school-settings"), {"grading_scale": "five_point", "pass_score": "7"})
        self.assertEqual(r.status_code, 400)
        r = self.client.patch(self.url("school-settings"), {"pass_score": "150"})
        self.assertEqual(r.status_code, 400)
        r = self.client.patch(self.url("school-settings"), {"grading_scale": "letter_us", "pass_score": "5"})
        self.assertEqual(r.status_code, 400)

    def test_validation(self):
        for bad in ({"grading_scale": "zzz"}, {"period_type": "zzz"}, {"school_week_days": 4}, {"school_week_days": 8},
                    {"lesson_minutes": 5}, {"currency": "SO'M"}, {"country": "xx", "apply_preset": True}):
            self.assertEqual(self.client.patch(self.url("school-settings"), bad).status_code, 400, bad)
        self.assertEqual(self.client.patch(self.url("school-settings"), {"currency": "eur"}).json()["currency"], "EUR")

    def test_presets_endpoint(self):
        d = self.client.get(self.url("school-presets")).json()
        self.assertEqual({c["country"] for c in d["countries"]}, {"uz", "ru", "kz", "tj", "us", "uk", "other"})
        self.assertEqual({s["code"] for s in d["scales"]}, {"five_point", "ten_point", "hundred_point", "letter_us"})

    def test_only_owner_and_director_change_settings(self):
        self.as_role("adm", Role.ADMIN)
        self.assertEqual(self.client.get(self.url("school-settings")).status_code, 200)
        self.assertEqual(self.client.patch(self.url("school-settings"), {"lesson_minutes": 40}).status_code, 403)
        self.as_role("dir", Role.DIRECTOR)
        self.assertEqual(self.client.patch(self.url("school-settings"), {"lesson_minutes": 40}).status_code, 200)


class YearTests(Base):
    def test_create_first_is_current_and_validation(self):
        a = self.year()
        b = self.year("2027-2028", "2027-09-01", "2028-05-31")
        self.assertEqual((a["is_current"], b["is_current"]), (True, False))
        self.assertTrue(AuditLog.objects.filter(action="academic_year.created").exists())
        for bad in ({"end_date": "2026-09-01"}, {"end_date": "2026-08-01"}, {"end_date": "2028-12-31"},
                    {"name": " "}, {"start_date": "bad"}):
            data = {"name": "Y", "start_date": "2030-09-01", "end_date": "2031-05-31", **bad}
            self.assertEqual(self.client.post(self.url("school-year-list"), data).status_code, 400, bad)

    def test_overlap_and_duplicate_name(self):
        self.year()
        r = self.client.post(self.url("school-year-list"), {"name": "Boshqa", "start_date": "2027-05-01", "end_date": "2027-12-31"})
        self.assertEqual((r.status_code, self.error_code(r)), (409, "year_overlap"))
        r = self.client.post(self.url("school-year-list"), {"name": "2026-2027", "start_date": "2028-09-01", "end_date": "2029-05-31"})
        self.assertEqual((r.status_code, self.error_code(r)), (409, "year_exists"))
        self.year("2027-2028", "2027-06-01", "2028-05-31")  # chegaradan keyin: mumkin

    def test_set_current_switches_exactly_one(self):
        a = self.year()
        b = self.year("2027-2028", "2027-09-01", "2028-05-31")
        r = self.client.post(self.url("school-year-current", b["id"]))
        self.assertEqual(r.json()["is_current"], True)
        self.assertEqual(list(AcademicYear.objects.filter(is_current=True).values_list("pk", flat=True)), [b["id"]])
        self.assertFalse(AcademicYear.objects.get(pk=a["id"]).is_current)

    def test_update_checks_terms_and_dates(self):
        a = self.year()
        self.client.post(self.url("school-term-generate", a["id"]))
        u = self.url("school-year-detail", a["id"])
        r = self.client.patch(u, {"end_date": "2027-03-01"})
        self.assertEqual((r.status_code, self.error_code(r)), (409, "terms_outside_year"))
        self.assertEqual(self.client.patch(u, {"name": "Yangi nom"}).json()["name"], "Yangi nom")
        self.assertEqual(self.client.patch(u, {"end_date": "2027-06-30"}).status_code, 200)
        self.assertEqual(self.client.patch(u, {"end_date": "2026-01-01"}).status_code, 400)

    def test_delete_rules(self):
        a = self.year()
        lvl = self.level()
        self.klass(a, lvl)
        r = self.client.delete(self.url("school-year-detail", a["id"]))
        self.assertEqual((r.status_code, self.error_code(r)), (409, "year_has_classes"))
        b = self.year("2027-2028", "2027-09-01", "2028-05-31")
        self.client.post(self.url("school-term-generate", b["id"]))
        self.assertEqual(self.client.delete(self.url("school-year-detail", b["id"])).status_code, 204)
        self.assertEqual(Term.objects.count(), 0)

    def test_list_and_isolation(self):
        a = self.year()
        other_owner = self.make_user("o2")
        other = self.make_school("Boshqa maktab", other_owner)
        self.login(other_owner)
        self.assertEqual(self.client.get(self.url("school-year-list", org=other)).json()["count"], 0)
        self.assertEqual(self.client.get(self.url("school-year-detail", a["id"], org=other)).status_code, 404)
        self.assertEqual(self.client.post(self.url("school-year-current", a["id"], org=other)).status_code, 404)
        self.assertEqual(self.client.delete(self.url("school-year-detail", a["id"], org=other)).status_code, 404)


class TermTests(Base):
    def setUp(self):
        super().setUp()
        self.y = self.year()

    def terms(self):
        return self.client.get(self.url("school-term-list", self.y["id"])).json()

    def test_generate_by_period_type_covers_year_without_gaps(self):
        r = self.client.post(self.url("school-term-generate", self.y["id"]))
        self.assertEqual(r.status_code, 201)
        t = r.json()
        self.assertEqual([x["name"] for x in t], ["1-chorak", "2-chorak", "3-chorak", "4-chorak"])
        self.assertEqual((t[0]["start_date"], t[-1]["end_date"]), ("2026-09-01", "2027-05-31"))
        for prev, nxt in zip(t, t[1:]):
            self.assertEqual(date.fromisoformat(prev["end_date"]) + timedelta(days=1), date.fromisoformat(nxt["start_date"]))
        r = self.client.post(self.url("school-term-generate", self.y["id"]))
        self.assertEqual((r.status_code, self.error_code(r)), (409, "terms_exist"))

    def test_generate_follows_settings(self):
        self.client.patch(self.url("school-settings"), {"period_type": "semester"})
        t = self.client.post(self.url("school-term-generate", self.y["id"])).json()
        self.assertEqual([x["name"] for x in t], ["1-semestr", "2-semestr"])
        z = self.year("2027-2028", "2027-09-01", "2028-05-31")
        self.client.patch(self.url("school-settings"), {"period_type": "trimester"})
        self.assertEqual(len(self.client.post(self.url("school-term-generate", z["id"])).json()), 3)

    def test_manual_create_validation_overlap_and_number(self):
        u = self.url("school-term-list", self.y["id"])
        ok = self.client.post(u, {"number": 1, "name": "1-chorak", "start_date": "2026-09-01", "end_date": "2026-11-01"})
        self.assertEqual(ok.status_code, 201, ok.content)
        r = self.client.post(u, {"number": 1, "name": "x", "start_date": "2026-11-10", "end_date": "2026-12-10"})
        self.assertEqual((r.status_code, self.error_code(r)), (409, "term_number_exists"))
        r = self.client.post(u, {"number": 2, "name": "x", "start_date": "2026-10-20", "end_date": "2026-12-10"})
        self.assertEqual((r.status_code, self.error_code(r)), (409, "term_overlap"))
        for bad in ({"start_date": "2026-08-01"}, {"end_date": "2027-07-01"}, {"number": 7}, {"number": 0},
                    {"name": " "}, {"start_date": "2026-12-10", "end_date": "2026-12-01"}):
            data = {"number": 3, "name": "T", "start_date": "2026-12-01", "end_date": "2026-12-20", **bad}
            self.assertEqual(self.client.post(u, data).status_code, 400, bad)
        self.assertEqual(self.client.post(u, {"number": 2, "name": "2", "start_date": "2026-11-02", "end_date": "2026-12-10"}).status_code, 201)

    def test_update_and_delete(self):
        self.client.post(self.url("school-term-generate", self.y["id"]))
        first, second = self.terms()[:2]
        u = self.url("school-term-detail", first["id"])
        r = self.client.patch(u, {"end_date": second["end_date"]})
        self.assertEqual((r.status_code, self.error_code(r)), (409, "term_overlap"))
        self.assertEqual(self.client.patch(u, {"name": "Kuz"}).json()["name"], "Kuz")
        r = self.client.patch(u, {"number": 2})
        self.assertEqual((r.status_code, self.error_code(r)), (409, "term_number_exists"))
        self.assertEqual(self.client.delete(u).status_code, 204)
        self.assertEqual(len(self.terms()), 3)
        self.assertEqual(self.client.get(self.url("school-term-detail", second["id"])).status_code, 200)

    def test_isolation(self):
        self.client.post(self.url("school-term-generate", self.y["id"]))
        t = self.terms()[0]
        other_owner = self.make_user("o2")
        other = self.make_school("Boshqa", other_owner)
        self.login(other_owner)
        self.assertEqual(self.client.get(self.url("school-term-detail", t["id"], org=other)).status_code, 404)
        self.assertEqual(self.client.get(self.url("school-term-list", self.y["id"], org=other)).status_code, 404)
        self.assertEqual(self.client.post(self.url("school-term-generate", self.y["id"], org=other)).status_code, 404)


class LevelTests(Base):
    def test_crud_and_uniqueness(self):
        a = self.level("1-sinf", 1)
        self.level("2-sinf", 2)
        for name, ordinal in (("1-SINF", 9), ("9-sinf", 1)):
            r = self.client.post(self.url("school-level-list"), {"name": name, "ordinal": ordinal})
            self.assertEqual((r.status_code, self.error_code(r)), (409, "level_exists"), name)
        for bad in ({"name": " ", "ordinal": 3}, {"name": "X", "ordinal": 99}, {"name": "X", "ordinal": -1}):
            self.assertEqual(self.client.post(self.url("school-level-list"), bad).status_code, 400, bad)
        self.assertEqual([x["name"] for x in self.client.get(self.url("school-level-list")).json()], ["1-sinf", "2-sinf"])
        u = self.url("school-level-detail", a["id"])
        self.assertEqual(self.client.patch(u, {"name": "Birinchi"}).json()["name"], "Birinchi")
        r = self.client.patch(u, {"ordinal": 2})
        self.assertEqual((r.status_code, self.error_code(r)), (409, "level_exists"))
        self.assertEqual(self.client.delete(u).status_code, 204)

    def test_cannot_delete_level_with_classes(self):
        lvl = self.level()
        self.klass(self.year(), lvl)
        r = self.client.delete(self.url("school-level-detail", lvl["id"]))
        self.assertEqual((r.status_code, self.error_code(r)), (409, "level_has_classes"))


class ClassTests(Base):
    def setUp(self):
        super().setUp()
        self.y = self.year()
        self.l = self.level()

    def test_create_and_naming(self):
        t = self.make_user("t1")
        self.join(t, self.org, Role.TEACHER)
        branch = Branch.objects.filter(organization=self.org).first()
        c = self.klass(self.y, self.l, "A", homeroom_teacher=t.pk, capacity=25, branch=branch.pk)
        self.assertEqual((c["name"], c["capacity"], c["homeroom_teacher_name"], c["is_active"]), ("5-sinf A", 25, "t1", True))
        self.assertTrue(AuditLog.objects.filter(action="school_class.created").exists())

    def test_uniqueness_case_insensitive_and_validation(self):
        self.klass(self.y, self.l, "A")
        r = self.client.post(self.url("school-class-list"), {"year": self.y["id"], "level": self.l["id"], "section": "a"})
        self.assertEqual((r.status_code, self.error_code(r)), (409, "class_exists"))
        self.klass(self.y, self.l, "B")
        y2 = self.year("2027-2028", "2027-09-01", "2028-05-31")
        self.klass(y2, self.l, "A")  # boshqa yil: mumkin
        for bad in ({"section": " "}, {"capacity": 0}, {"capacity": 1000}, {"year": 999999}, {"level": 999999}):
            data = {"year": self.y["id"], "level": self.l["id"], "section": "Z", **bad}
            self.assertEqual(self.client.post(self.url("school-class-list"), data).status_code, 400, bad)

    def test_references_must_belong_to_organization(self):
        other_owner = self.make_user("o2")
        other = self.make_school("Boshqa", other_owner)
        self.login(other_owner)
        oy = self.client.post(self.url("school-year-list", org=other),
                              {"name": "Y", "start_date": "2026-09-01", "end_date": "2027-05-31"}).json()
        ol = self.client.post(self.url("school-level-list", org=other), {"name": "L", "ordinal": 1}).json()
        self.login(self.owner)
        base = {"year": self.y["id"], "level": self.l["id"], "section": "Q"}
        for bad in ({"year": oy["id"]}, {"level": ol["id"]},
                    {"branch": Branch.objects.filter(organization=other).first().pk},
                    {"homeroom_teacher": other_owner.pk}, {"homeroom_teacher": self.make_user("stranger").pk}):
            self.assertEqual(self.client.post(self.url("school-class-list"), {**base, **bad}).status_code, 400, bad)

    def test_update_delete_and_filters(self):
        a = self.klass(self.y, self.l, "A")
        l2 = self.level("6-sinf", 6)
        self.klass(self.y, l2, "A")
        u = self.url("school-class-detail", a["id"])
        self.assertEqual(self.client.patch(u, {"capacity": 30, "is_active": False}).json()["capacity"], 30)
        self.assertEqual(self.client.patch(u, {"section": "B", "level": l2["id"]}).status_code, 200)  # 6-sinf B: bo'sh
        r = self.client.patch(u, {"section": "A"})  # 6-sinf A allaqachon bor
        self.assertEqual((r.status_code, self.error_code(r)), (409, "class_exists"))
        g = lambda **p: self.client.get(self.url("school-class-list"), p).json()["count"]  # noqa: E731
        self.assertEqual((g(), g(level=l2["id"]), g(active=1), g(current=1)), (2, 2, 1, 2))
        y2 = self.year("2027-2028", "2027-09-01", "2028-05-31")
        self.klass(y2, self.l, "A")
        self.assertEqual((g(year=y2["id"]), g(current=1)), (1, 2))
        self.assertEqual(self.client.delete(u).status_code, 204)

    def test_roles(self):
        c = self.klass(self.y, self.l)
        self.as_role("tch", Role.TEACHER)
        self.assertEqual(self.client.get(self.url("school-class-list")).status_code, 200)
        self.assertEqual(self.client.post(self.url("school-class-list"), {"year": self.y["id"], "level": self.l["id"], "section": "Z"}).status_code, 403)
        self.assertEqual(self.client.delete(self.url("school-class-detail", c["id"])).status_code, 403)
        self.as_role("acc", Role.ACCOUNTANT)
        self.assertEqual(self.client.get(self.url("school-year-list")).status_code, 200)
        self.assertEqual(self.client.post(self.url("school-year-list"), {"name": "Y", "start_date": "2030-09-01", "end_date": "2031-05-31"}).status_code, 403)
        self.as_role("adm", Role.ADMIN)
        self.assertEqual(self.client.post(self.url("school-class-list"), {"year": self.y["id"], "level": self.l["id"], "section": "Z"}).status_code, 201)


class AccessTests(Base):
    def test_learning_center_blocked_and_subscription_rules(self):
        self.year()
        Subscription.objects.filter(organization=self.org).delete()
        self.assertEqual(self.client.get(self.url("school-year-list")).status_code, 200)
        r = self.client.post(self.url("school-year-list"), {"name": "Y", "start_date": "2030-09-01", "end_date": "2031-05-31"})
        self.assertEqual((r.status_code, self.error_code(r)), (403, "subscription_inactive"))
        Organization.objects.filter(pk=self.org.pk).update(type="learning_center")
        r = self.client.get(self.url("school-year-list"))
        self.assertEqual((r.status_code, self.error_code(r)), (403, "not_private_school"))

    def test_crm_endpoints_blocked_for_school(self):
        r = self.client.get(reverse("student-list", args=[self.org.pk]))
        self.assertEqual((r.status_code, self.error_code(r)), (403, "not_learning_center"))


class ConcurrencyTests(TransactionTestCase):
    def setUp(self):
        from django.contrib.auth import get_user_model

        self.user = get_user_model().objects.create_user("u", password="x")
        self.org = Organization.objects.create(name="O", type=Organization.Type.PRIVATE_SCHOOL)
        Membership.objects.create(user=self.user, organization=self.org, role=Role.OWNER)

    def run_parallel(self, fn, n=6):
        results = []

        def worker(i):
            try:
                fn(i)
                results.append("ok")
            except Exception as e:  # noqa: BLE001
                results.append(type(e).__name__)
            finally:
                connection.close()

        threads = [threading.Thread(target=worker, args=(i,)) for i in range(n)]
        [t.start() for t in threads]
        [t.join() for t in threads]
        return results

    def test_overlapping_years_cannot_be_created_in_parallel(self):
        res = self.run_parallel(lambda i: services.create_year(
            organization=self.org, user=self.user,
            data={"name": f"Y{i}", "start_date": date(2026, 9, 1), "end_date": date(2027, 5, 31)}))
        self.assertEqual(res.count("ok"), 1, res)
        self.assertEqual(AcademicYear.objects.count(), 1)

    def test_same_class_cannot_be_created_twice_in_parallel(self):
        year = services.create_year(organization=self.org, user=self.user,
                                    data={"name": "Y", "start_date": date(2026, 9, 1), "end_date": date(2027, 5, 31)})
        level = services.create_level(organization=self.org, user=self.user, data={"name": "5", "ordinal": 5})
        res = self.run_parallel(lambda i: services.create_class(
            organization=self.org, user=self.user, data={"year": year, "level": level, "section": "A"}))
        self.assertEqual(res.count("ok"), 1, res)
        self.assertEqual(SchoolClass.objects.count(), 1)

    def test_set_current_leaves_exactly_one_current_year(self):
        years = [services.create_year(organization=self.org, user=self.user, data={
            "name": f"Y{i}", "start_date": date(2020 + i, 9, 1), "end_date": date(2021 + i, 5, 31)}) for i in range(4)]
        res = self.run_parallel(lambda i: services.set_current_year(year=years[i % 4], user=self.user), n=8)
        self.assertEqual(res.count("ok"), 8, res)
        self.assertEqual(AcademicYear.objects.filter(is_current=True).count(), 1)
