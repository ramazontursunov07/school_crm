import threading
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.db import connection
from django.test import TransactionTestCase
from django.utils import timezone

from apps.audit.models import AuditLog
from apps.family.models import ParentChildLink
from apps.organizations.models import Membership, Organization
from apps.organizations.roles import Role
from apps.school import portal
from apps.school.models import SchoolAccessCode, SchoolAccountLink, SchoolStudent
from tests.school.test_homework_exams import HW, MON1

User = get_user_model()
BAD = {"code": ["Kod noto'g'ri yoki muddati o'tgan."]}


class PT(HW):
    def code(self, student=None, kind="guardian", expect=201, login=True):
        if login:
            self.login(self.owner)
        r = self.client.post(self.url("school-access", (student or self.s1)["id"]), {"kind": kind})
        self.assertEqual(r.status_code, expect, r.content)
        return r.json()

    def claim(self, user, code, expect=201):
        self.login(user)
        r = self.client.post("/api/v1/me/school/claim/", {"code": code})
        self.assertEqual(r.status_code, expect, r.content)
        return r

    def mine(self, path="", student=None, expect=200, **params):
        r = self.client.get(f"/api/v1/me/school/students/{(student or self.s1)['id']}/{path}", params)
        self.assertEqual(r.status_code, expect, r.content)
        return r

    def parent(self, name="ota"):
        u = self.make_user(name)
        self.claim(u, self.code()["code"])
        return u


class CodeTests(PT):
    def test_issue_list_and_secret_not_stored(self):
        c = self.code()
        self.assertEqual(len(c["code"]), 8)
        self.assertNotIn(c["code"], str(SchoolAccessCode.objects.values()))
        d = self.client.get(self.url("school-access", self.s1["id"])).json()
        self.assertEqual(len(d["codes"]), 1)
        self.assertNotIn("code", d["codes"][0])
        self.assertTrue(AuditLog.objects.filter(action="school_access.code_issued").exists())

    def test_limit_and_cancel(self):
        codes = [self.code() for _ in range(5)]
        r = self.client.post(self.url("school-access", self.s1["id"]), {"kind": "guardian"})
        self.assertEqual((r.status_code, self.error_code(r)), (409, "too_many_codes"))
        u = self.url("school-access-code", self.s1["id"], codes[0]["id"])
        self.assertEqual(self.client.delete(u).status_code, 204)
        self.assertEqual(self.error_code(self.client.delete(u)), "code_not_active")
        self.code()
        self.claim(self.make_user("x"), codes[0]["code"], expect=400)  # bekor qilingan

    def test_roles_foreign_and_left_student(self):
        self.as_role("t", Role.TEACHER)
        self.code(expect=403, login=False)
        self.as_role("acc", Role.ACCOUNTANT)
        self.code(expect=403, login=False)
        self.as_role("adm", Role.ADMIN)
        self.code(login=False)
        o2 = self.make_user("o2")
        org2 = self.make_school("Boshqa", o2)
        self.login(o2)
        r = self.client.post(self.url("school-access", self.s1["id"], org=org2), {"kind": "guardian"})
        self.assertEqual(r.status_code, 404)
        self.login(self.owner)
        SchoolStudent.objects.filter(pk=self.s2["id"]).update(status="left")
        self.code(self.s2, expect=400)


