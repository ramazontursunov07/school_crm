"""Filiallar orasida o'quvchini o'tkazish (o'quv markazi): faqat egasi/direktor, sabab, tarix, audit."""

from apps.audit.models import AuditLog
from apps.crm.models import Enrollment, Student
from apps.organizations.models import Branch, BranchTransfer
from apps.organizations.roles import Role
from tests.crm.test_groups import GroupBase


class TransferBase(GroupBase):
    def setUp(self):
        super().setUp()
        self.a = Branch.objects.get(organization=self.org)
        self.b = Branch.objects.create(organization=self.org, name="B filial")
        self.c_off = Branch.objects.create(organization=self.org, name="Yopilgan", is_active=False)
        self.s = self.new_student("Ali", self.a)
        self.director = self.person("direktor", Role.DIRECTOR)

    def new_student(self, name, branch):
        self._n = getattr(self, "_n", 0) + 1
        r = self.client.post(self.url("student-list"), {"first_name": name, "phone": f"+99890111{self._n:04d}", "branch": branch.pk})
        self.assertEqual(r.status_code, 201, r.content)
        return r.json()

    def person(self, name, role, branch=None):
        user = self.make_user(name)
        self.join(user, self.org, role, branch=branch)
        return user

    def transfer(self, student, to_branch, reason="Yashash joyi o'zgardi", **extra):
        data = {"to_branch": to_branch.pk if hasattr(to_branch, "pk") else to_branch}
        if reason is not None:
            data["reason"] = reason
        data.update(extra)
        return self.client.post(self.url("student-transfer-branch", student["id"]), data)


