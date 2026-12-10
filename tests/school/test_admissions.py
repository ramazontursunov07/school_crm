import threading
from datetime import date, timedelta

from django.db import connection
from django.test import TransactionTestCase
from django.utils import timezone

from apps.audit.models import AuditLog
from apps.billing.models import Plan, Subscription
from apps.organizations.models import Membership, Organization
from apps.organizations.roles import Role
from apps.school import registry, services
from apps.school.models import Admission, ClassEnrollment, SchoolStudent
from tests.school.test_structure import Base

BIRTH = "2018-03-10"


class Helpers(Base):
    def setUp(self):
        super().setUp()
        self.y = self.year()
        self.lvl = self.level()

    def student(self, first="Ali", last="Valiyev", expect=201, **extra):
        data = {"first_name": first, "last_name": last, "birth_date": BIRTH, **extra}
        r = self.client.post(self.url("school-student-list"), data)
        self.assertEqual(r.status_code, expect, r.content)
        return r.json()

    def enroll(self, student, klass, expect=201, name="school-student-enroll", **extra):
        r = self.client.post(self.url(name, student["id"]), {"school_class": klass["id"], **extra})
        self.assertEqual(r.status_code, expect, r.content)
        return r.json()

    def admission(self, first="Vali", expect=201, **extra):
        data = {"year": self.y["id"], "level": self.lvl["id"], "first_name": first, "last_name": "Karimov",
                "birth_date": BIRTH, "guardian_name": "Karim Karimov", "guardian_phone": "+998 90 123 45 67",
                **extra}
        r = self.client.post(self.url("school-admission-list"), data)
        self.assertEqual(r.status_code, expect, r.content)
        return r.json()

    def set_status(self, adm, status, expect=200, **extra):
        r = self.client.post(self.url("school-admission-status", adm["id"]), {"status": status, **extra})
        self.assertEqual(r.status_code, expect, r.content)
        return r

    def limit(self, n):
        plan = Subscription.objects.get(organization=self.org).plan
        plan.max_students = n
        plan.save()


