import threading
from datetime import date

from django.db import connection
from django.test import TransactionTestCase

from apps.audit.models import AuditLog
from apps.organizations.models import Membership, Organization
from apps.organizations.roles import Role
from apps.school import services
from apps.school.models import CurriculumItem, Subject, TeachingAssignment
from tests.school.test_structure import Base


class Helpers(Base):
    def subject(self, name="Matematika", expect=201, **extra):
        r = self.client.post(self.url("school-subject-list"), {"name": name, **extra})
        self.assertEqual(r.status_code, expect, r.content)
        return r.json()

    def curriculum(self, level, subject, hours=5, expect=201):
        r = self.client.post(self.url("school-curriculum-list", level["id"]),
                             {"subject": subject["id"], "hours_per_week": hours})
        self.assertEqual(r.status_code, expect, r.content)
        return r.json()

    def teacher(self, username="t1", role=Role.TEACHER):
        u = self.make_user(username)
        self.join(u, self.org, role)
        return u

    def assign(self, klass, subject, teacher, expect=201):
        r = self.client.post(self.url("school-class-assignments", klass["id"]),
                             {"subject": subject["id"], "teacher": teacher.pk})
        self.assertEqual(r.status_code, expect, r.content)
        return r.json()


class SubjectTests(Helpers):
    def test_crud_uniqueness_and_filters(self):
        m = self.subject("Matematika", short_name=" Mat ")
        self.assertEqual((m["short_name"], m["is_active"]), ("Mat", True))
        r = self.client.post(self.url("school-subject-list"), {"name": "matematika"})
        self.assertEqual((r.status_code, self.error_code(r)), (409, "subject_exists"))
        self.assertEqual(self.client.post(self.url("school-subject-list"), {"name": "  "}).status_code, 400)
        b = self.subject("Biologiya")
        u = self.url("school-subject-detail", b["id"])
        self.assertEqual(self.client.patch(u, {"is_active": False}).json()["is_active"], False)
        r = self.client.patch(u, {"name": "MATEMATIKA"})
        self.assertEqual((r.status_code, self.error_code(r)), (409, "subject_exists"))
        g = lambda **p: len(self.client.get(self.url("school-subject-list"), p).json())  # noqa: E731
        self.assertEqual((g(), g(active=1), g(q="bio"), g(q="xyz")), (2, 1, 1, 0))
        self.assertEqual(self.client.delete(u).status_code, 204)
        self.assertTrue(AuditLog.objects.filter(action="subject.created").exists())

    def test_cannot_delete_subject_in_use(self):
        lvl = self.level()
        m = self.subject()
        self.curriculum(lvl, m)
        r = self.client.delete(self.url("school-subject-detail", m["id"]))
        self.assertEqual((r.status_code, self.error_code(r)), (409, "subject_in_use"))

    def test_isolation_and_roles(self):
        m = self.subject()
        other_owner = self.make_user("o2")
        other = self.make_school("Boshqa", other_owner)
        self.login(other_owner)
        self.assertEqual(self.client.get(self.url("school-subject-detail", m["id"], org=other)).status_code, 404)
        self.assertEqual(self.client.get(self.url("school-subject-list", org=other)).json(), [])
        self.login(self.owner)
        self.as_role("tch", Role.TEACHER)
        self.assertEqual(self.client.get(self.url("school-subject-list")).status_code, 200)
        self.assertEqual(self.client.post(self.url("school-subject-list"), {"name": "Fizika"}).status_code, 403)
        self.assertEqual(self.client.delete(self.url("school-subject-detail", m["id"])).status_code, 403)
        self.as_role("adm", Role.ADMIN)
        self.assertEqual(self.client.post(self.url("school-subject-list"), {"name": "Fizika"}).status_code, 201)