class StudentTransferTests(TransferBase):
    def test_director_transfers_and_history_audit_are_written(self):
        self.login(self.director)
        r = self.transfer(self.s, self.b)
        self.assertEqual(r.status_code, 201, r.content)
        body = r.json()
        self.assertEqual((body["kind"], body["from_branch"], body["to_branch"]), ("student", self.a.pk, self.b.pk))
        self.assertEqual(Student.objects.get(pk=self.s["id"]).branch_id, self.b.pk)
        t = BranchTransfer.objects.get()
        self.assertEqual((t.target_id, t.reason, t.performed_by_id), (self.s["id"], "Yashash joyi o'zgardi", self.director.pk))
        log = AuditLog.objects.get(action="student.branch_transferred")
        self.assertEqual(log.metadata["to_branch"], self.b.pk)
        self.assertEqual(log.metadata["reason"], "Yashash joyi o'zgardi")

    def test_owner_can_and_transfer_back_keeps_both_records(self):
        self.assertEqual(self.transfer(self.s, self.b).status_code, 201)
        self.assertEqual(self.transfer(self.s, self.a, reason="Qaytdi").status_code, 201)
        self.assertEqual(BranchTransfer.objects.filter(target_id=self.s["id"]).count(), 2)

    def test_only_owner_and_director_may_transfer(self):
        for name, role in (("adm", Role.ADMIN), ("acc", Role.ACCOUNTANT), ("tch", Role.TEACHER)):
            for branch in (None, self.a):
                user = self.person(f"{name}{branch.pk if branch else 0}", role, branch)
                self.login(user)
                r = self.transfer(self.s, self.b)
                self.assertEqual(r.status_code, 403, (role, branch, r.content))
        self.assertEqual(Student.objects.get(pk=self.s["id"]).branch_id, self.a.pk)
        self.assertFalse(BranchTransfer.objects.exists())

    def test_reason_is_required(self):
        for reason in (None, "", "   "):
            r = self.transfer(self.s, self.b, reason=reason)
            self.assertEqual(r.status_code, 400, (reason, r.content))
        self.assertEqual(self.transfer(self.s, self.b, reason="x" * 301).status_code, 400)
        self.assertEqual(Student.objects.get(pk=self.s["id"]).branch_id, self.a.pk)

    def test_same_branch_inactive_and_foreign_branch_rejected(self):
        r = self.transfer(self.s, self.a)
        self.assertEqual((r.status_code, self.error_code(r)), (409, "same_branch"))
        self.assertEqual(self.transfer(self.s, self.c_off).status_code, 400)
        self.assertEqual(self.transfer(self.s, 999999).status_code, 400)
        other_owner = self.make_user("other_owner")
        other_org = self.make_org("Boshqa markaz", owner=other_owner)
        foreign = Branch.objects.get(organization=other_org)
        self.assertEqual(self.transfer(self.s, foreign).status_code, 400)
        self.assertFalse(BranchTransfer.objects.exists())

    def test_active_group_in_other_branch_blocks_until_left(self):
        g = self.group(self.course(), name="A-guruh", branch=self.a.pk)
        e = self.enroll(g, self.s)
        self.assertEqual(e.status_code, 201, e.content)
        r = self.transfer(self.s, self.b)
        self.assertEqual((r.status_code, self.error_code(r)), (409, "has_active_enrollments"))
        self.assertEqual(Student.objects.get(pk=self.s["id"]).branch_id, self.a.pk)
        leave = self.client.post(self.url("enrollment-leave", g["id"], e.json()["id"]), {"reason": "Filial almashdi"})
        self.assertEqual(leave.status_code, 200, leave.content)
        self.assertEqual(self.transfer(self.s, self.b).status_code, 201)
        # O'tkazish guruhdagi eski qabul tarixini yo'qotmaydi.
        self.assertEqual(Enrollment.objects.filter(student_id=self.s["id"], status="left").count(), 1)

    def test_group_without_branch_does_not_block(self):
        g = self.group(self.course(), name="Umumiy guruh")
        self.assertIsNone(g["branch"])
        self.assertEqual(self.enroll(g, self.s).status_code, 201)
        self.assertEqual(self.transfer(self.s, self.b).status_code, 201)

    def test_foreign_organization_gets_404(self):
        outsider = self.make_user("outsider")
        self.make_org("Begona", owner=outsider)
        self.login(outsider)
        r = self.transfer(self.s, self.b)
        self.assertEqual(r.status_code, 404, r.content)
        self.assertEqual(Student.objects.get(pk=self.s["id"]).branch_id, self.a.pk)

    def test_student_of_another_organization_is_404(self):
        other_owner = self.make_user("o2")
        other_org = self.make_org("Boshqa", owner=other_owner)
        foreign_student = Student.objects.create(organization=other_org, first_name="Begona")
        r = self.client.post(self.url("student-transfer-branch", foreign_student.pk), {"to_branch": self.b.pk, "reason": "x"})
        self.assertEqual(r.status_code, 404, r.content)
        foreign_student.refresh_from_db()
        self.assertIsNone(foreign_student.branch_id)


class TransferHistoryRecordTests(TransferBase):
    def test_records_are_immutable(self):
        self.assertEqual(self.transfer(self.s, self.b).status_code, 201)
        t = BranchTransfer.objects.get()
        t.reason = "o'zgartirildi"
        with self.assertRaises(ValueError):
            t.save()
        with self.assertRaises(ValueError):
            t.delete()
        with self.assertRaises(ValueError):
            BranchTransfer.objects.all().update(reason="x")
        with self.assertRaises(ValueError):
            BranchTransfer.objects.all().delete()

    def test_history_list_filters_and_is_restricted(self):
        other = self.new_student("Vali", self.a)
        self.transfer(self.s, self.b)
        self.transfer(other, self.b, reason="Boshqa sabab")
        url = self.url("branch-transfer-list")
        rows = self.client.get(url, {"kind": "student", "target": self.s["id"]}).json()["results"]
        self.assertEqual([x["target_id"] for x in rows], [self.s["id"]])
        self.assertEqual(rows[0]["from_branch_name"], self.a.name)
        self.assertEqual(len(self.client.get(url, {"branch": self.b.pk}).json()["results"]), 2)
        self.assertEqual(len(self.client.get(url, {"kind": "member"}).json()["results"]), 0)
        self.login(self.person("adm", Role.ADMIN))
        self.assertEqual(self.client.get(url).status_code, 403)