class StudentTests(Helpers):
    def test_create_with_class_and_view(self):
        k = self.klass(self.y, self.lvl, "A", capacity=2)
        s = self.student(school_class=k["id"], phone="90 123-45-67")
        self.assertEqual((s["status"], s["full_name"], s["phone"]), ("active", "Valiyev Ali", "901234567"))
        self.assertEqual(s["current_class"]["name"], "5-sinf A")
        c = self.client.get(self.url("school-class-detail", k["id"])).json()
        self.assertEqual((c["students_count"], c["free_slots"]), (1, 1))
        r = self.client.get(self.url("school-class-students", k["id"])).json()
        self.assertEqual(r["count"], 1)
        self.assertTrue(AuditLog.objects.filter(action="school.student_created").exists())

    def test_validation(self):
        for bad in ({"birth_date": "2999-01-01"}, {"birth_date": "1900-01-01"}, {"first_name": " "},
                    {"phone": "abc"}, {"branch": 999999}):
            self.student(expect=400, **bad)
        self.assertEqual(self.client.post(self.url("school-student-list"), {"first_name": "A"}).status_code, 400)

    def test_status_cannot_be_forced_on_create_and_filters(self):
        s = self.student(status="left")
        self.assertEqual(s["status"], "active")
        self.student("Bobur", "Aliyev")
        g = lambda **p: self.client.get(self.url("school-student-list"), p).json()["count"]  # noqa: E731
        self.assertEqual((g(), g(q="bob"), g(q="valiyev"), g(status="left"), g(status="all")), (2, 1, 1, 0, 2))
        self.client.patch(self.url("school-student-detail", s["id"]), {"status": "left"})
        self.assertEqual((g(), g(status="left"), g(status="all")), (1, 1, 2))

    def test_leaving_closes_enrollment_and_return_needs_new_placement(self):
        k = self.klass(self.y, self.lvl, "A", capacity=1)
        s = self.student(school_class=k["id"])
        r = self.client.patch(self.url("school-student-detail", s["id"]), {"status": "left"})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(ClassEnrollment.objects.get().status, "left")
        c = self.client.get(self.url("school-class-detail", k["id"])).json()
        self.assertEqual(c["free_slots"], 1)
        self.client.patch(self.url("school-student-detail", s["id"]), {"status": "active"})
        self.enroll(s, k)

    def test_student_limit(self):
        self.limit(2)
        a = self.student("A")
        self.student("B")
        r = self.client.post(self.url("school-student-list"),
                             {"first_name": "C", "last_name": "C", "birth_date": BIRTH})
        self.assertEqual((r.status_code, self.error_code(r)), (403, "plan_limit_reached"))
        self.client.patch(self.url("school-student-detail", a["id"]), {"status": "left"})
        self.student("C")  # chiqib ketgan limitga kirmaydi
        r = self.client.patch(self.url("school-student-detail", a["id"]), {"status": "active"})
        self.assertEqual((r.status_code, self.error_code(r)), (403, "plan_limit_reached"))

    def test_guardians(self):
        s = self.student()
        u = self.url("school-student-guardians", s["id"])
        r = self.client.post(u, {"full_name": "Ota", "phone": "+998901112233", "relation": "father"})
        self.assertEqual((r.status_code, r.json()["is_primary"]), (201, True))
        r2 = self.client.post(u, {"full_name": "Ona", "phone": "+998901112244", "relation": "mother", "is_primary": True})
        self.assertEqual(r2.status_code, 201)
        d = self.client.get(self.url("school-student-detail", s["id"])).json()
        self.assertEqual([(g["relation"], g["is_primary"]) for g in d["guardians"]], [("mother", True), ("father", False)])
        self.assertEqual(self.client.post(u, {"full_name": "Ota", "phone": "+998901112233"}).status_code, 409)
        self.assertEqual(self.client.post(u, {"full_name": "X", "phone": "12"}).status_code, 400)
        g_id = r2.json()["guardian"]
        self.assertEqual(self.client.delete(self.url("school-student-guardian-delete", s["id"], g_id)).status_code, 204)
        d = self.client.get(self.url("school-student-detail", s["id"])).json()
        self.assertEqual([g["is_primary"] for g in d["guardians"]], [True])  # ota asosiy bo'ldi
        self.assertEqual(self.client.delete(self.url("school-student-guardian-delete", s["id"], g_id)).status_code, 400)

    def test_isolation_and_roles(self):
        s = self.student()
        other_owner = self.make_user("o2")
        other = self.make_school("Boshqa", other_owner)
        self.login(other_owner)
        self.assertEqual(self.client.get(self.url("school-student-detail", s["id"], org=other)).status_code, 404)
        self.assertEqual(self.client.get(self.url("school-student-list", org=other)).json()["count"], 0)
        self.login(self.owner)
        self.as_role("acc", Role.ACCOUNTANT)
        self.assertEqual(self.client.get(self.url("school-student-list")).status_code, 200)
        self.assertEqual(self.client.post(self.url("school-student-list"), {}).status_code, 403)
        self.as_role("tch", Role.TEACHER)
        self.assertEqual(self.client.get(self.url("school-student-list")).status_code, 403)
        self.as_role("adm", Role.ADMIN)
        self.assertEqual(self.client.get(self.url("school-student-list")).status_code, 200)