class CurriculumTests(Helpers):
    def setUp(self):
        super().setUp()
        self.lvl = self.level()
        self.math = self.subject()

    def test_add_update_delete(self):
        c = self.curriculum(self.lvl, self.math, 5)
        self.assertEqual((c["hours_per_week"], c["subject_name"]), (5, "Matematika"))
        r = self.client.post(self.url("school-curriculum-list", self.lvl["id"]),
                             {"subject": self.math["id"], "hours_per_week": 3})
        self.assertEqual((r.status_code, self.error_code(r)), (409, "curriculum_exists"))
        for bad in (0, 41):
            self.assertEqual(self.client.post(self.url("school-curriculum-list", self.lvl["id"]),
                                              {"subject": self.subject(f"F{bad}")["id"], "hours_per_week": bad}).status_code, 400)
        u = self.url("school-curriculum-detail", c["id"])
        self.assertEqual(self.client.patch(u, {"hours_per_week": 6}).json()["hours_per_week"], 6)
        self.assertEqual(self.client.patch(u, {"hours_per_week": 0}).status_code, 400)
        self.assertEqual(len(self.client.get(self.url("school-curriculum-list", self.lvl["id"])).json()), 1)
        self.assertEqual(self.client.delete(u).status_code, 204)
        self.assertFalse(CurriculumItem.objects.exists())

    def test_inactive_and_foreign_subject_rejected(self):
        self.client.patch(self.url("school-subject-detail", self.math["id"]), {"is_active": False})
        r = self.client.post(self.url("school-curriculum-list", self.lvl["id"]),
                             {"subject": self.math["id"], "hours_per_week": 2})
        self.assertEqual((r.status_code, self.error_code(r)), (409, "subject_inactive"))
        other_owner = self.make_user("o2")
        other = self.make_school("Boshqa", other_owner)
        foreign = Subject.objects.create(organization=other, name="Chet fan")
        r = self.client.post(self.url("school-curriculum-list", self.lvl["id"]),
                             {"subject": foreign.pk, "hours_per_week": 2})
        self.assertEqual(r.status_code, 400)

    def test_foreign_level_is_404(self):
        other_owner = self.make_user("o2")
        other = self.make_school("Boshqa", other_owner)
        self.login(other_owner)
        r = self.client.get(self.url("school-curriculum-list", self.lvl["id"], org=other))
        self.assertEqual(r.status_code, 404)

    def test_cannot_remove_item_with_assignments(self):
        c = self.curriculum(self.lvl, self.math)
        k = self.klass(self.year(), self.lvl)
        a = self.assign(k, self.math, self.teacher())
        r = self.client.delete(self.url("school-curriculum-detail", c["id"]))
        self.assertEqual((r.status_code, self.error_code(r)), (409, "curriculum_has_assignments"))
        self.client.delete(self.url("school-assignment-detail", a["id"]))
        self.assertEqual(self.client.delete(self.url("school-curriculum-detail", c["id"])).status_code, 204)

    def test_roles(self):
        self.as_role("tch", Role.TEACHER)
        self.assertEqual(self.client.get(self.url("school-curriculum-list", self.lvl["id"])).status_code, 200)
        r = self.client.post(self.url("school-curriculum-list", self.lvl["id"]),
                             {"subject": self.math["id"], "hours_per_week": 2})
        self.assertEqual(r.status_code, 403)