class ClaimTests(PT):
    def test_guardian_claim_and_reuse(self):
        p = self.make_user("ota")
        c = self.code()["code"]
        r = self.claim(p, c.lower())  # katta-kichik harf farqsiz
        d = r.json()
        self.assertEqual((d["id"], d["access"], d["class_name"], d["can_see_tuition"]),
                         (self.s1["id"], "guardian", "5-sinf A", True))
        self.claim(self.make_user("ota2"), c, expect=400)  # ishlatilgan
        self.assertTrue(AuditLog.objects.filter(action="school_access.linked").exists())

    def test_invalid_and_expired_codes_look_the_same(self):
        self.login(self.make_user("a"))
        bad = self.client.post("/api/v1/me/school/claim/", {"code": "ZZZZZZZZ"})
        self.assertEqual((bad.status_code, bad.json()["error"]["details"]), (400, BAD))
        c = self.code()
        SchoolAccessCode.objects.filter(pk=c["id"]).update(expires_at=timezone.now() - timedelta(minutes=1))
        r = self.claim(self.make_user("b"), c["code"], expect=400)
        self.assertEqual(r.json()["error"]["details"], BAD)

    def test_same_user_twice_and_many_guardians(self):
        p = self.parent()
        r = self.claim(p, self.code()["code"], expect=409)
        self.assertEqual(self.error_code(r), "already_linked")
        self.claim(self.make_user("ona"), self.code()["code"])
        self.assertEqual(SchoolAccountLink.objects.filter(student_id=self.s1["id"]).count(), 2)

    def test_only_one_student_account(self):
        c1, c2 = self.code(kind="student"), self.code(kind="student")
        self.claim(self.make_user("o1"), c1["code"])
        r = self.claim(self.make_user("o2"), c2["code"], expect=409)
        self.assertEqual(self.error_code(r), "student_account_exists")
        self.login(self.owner)
        self.code(kind="student", expect=409)

    def test_requires_login_and_portal_user_is_not_staff(self):
        self.client.force_authenticate(None)
        self.assertIn(self.client.post("/api/v1/me/school/claim/", {"code": "x"}).status_code, (401, 403))
        p = self.parent()
        self.assertEqual(self.client.get(self.url("school-student-list")).status_code, 404)  # tashkilot a'zosi emas
        self.assertEqual(self.client.post(self.url("school-access", self.s1["id"]), {"kind": "guardian"}
                                          ).status_code, 404)
        self.assertFalse(Membership.objects.filter(user=p).exists())


