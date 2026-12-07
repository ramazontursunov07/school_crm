import threading
from datetime import timedelta

from django.db import connection
from django.test import TransactionTestCase
from django.urls import reverse
from django.utils import timezone

from apps.billing.models import Plan, Subscription
from apps.crm import services
from apps.crm.models import Course, Enrollment, Group, Student
from apps.organizations.models import Branch, Organization
from apps.organizations.roles import Role
from tests.organizations.helpers import TenantTestCase


class GroupBase(TenantTestCase):
    def setUp(self):
        self.owner = self.make_user("owner")
        self.org = self.make_org("Nur Markaz", owner=self.owner)
        self.login(self.owner)
        self.teacher = self.make_user("teacher", first_name="Aziz", last_name="Karimov")
        self.join(self.teacher, self.org, Role.TEACHER)

    def url(self, name, *args, org=None):
        return reverse(name, args=[(org or self.org).pk, *args])

    def course(self, name="Ingliz tili", price="300000", **extra):
        r = self.client.post(self.url("course-list"), dict({"name": name, "price_monthly": price}, **extra))
        self.assertEqual(r.status_code, 201, r.content)
        return r.json()

    def group(self, course=None, name="G-1", **extra):
        course = course or self.course()
        data = {"name": name, "course": course["id"], "teacher": self.teacher.pk}
        data.update(extra)
        r = self.client.post(self.url("group-list"), data)
        self.assertEqual(r.status_code, 201, r.content)
        return r.json()

    def student(self, name="Ali", phone="+998901112233"):
        r = self.client.post(self.url("student-list"), {"first_name": name, "phone": phone})
        self.assertEqual(r.status_code, 201, r.content)
        return r.json()

    def enroll(self, group, student, **extra):
        return self.client.post(self.url("group-enrollments", group["id"]),
                                dict({"student": student["id"]}, **extra))


class CourseTests(GroupBase):
    def test_create_update_and_unique_name(self):
        c = self.course()
        self.assertEqual(c["currency"], "UZS")
        r = self.client.post(self.url("course-list"), {"name": "INGLIZ TILI", "price_monthly": "1"})
        self.assertEqual(r.status_code, 409)
        self.assertEqual(self.client.patch(self.url("course-detail", c["id"]), {"price_monthly": "350000"}).status_code, 200)
        self.assertEqual(self.client.delete(self.url("course-detail", c["id"])).status_code, 405)

    def test_validation(self):
        for data in ({"name": "A", "price_monthly": "1"}, {"name": "Mat", "price_monthly": "-5"},
                     {"name": "Mat"}):
            self.assertEqual(self.client.post(self.url("course-list"), data).status_code, 400, data)

    def test_filters_roles_isolation(self):
        c = self.course()
        self.client.patch(self.url("course-detail", c["id"]), {"is_active": False})
        self.course(name="Matematika")
        r = self.client.get(self.url("course-list"), {"active": "1"}).json()
        self.assertEqual([x["name"] for x in r["results"]], ["Matematika"])
        self.login(self.teacher)
        self.assertEqual(self.client.get(self.url("course-list")).status_code, 200)
        self.assertEqual(self.client.post(self.url("course-list"), {"name": "XX", "price_monthly": "1"}).status_code, 403)
        o2 = self.make_user("o2")
        other = self.make_org("Boshqa", owner=o2)
        self.login(o2)
        self.assertEqual(self.client.get(self.url("course-detail", c["id"], org=other)).status_code, 404)
        self.assertEqual(self.client.get(self.url("course-list", org=other)).json()["count"], 0)