class AssignmentTests(Helpers):
    def setUp(self):
        super().setUp()
        self.y = self.year()
        self.lvl = self.level()
        self.math = self.subject()
        self.curriculum(self.lvl, self.math, 5)
        self.k = self.klass(self.y, self.lvl, "A")
        self.t1 = self.teacher("t1")

    def test_assign_change_remove(self):
        a = self.assign(self.k, self.math, self.t1)
        self.assertEqual((a["teacher_name"], a["subject_name"], a["class_name"]), ("t1", "Matematika", "5-sinf A"))
        r = self.client.post(self.url("school-class-assignments", self.k["id"]),
                             {"subject": self.math["id"], "teacher": self.teacher("t2").pk})
        self.assertEqual((r.status_code, self.error_code(r)), (409, "assignment_exists"))
        t2 = Membership.objects.get(user__username="t2").user
        u = self.url("school-assignment-detail", a["id"])
        self.assertEqual(self.client.patch(u, {"teacher": t2.pk}).json()["teacher"], t2.pk)
        self.assertEqual(self.client.delete(u).status_code, 204)
        self.assertFalse(TeachingAssignment.objects.exists())
        actions = set(AuditLog.objects.values_list("action", flat=True))
        self.assertTrue({"assignment.created", "assignment.updated", "assignment.removed"} <= actions)

    def test_subject_must_be_in_level_curriculum(self):
        phys = self.subject("Fizika")
        r = self.client.post(self.url("school-class-assignments", self.k["id"]),
                             {"subject": phys["id"], "teacher": self.t1.pk})
        self.assertEqual((r.status_code, self.error_code(r)), (409, "subject_not_in_curriculum"))
        l6 = self.level("6-sinf", 6)
        self.curriculum(l6, phys, 2)  # boshqa daraja dasturi 5-sinfga ta'sir qilmaydi
        r = self.client.post(self.url("school-class-assignments", self.k["id"]),
                             {"subject": phys["id"], "teacher": self.t1.pk})
        self.assertEqual(self.error_code(r), "subject_not_in_curriculum")

    def test_teacher_must_be_active_teaching_member_of_org(self):
        acc = self.teacher("acc", Role.ACCOUNTANT)
        stranger = self.make_user("stranger")
        other_owner = self.make_user("o2")
        self.make_school("Boshqa", other_owner)
        gone = self.teacher("gone")
        Membership.objects.filter(user=gone).update(is_active=False)
        for bad in (acc, stranger, other_owner, gone):
            r = self.client.post(self.url("school-class-assignments", self.k["id"]),
                                 {"subject": self.math["id"], "teacher": bad.pk})
            self.assertEqual(r.status_code, 400, bad.username)
        director = self.teacher("dir", Role.DIRECTOR)
        self.assign(self.k, self.math, director)

    def test_change_teacher_validates(self):
        a = self.assign(self.k, self.math, self.t1)
        acc = self.teacher("acc", Role.ACCOUNTANT)
        r = self.client.patch(self.url("school-assignment-detail", a["id"]), {"teacher": acc.pk})
        self.assertEqual(r.status_code, 400)
        self.assertEqual(self.client.patch(self.url("school-assignment-detail", a["id"]), {}).status_code, 400)

    def test_class_plan(self):
        sci = self.subject("Fizika")
        self.curriculum(self.lvl, sci, 3)
        self.assign(self.k, self.math, self.t1)
        d = self.client.get(self.url("school-class-plan", self.k["id"])).json()
        self.assertEqual((d["total_hours"], d["unassigned"], len(d["items"])), (8, 1, 2))
        by = {i["subject_name"]: i for i in d["items"]}
        self.assertEqual(by["Matematika"]["teacher_name"], "t1")
        self.assertIsNone(by["Fizika"]["teacher"])

    def test_list_filters_and_teacher_load(self):
        k2 = self.klass(self.y, self.lvl, "B")
        sci = self.subject("Fizika")
        self.curriculum(self.lvl, sci, 3)
        t2 = self.teacher("t2")
        self.assign(self.k, self.math, self.t1)
        self.assign(k2, self.math, self.t1)
        self.assign(k2, sci, t2)
        g = lambda **p: self.client.get(self.url("school-assignment-list"), p).json()["count"]  # noqa: E731
        self.assertEqual((g(), g(teacher=self.t1.pk), g(subject=sci["id"]), g(school_class=self.k["id"]),
                          g(year=self.y["id"]), g(current=1)), (3, 2, 1, 1, 3, 3))
        load = {r["teacher_name"]: r for r in self.client.get(self.url("school-teacher-load")).json()}
        self.assertEqual((load["t1"]["hours_per_week"], load["t1"]["classes"], load["t1"]["subjects"]), (10, 2, 1))
        self.assertEqual(load["t2"]["hours_per_week"], 3)
        y2 = self.year("2027-2028", "2027-09-01", "2028-05-31")
        self.assertEqual(self.client.get(self.url("school-teacher-load"), {"year": y2["id"]}).json(), [])

    def test_class_delete_removes_assignments_and_isolation(self):
        a = self.assign(self.k, self.math, self.t1)
        other_owner = self.make_user("o2")
        other = self.make_school("Boshqa", other_owner)
        self.login(other_owner)
        self.assertEqual(self.client.get(self.url("school-assignment-detail", a["id"], org=other)).status_code, 404)
        self.assertEqual(self.client.get(self.url("school-class-assignments", self.k["id"], org=other)).status_code, 404)
        self.login(self.owner)
        self.assertEqual(self.client.delete(self.url("school-class-detail", self.k["id"])).status_code, 204)
        self.assertFalse(TeachingAssignment.objects.exists())

    def test_roles(self):
        a = self.assign(self.k, self.math, self.t1)
        self.as_role("tch", Role.TEACHER)
        self.assertEqual(self.client.get(self.url("school-assignment-list")).status_code, 200)
        self.assertEqual(self.client.get(self.url("school-class-plan", self.k["id"])).status_code, 200)
        self.assertEqual(self.client.delete(self.url("school-assignment-detail", a["id"])).status_code, 403)
        self.assertEqual(self.client.post(self.url("school-class-assignments", self.k["id"]),
                                          {"subject": self.math["id"], "teacher": self.t1.pk}).status_code, 403)
        self.as_role("adm", Role.ADMIN)
        self.assertEqual(self.client.delete(self.url("school-assignment-detail", a["id"])).status_code, 204)