class PlacementTests(Helpers):
    def test_capacity_enroll_and_transfer(self):
        a = self.klass(self.y, self.lvl, "A", capacity=1)
        b = self.klass(self.y, self.lvl, "B")
        s1, s2 = self.student("A"), self.student("B")
        self.enroll(s1, a)
        r = self.client.post(self.url("school-student-enroll", s2["id"]), {"school_class": a["id"]})
        self.assertEqual((r.status_code, self.error_code(r)), (409, "class_full"))
        r = self.client.post(self.url("school-student-enroll", s1["id"]), {"school_class": b["id"]})
        self.assertEqual((r.status_code, self.error_code(r)), (409, "already_in_class"))
        r = self.client.post(self.url("school-student-transfer", s1["id"]), {"school_class": a["id"]})
        self.assertEqual(self.error_code(r), "same_class")
        r = self.client.post(self.url("school-student-transfer", s2["id"]), {"school_class": b["id"]})
        self.assertEqual(self.error_code(r), "not_in_class")
        self.enroll(s1, b, name="school-student-transfer")
        self.enroll(s2, a)  # A bo'shadi
        hist = self.client.get(self.url("school-student-enrollments", s1["id"])).json()
        self.assertEqual([(h["class_name"], h["status"]) for h in hist], [("5-sinf B", "active"), ("5-sinf A", "left")])

    def test_inactive_class_student_not_active_and_foreign_class(self):
        k = self.klass(self.y, self.lvl, "A", is_active=False)
        s = self.student()
        r = self.client.post(self.url("school-student-enroll", s["id"]), {"school_class": k["id"]})
        self.assertEqual(self.error_code(r), "class_inactive")
        self.client.patch(self.url("school-student-detail", s["id"]), {"status": "left"})
        k2 = self.klass(self.y, self.lvl, "B")
        r = self.client.post(self.url("school-student-enroll", s["id"]), {"school_class": k2["id"]})
        self.assertEqual(self.error_code(r), "student_not_active")
        other_owner = self.make_user("o2")
        other = self.make_school("Boshqa", other_owner)
        self.login(other_owner)
        oy = self.client.post(self.url("school-year-list", org=other),
                              {"name": "Y", "start_date": "2026-09-01", "end_date": "2027-05-31"}).json()
        ol = self.client.post(self.url("school-level-list", org=other), {"name": "L", "ordinal": 1}).json()
        ok = self.client.post(self.url("school-class-list", org=other),
                              {"year": oy["id"], "level": ol["id"], "section": "A"}).json()
        self.login(self.owner)
        self.client.patch(self.url("school-student-detail", s["id"]), {"status": "active"})
        r = self.client.post(self.url("school-student-enroll", s["id"]), {"school_class": ok["id"]})
        self.assertEqual(r.status_code, 400)

    def test_one_class_per_year_but_one_per_each_year(self):
        a = self.klass(self.y, self.lvl, "A")
        y2 = self.year("2027-2028", "2027-09-01", "2028-05-31")
        a2 = self.klass(y2, self.lvl, "A")
        s = self.student()
        self.enroll(s, a)
        self.enroll(s, a2)  # boshqa o'quv yili: mumkin

    def test_class_guards(self):
        k = self.klass(self.y, self.lvl, "A", capacity=3)
        s = self.student(school_class=k["id"])
        u = self.url("school-class-detail", k["id"])
        r = self.client.patch(u, {"capacity": 0})
        self.assertEqual(r.status_code, 400)
        self.student("B", school_class=k["id"])
        r = self.client.patch(u, {"capacity": 1})
        self.assertEqual((r.status_code, self.error_code(r)), (409, "capacity_below_students"))
        self.assertEqual(self.client.patch(u, {"capacity": 2}).status_code, 200)
        y2 = self.year("2027-2028", "2027-09-01", "2028-05-31")
        r = self.client.patch(u, {"year": y2["id"]})
        self.assertEqual((r.status_code, self.error_code(r)), (409, "class_has_students"))
        r = self.client.delete(u)
        self.assertEqual((r.status_code, self.error_code(r)), (409, "class_has_students"))
        self.assertTrue(s)