class GroupTests(GroupBase):
    def test_create_and_defaults(self):
        c = self.course(price="300000")
        g = self.group(c, capacity=10)
        self.assertEqual(g["status"], "planned")
        self.assertEqual(g["effective_price"], "300000.00")
        self.assertEqual((g["students_count"], g["free_slots"]), (0, 10))
        self.assertEqual(g["teacher_name"], "Aziz Karimov")
        g2 = self.group(c, name="G-2", price_monthly="250000", status="finished")
        self.assertEqual(g2["effective_price"], "250000.00")
        self.assertEqual(g2["status"], "planned")  # holatni mijoz belgilay olmaydi

    def test_validation_and_foreign_refs(self):
        c = self.course()
        outsider = self.make_user("outsider")
        o2 = self.make_user("o2")
        other = self.make_org("Boshqa", owner=o2)
        self.login(o2)
        foreign_course = self.client.post(self.url("course-list", org=other),
                                          {"name": "Ingliz", "price_monthly": "1"}).json()
        foreign_branch = Branch.objects.filter(organization=other).first()
        self.login(self.owner)
        base = {"name": "X-1", "course": c["id"]}
        cases = [
            dict(base, teacher=outsider.pk), dict(base, course=foreign_course["id"]),
            dict(base, branch=foreign_branch.pk), dict(base, capacity=0), dict(base, price_monthly="-1"),
            dict(base, start_date="2026-05-01", end_date="2026-04-01"), dict(base, name=" "),
        ]
        for data in cases:
            self.assertEqual(self.client.post(self.url("group-list"), data).status_code, 400, data)

    def test_inactive_course_rejected_and_unique_name(self):
        c = self.course()
        self.group(c)
        r = self.client.post(self.url("group-list"), {"name": "g-1", "course": c["id"]})
        self.assertEqual(r.status_code, 409)
        self.client.patch(self.url("course-detail", c["id"]), {"is_active": False})
        self.assertEqual(self.client.post(self.url("group-list"), {"name": "Yangi", "course": c["id"]}).status_code, 400)

    def test_course_cannot_change_and_capacity_not_below_students(self):
        c1, c2 = self.course(), self.course(name="Mat")
        g = self.group(c1, capacity=3)
        self.assertEqual(self.client.patch(self.url("group-detail", g["id"]), {"course": c2["id"]}).status_code, 400)
        for n in ("A", "B"):
            self.enroll(g, self.student(n, phone=f"+99890000000{ord(n) % 10}"))
        self.assertEqual(self.client.patch(self.url("group-detail", g["id"]), {"capacity": 1}).status_code, 400)
        self.assertEqual(self.client.patch(self.url("group-detail", g["id"]), {"capacity": 2}).status_code, 200)

    def test_filters(self):
        c1, c2 = self.course(), self.course(name="Mat")
        self.group(c1, name="Ingliz-A")
        self.group(c2, name="Mat-A")
        names = lambda **p: [x["name"] for x in self.client.get(self.url("group-list"), p).json()["results"]]
        self.assertEqual(names(course=c2["id"]), ["Mat-A"])
        self.assertEqual(names(q="ingliz"), ["Ingliz-A"])
        self.assertEqual(names(teacher=self.teacher.pk), ["Ingliz-A", "Mat-A"])

    def test_teacher_sees_only_own_groups(self):
        c = self.course()
        mine = self.group(c, name="Mening")
        other_teacher = self.make_user("t2")
        self.join(other_teacher, self.org, Role.TEACHER)
        theirs = self.group(c, name="Boshqaniki", teacher=other_teacher.pk)
        self.login(self.teacher)
        self.assertEqual([x["name"] for x in self.client.get(self.url("group-list")).json()["results"]], ["Mening"])
        self.assertEqual(self.client.get(self.url("group-detail", theirs["id"])).status_code, 404)
        self.assertEqual(self.client.get(self.url("group-enrollments", theirs["id"])).status_code, 404)
        self.assertEqual(self.client.get(self.url("group-enrollments", mine["id"])).status_code, 200)
        self.assertEqual(self.client.post(self.url("group-list"), {"name": "Y", "course": c["id"]}).status_code, 403)
        self.assertEqual(self.client.patch(self.url("group-detail", mine["id"]), {"name": "Z"}).status_code, 403)

    def test_accountant_views_all_but_cannot_manage(self):
        g = self.group()
        acc = self.make_user("acc")
        self.join(acc, self.org, Role.ACCOUNTANT)
        self.login(acc)
        self.assertEqual(self.client.get(self.url("group-detail", g["id"])).status_code, 200)
        self.assertEqual(self.client.patch(self.url("group-detail", g["id"]), {"name": "Z"}).status_code, 403)

    def test_isolation(self):
        g = self.group()
        o2 = self.make_user("o2")
        other = self.make_org("Boshqa", owner=o2)
        self.login(o2)
        self.assertEqual(self.client.get(self.url("group-detail", g["id"], org=other)).status_code, 404)
        self.assertEqual(self.client.get(self.url("group-list", org=other)).json()["count"], 0)

    def test_private_school_no_groups(self):
        Organization.objects.filter(pk=self.org.pk).update(type="private_school")
        self.assertEqual(self.client.get(self.url("group-list")).status_code, 403)