class PortalDataTests(PT):
    def test_my_students_only_linked(self):
        p = self.parent()
        self.claim(p, self.code(self.s3)["code"])
        self.login(p)
        rows = self.client.get("/api/v1/me/school/students/").json()
        self.assertEqual(sorted(r["id"] for r in rows), sorted([self.s1["id"], self.s3["id"]]))
        self.login(self.make_user("boshqa"))
        self.assertEqual(self.client.get("/api/v1/me/school/students/").json(), [])

    def test_other_students_are_404_everywhere(self):
        p = self.parent()
        self.login(p)
        for path in ("", "report/", "homework/", "attendance/", "schedule/", "tuition/"):
            self.mine(path, student=self.s2, expect=404)

    def test_guardian_sees_report_homework_attendance_schedule_tuition(self):
        h = self.hw()
        self.mark(self.l_math, [(self.s1, "absent"), (self.s2, "present")])
        r = self.client.post(self.url("school-contract-list"), {
            "student": self.s1["id"], "year": self.y["id"], "monthly_amount": "1000000"})
        self.assertEqual(r.status_code, 201, r.content)
        p = self.parent()
        self.login(p)
        rep = self.mine("report/").json()
        self.assertEqual(rep["class_name"], "5-sinf A")
        self.assertEqual(rep["attendance"]["absent"], 1)
        hws = self.mine("homework/").json()
        self.assertEqual([x["homework"]["id"] for x in hws], [h["id"]])
        att = self.mine("attendance/", **{"from": "2026-10-01", "to": "2026-10-31"}).json()
        self.assertEqual([(a["date"], a["status"], a["subject_name"]) for a in att], [(MON1, "absent", "Matematika")])
        sched = self.mine("schedule/", **{"from": MON1, "to": MON1}).json()
        self.assertEqual(len(sched), 1)
        tu = self.mine("tuition/").json()
        self.assertEqual((len(tu), tu[0]["summary"]["student"]), (1, self.s1["id"]))
        self.mine("attendance/", expect=200)
        self.mine("attendance/", expect=400, **{"from": "2026-10-05", "to": "2026-10-01"})
        self.mine("attendance/", expect=400, **{"from": "2020-01-01", "to": "2026-10-01"})

    def test_student_account_cannot_see_tuition(self):
        s = self.make_user("oquvchi")
        self.claim(s, self.code(kind="student")["code"])
        self.mine("report/")
        r = self.mine("tuition/", expect=403)
        self.assertEqual(self.error_code(r), "no_tuition_access")
        self.assertFalse(self.mine().json()["can_see_tuition"])

    def test_family_link_gives_parent_access(self):
        child, mother = self.make_user("bola"), self.make_user("ona")
        self.claim(child, self.code(kind="student")["code"])
        self.login(mother)
        self.assertEqual(self.client.get("/api/v1/me/school/students/").json(), [])
        link = ParentChildLink.objects.create(parent=mother, child=child)
        rows = self.client.get("/api/v1/me/school/students/").json()
        self.assertEqual([(r["id"], r["access"], r["can_see_tuition"]) for r in rows],
                         [(self.s1["id"], "family", True)])
        self.mine("tuition/")
        link.revoked_at = timezone.now()
        link.save()
        self.assertEqual(self.client.get("/api/v1/me/school/students/").json(), [])
        self.mine("report/", expect=404)

    def test_revoke_by_school_removes_access(self):
        p = self.parent()
        self.login(self.owner)
        d = self.client.get(self.url("school-access", self.s1["id"])).json()
        self.assertEqual([(x["kind"], x["user"]) for x in d["links"]], [("guardian", p.pk)])
        u = self.url("school-access-link", self.s1["id"], d["links"][0]["id"])
        self.assertEqual(self.client.delete(u).status_code, 204)
        self.assertEqual(self.client.delete(u).status_code, 404)
        self.login(p)
        self.mine("report/", expect=404)
        self.assertTrue(AuditLog.objects.filter(action="school_access.revoked").exists())
        # qayta bog'lanish mumkin
        self.claim(p, self.code()["code"])
        self.mine("report/")


class PortalConcurrencyTests(TransactionTestCase):
    def setUp(self):
        from datetime import date

        self.owner = User.objects.create_user("o", password="x")
        self.org = Organization.objects.create(name="O", type=Organization.Type.PRIVATE_SCHOOL)
        Membership.objects.create(user=self.owner, organization=self.org, role=Role.OWNER)
        self.student = SchoolStudent.objects.create(organization=self.org, first_name="A", last_name="B",
                                                    birth_date=date(2018, 1, 1), joined_on=date(2026, 9, 1))
        self.users = [User.objects.create_user(f"u{i}", password="x") for i in range(6)]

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

    def test_one_code_is_claimed_once(self):
        _, code = portal.issue_code(student=self.student, user=self.owner, kind="guardian")
        res = self.run_parallel(lambda i: portal.claim(user=self.users[i], code=code))
        self.assertEqual(res.count("ok"), 1, res)
        self.assertEqual(SchoolAccountLink.objects.count(), 1)

    def test_only_one_student_account_in_parallel(self):
        codes = [portal.issue_code(student=self.student, user=self.owner, kind="guardian")[1] for _ in range(5)]
        SchoolAccessCode.objects.update(kind="student")
        res = self.run_parallel(lambda i: portal.claim(user=self.users[i], code=codes[i]), n=5)
        self.assertEqual(res.count("ok"), 1, res)
        self.assertEqual(SchoolAccountLink.objects.filter(kind="student").count(), 1)

    def test_same_user_same_student_in_parallel(self):
        codes = [portal.issue_code(student=self.student, user=self.owner, kind="guardian")[1] for _ in range(4)]
        res = self.run_parallel(lambda i: portal.claim(user=self.users[0], code=codes[i]), n=4)
        self.assertEqual(res.count("ok"), 1, res)