class AdmissionTests(Helpers):
    def test_full_flow_to_student(self):
        k = self.klass(self.y, self.lvl, "A", capacity=1)
        a = self.admission()
        self.assertEqual((a["status"], a["level_name"], a["year_name"]), ("new", "5-sinf", "2026-2027"))
        r = self.client.post(self.url("school-admission-enroll", a["id"]), {"school_class": k["id"]})
        self.assertEqual((r.status_code, self.error_code(r)), (409, "not_accepted"))
        self.set_status(a, "interview", interview_at="2026-08-01T10:00:00+05:00")
        self.set_status(a, "accepted", note="Yaxshi")
        r = self.client.post(self.url("school-admission-enroll", a["id"]), {"school_class": k["id"]})
        self.assertEqual(r.status_code, 200, r.content)
        d = r.json()
        self.assertEqual(d["status"], "enrolled")
        s = SchoolStudent.objects.get(pk=d["student"])
        self.assertEqual((s.full_name, s.status), ("Karimov Vali", "active"))
        self.assertEqual(s.enrollments.get().school_class_id, k["id"])
        link = s.guardian_links.get()
        self.assertEqual((link.guardian.phone, link.is_primary), ("+998901234567", True))
        self.assertEqual(self.client.patch(self.url("school-admission-detail", a["id"]), {"note": "x"}).status_code, 409)
        self.assertTrue(AuditLog.objects.filter(action="school.admission_enrolled").exists())

    def test_transitions_and_rules(self):
        a = self.admission()
        r = self.set_status(a, "rejected", expect=400)  # sabab shart
        self.set_status(a, "interview", expect=400)  # vaqt shart
        r = self.set_status(a, "enrolled", expect=409)
        self.assertEqual(self.error_code(r), "use_enroll")
        self.set_status(a, "rejected", note="Joy yo'q")
        r = self.set_status(a, "accepted", expect=409)
        self.assertEqual(self.error_code(r), "bad_transition")
        self.set_status(a, "new")  # qayta ochish
        self.assertEqual(self.client.get(self.url("school-admission-detail", a["id"])).json()["decision_note"], "")

    def test_enroll_rules(self):
        a = self.admission()
        self.set_status(a, "accepted")
        y2 = self.year("2027-2028", "2027-09-01", "2028-05-31")
        wrong_year = self.klass(y2, self.lvl, "A")
        r = self.client.post(self.url("school-admission-enroll", a["id"]), {"school_class": wrong_year["id"]})
        self.assertEqual(r.status_code, 400)
        k = self.klass(self.y, self.lvl, "A", capacity=1)
        full = self.student("X", school_class=k["id"])
        r = self.client.post(self.url("school-admission-enroll", a["id"]), {"school_class": k["id"]})
        self.assertEqual((r.status_code, self.error_code(r)), (409, "class_full"))
        # xato bo'lsa hech narsa o'zgarmaydi
        self.assertEqual(Admission.objects.get().status, "accepted")
        self.assertEqual(SchoolStudent.objects.count(), 1)
        self.assertTrue(full)
        self.limit(1)
        k2 = self.klass(self.y, self.lvl, "B")
        r = self.client.post(self.url("school-admission-enroll", a["id"]), {"school_class": k2["id"]})
        self.assertEqual((r.status_code, self.error_code(r)), (403, "plan_limit_reached"))

    def test_duplicates_validation_and_filters(self):
        a = self.admission()
        r = self.client.post(self.url("school-admission-list"), {
            "year": self.y["id"], "level": self.lvl["id"], "first_name": "VALI", "last_name": "X",
            "birth_date": BIRTH, "guardian_name": "K", "guardian_phone": "+998901234567"})
        self.assertEqual((r.status_code, self.error_code(r)), (409, "duplicate_admission"))
        self.set_status(a, "withdrawn")
        self.admission()  # yopilgandan keyin yangi ariza mumkin
        r = self.set_status(a, "new", expect=409)  # qayta ochish ochiq arizani takrorlaydi
        self.assertEqual(self.error_code(r), "duplicate_admission")
        for bad in ({"guardian_phone": "12"}, {"birth_date": "2999-01-01"}, {"level": 999999},
                    {"year": 999999}, {"guardian_relation": "x"}, {"source": "x"}, {"assigned_to": 999999}):
            self.admission("Z", expect=400, **bad)
        g = lambda **p: self.client.get(self.url("school-admission-list"), p).json()["count"]  # noqa: E731
        self.assertEqual((g(), g(status="withdrawn"), g(status="all"), g(level=self.lvl["id"]), g(q="karim")), (1, 1, 2, 1, 1))

    def test_update_open_admission_and_isolation_and_roles(self):
        a = self.admission()
        u = self.url("school-admission-detail", a["id"])
        self.assertEqual(self.client.patch(u, {"note": "Qo'ng'iroq qilindi"}).json()["note"], "Qo'ng'iroq qilindi")
        self.assertEqual(self.client.patch(u, {"status": "enrolled"}).json()["status"], "new")  # holat PATCH bilan o'zgarmaydi
        other_owner = self.make_user("o2")
        other = self.make_school("Boshqa", other_owner)
        self.login(other_owner)
        self.assertEqual(self.client.get(self.url("school-admission-detail", a["id"], org=other)).status_code, 404)
        self.login(self.owner)
        self.as_role("acc", Role.ACCOUNTANT)
        self.assertEqual(self.client.get(self.url("school-admission-list")).status_code, 200)
        self.assertEqual(self.client.post(self.url("school-admission-status", a["id"]), {"status": "accepted"}).status_code, 403)
        self.as_role("tch", Role.TEACHER)
        self.assertEqual(self.client.get(self.url("school-admission-list")).status_code, 403)

    def test_level_and_year_with_admissions_cannot_be_deleted(self):
        self.admission()
        r = self.client.delete(self.url("school-level-detail", self.lvl["id"]))
        self.assertEqual((r.status_code, self.error_code(r)), (409, "level_has_admissions"))
        r = self.client.delete(self.url("school-year-detail", self.y["id"]))
        self.assertEqual((r.status_code, self.error_code(r)), (409, "year_has_admissions"))