class EnrollmentTests(GroupBase):
    def test_enroll_flow_and_counts(self):
        g = self.group(capacity=5)
        s = self.student()
        r = self.enroll(g, s, price_monthly="200000")
        self.assertEqual(r.status_code, 201, r.content)
        d = r.json()
        self.assertEqual((d["status"], d["effective_price"], d["student_name"]), ("active", "200000.00", "Ali"))
        self.assertEqual(self.client.get(self.url("group-detail", g["id"])).json()["students_count"], 1)
        self.assertEqual(len(self.client.get(self.url("group-enrollments", g["id"])).json()), 1)
        self.assertEqual(len(self.client.get(self.url("student-enrollments", s["id"])).json()), 1)

    def test_duplicate_and_rejoin_after_leaving(self):
        g, s = self.group(), self.student()
        e = self.enroll(g, s).json()
        r = self.enroll(g, s)
        self.assertEqual((r.status_code, self.error_code(r)), (409, "already_enrolled"))
        r = self.client.post(self.url("enrollment-leave", g["id"], e["id"]), {"reason": "Ko'chib ketdi"})
        self.assertEqual((r.status_code, r.json()["status"]), (200, "left"))
        self.assertEqual(self.client.post(self.url("enrollment-leave", g["id"], e["id"]), {}).status_code, 409)
        self.assertEqual(self.enroll(g, s).status_code, 201)  # qayta qabul
        hist = self.client.get(self.url("student-enrollments", s["id"])).json()
        self.assertEqual(sorted(x["status"] for x in hist), ["active", "left"])
        left = self.client.get(self.url("group-enrollments", g["id"]), {"status": "left"}).json()
        self.assertEqual(left[0]["left_reason"], "Ko'chib ketdi")

    def test_capacity(self):
        g = self.group(capacity=1)
        self.assertEqual(self.enroll(g, self.student("A", "+998901000001")).status_code, 201)
        r = self.enroll(g, self.student("B", "+998901000002"))
        self.assertEqual((r.status_code, self.error_code(r)), (409, "group_full"))

    def test_student_in_many_groups(self):
        s = self.student()
        c = self.course()
        self.assertEqual(self.enroll(self.group(c, name="Guruh-A"), s).status_code, 201)
        self.assertEqual(self.enroll(self.group(c, name="Guruh-B"), s).status_code, 201)

    def test_inactive_student_and_foreign_student(self):
        g, s = self.group(), self.student()
        self.client.patch(self.url("student-detail", s["id"]), {"status": "paused"})
        r = self.enroll(g, s)
        self.assertEqual((r.status_code, self.error_code(r)), (409, "student_not_active"))
        o2 = self.make_user("o2")
        other = self.make_org("Boshqa", owner=o2)
        self.login(o2)
        fs = self.client.post(self.url("student-list", org=other), {"first_name": "X"}).json()
        self.login(self.owner)
        self.assertEqual(self.enroll(g, fs).status_code, 404)

    def test_archiving_student_closes_enrollments(self):
        g, s = self.group(), self.student()
        self.enroll(g, s)
        self.client.patch(self.url("student-detail", s["id"]), {"status": "archived"})
        e = Enrollment.objects.get()
        self.assertEqual((e.status, e.left_reason), ("left", "O'quvchi arxivlandi"))

    def test_finishing_group_closes_enrollments_and_blocks_new(self):
        g, s = self.group(), self.student()
        self.enroll(g, s)
        self.assertEqual(self.client.patch(self.url("group-detail", g["id"]), {"status": "finished"}).status_code, 200)
        self.assertEqual(Enrollment.objects.get().status, "finished")
        r = self.enroll(g, self.student("B", "+998901000009"))
        self.assertEqual((r.status_code, self.error_code(r)), (409, "group_closed"))
        self.assertEqual(self.client.patch(self.url("group-detail", g["id"]), {"status": "active"}).status_code, 409)

    def test_teacher_cannot_enroll_but_sees_students(self):
        g, s = self.group(), self.student()
        self.enroll(g, s)
        self.login(self.teacher)
        self.assertEqual(len(self.client.get(self.url("group-enrollments", g["id"])).json()), 1)
        self.assertEqual(self.enroll(g, s).status_code, 403)
        self.assertEqual(self.client.get(self.url("student-list")).status_code, 403)

    def test_read_only_without_subscription(self):
        g, s = self.group(), self.student()
        Subscription.objects.filter(organization=self.org).delete()
        self.assertEqual(self.client.get(self.url("group-list")).status_code, 200)
        r = self.enroll(g, s)
        self.assertEqual((r.status_code, self.error_code(r)), (403, "subscription_inactive"))

    def test_audit(self):
        from apps.audit.models import AuditLog

        g, s = self.group(), self.student()
        e = self.enroll(g, s).json()
        self.client.post(self.url("enrollment-leave", g["id"], e["id"]), {})
        actions = set(AuditLog.objects.values_list("action", flat=True))
        self.assertTrue({"course.created", "group.created", "enrollment.created", "enrollment.left"} <= actions)


class ConcurrentEnrollTests(TransactionTestCase):
    def test_last_seat_not_oversold(self):
        from django.contrib.auth import get_user_model

        user = get_user_model().objects.create_user("u", password="x")
        org = Organization.objects.create(name="O", type=Organization.Type.LEARNING_CENTER)
        course = Course.objects.create(organization=org, name="C", price_monthly=1)
        group = Group.objects.create(organization=org, course=course, name="G", capacity=1, status="active")
        students = [Student.objects.create(organization=org, first_name=f"S{i}") for i in range(5)]
        results = []

        def worker(student):
            try:
                services.enroll_student(group=group, student=student, user=user)
                results.append("ok")
            except Exception as e:  # noqa: BLE001
                results.append(type(e).__name__)
            finally:
                connection.close()

        threads = [threading.Thread(target=worker, args=(s,)) for s in students]
        [t.start() for t in threads]
        [t.join() for t in threads]
        self.assertEqual(results.count("ok"), 1, results)
        self.assertEqual(Enrollment.objects.count(), 1)