class CurriculumConcurrencyTests(TransactionTestCase):
    def setUp(self):
        from django.contrib.auth import get_user_model

        User = get_user_model()
        self.user = User.objects.create_user("u", password="x")
        self.teacher = User.objects.create_user("t", password="x")
        self.org = Organization.objects.create(name="O", type=Organization.Type.PRIVATE_SCHOOL)
        Membership.objects.create(user=self.user, organization=self.org, role=Role.OWNER)
        Membership.objects.create(user=self.teacher, organization=self.org, role=Role.TEACHER)
        self.year = services.create_year(organization=self.org, user=self.user, data={
            "name": "Y", "start_date": date(2026, 9, 1), "end_date": date(2027, 5, 31)})
        self.level = services.create_level(organization=self.org, user=self.user, data={"name": "5", "ordinal": 5})
        self.klass = services.create_class(organization=self.org, user=self.user,
                                           data={"year": self.year, "level": self.level, "section": "A"})
        self.subject = services.create_subject(organization=self.org, user=self.user, data={"name": "Mat"})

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

    def test_same_subject_cannot_be_created_twice_in_parallel(self):
        res = self.run_parallel(lambda i: services.create_subject(organization=self.org, user=self.user,
                                                                  data={"name": "Fizika"}))
        self.assertEqual(res.count("ok"), 1, res)
        self.assertEqual(Subject.objects.filter(name="Fizika").count(), 1)

    def test_curriculum_item_and_assignment_are_unique_in_parallel(self):
        res = self.run_parallel(lambda i: services.add_curriculum_item(
            level=self.level, user=self.user, subject=self.subject, hours_per_week=3))
        self.assertEqual(res.count("ok"), 1, res)
        res = self.run_parallel(lambda i: services.assign_teacher(
            school_class=self.klass, user=self.user, subject=self.subject, teacher=self.teacher))
        self.assertEqual(res.count("ok"), 1, res)
        self.assertEqual(TeachingAssignment.objects.count(), 1)

    def test_curriculum_removal_vs_assignment_race_keeps_consistency(self):
        item = services.add_curriculum_item(level=self.level, user=self.user, subject=self.subject, hours_per_week=3)

        def work(i):
            if i % 2:
                services.delete_curriculum_item(item=item, user=self.user)
            else:
                services.assign_teacher(school_class=self.klass, user=self.user, subject=self.subject,
                                        teacher=self.teacher)

        self.run_parallel(work, n=6)
        # Dasturda fan yo'q bo'lsa, biriktirish ham bo'lmasligi kerak
        if TeachingAssignment.objects.exists():
            self.assertTrue(CurriculumItem.objects.filter(level=self.level, subject=self.subject).exists())