class RegistryConcurrencyTests(TransactionTestCase):
    def setUp(self):
        from django.contrib.auth import get_user_model

        self.user = get_user_model().objects.create_user("u", password="x")
        self.org = Organization.objects.create(name="O", type=Organization.Type.PRIVATE_SCHOOL)
        Membership.objects.create(user=self.user, organization=self.org, role=Role.OWNER)
        plan = Plan.objects.create(code="p", name="P", price_monthly=1000, max_students=3)
        now = timezone.now()
        Subscription.objects.create(organization=self.org, plan=plan, status=Subscription.Status.TRIALING,
                                    trial_started_at=now, trial_ends_at=now + timedelta(days=14))
        self.year = services.create_year(organization=self.org, user=self.user, data={
            "name": "Y", "start_date": date(2026, 9, 1), "end_date": date(2027, 5, 31)})
        self.level = services.create_level(organization=self.org, user=self.user, data={"name": "5", "ordinal": 5})

    def klass(self, section="A", capacity=None):
        return services.create_class(organization=self.org, user=self.user, data={
            "year": self.year, "level": self.level, "section": section, "capacity": capacity})

    def make_student(self, i):
        return SchoolStudent.objects.create(organization=self.org, first_name=f"S{i}", last_name="T",
                                            birth_date=date(2018, 1, 1), joined_on=date(2026, 9, 1))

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

    def test_class_capacity_holds_in_parallel(self):
        k = self.klass(capacity=2)
        students = [self.make_student(i) for i in range(3)]  # limit 3 ichida
        res = self.run_parallel(lambda i: registry.enroll_student(
            student=students[i % 3], school_class=k, joined_on=None, user=self.user), n=3)
        self.assertEqual(res.count("ok"), 2, res)
        self.assertEqual(ClassEnrollment.objects.filter(status="active").count(), 2)

    def test_student_limit_holds_in_parallel(self):
        res = self.run_parallel(lambda i: registry.create_student(
            organization=self.org, user=self.user,
            data={"first_name": f"S{i}", "last_name": "T", "birth_date": date(2018, 1, 1)}))
        self.assertEqual(res.count("ok"), 3, res)
        self.assertEqual(SchoolStudent.objects.count(), 3)

    def test_same_student_cannot_be_placed_twice_in_parallel(self):
        k1, k2 = self.klass("A"), self.klass("B")
        s = self.make_student(0)
        res = self.run_parallel(lambda i: registry.enroll_student(
            student=s, school_class=k1 if i % 2 else k2, joined_on=None, user=self.user))
        self.assertEqual(res.count("ok"), 1, res)
        self.assertEqual(ClassEnrollment.objects.filter(student=s, status="active").count(), 1)

    def test_admission_cannot_be_enrolled_twice_in_parallel(self):
        k = self.klass()
        adm = Admission.objects.create(
            organization=self.org, year=self.year, level=self.level, first_name="V", last_name="K",
            birth_date=date(2018, 1, 1), guardian_name="G", guardian_phone="+998901234567", status="accepted")
        res = self.run_parallel(lambda i: registry.enroll_admission(
            admission=adm, school_class=k, joined_on=None, user=self.user))
        self.assertEqual(res.count("ok"), 1, res)
        self.assertEqual(SchoolStudent.objects.count(), 1)
