"""Maktab o'quvchisini filiallar orasida o'tkazish."""

from apps.audit.models import AuditLog
from apps.organizations.models import BranchTransfer
from apps.organizations.roles import Role
from apps.school.models import SchoolStudent
from tests.school.test_branch_isolation import BranchBase


class SchoolTransferTests(BranchBase):
    def go(self, student, branch, reason="Oila ko'chdi"):
        data = {"to_branch": branch.pk}
        if reason is not None:
            data["reason"] = reason
        return self.client.post(self.url("school-student-transfer-branch", student["id"]), data)

    def as_role(self, name, role, branch=None):
        user = self.make_user(name)
        self.join(user, self.org, role, branch=branch)
        self.login(user)

    def test_active_class_in_other_branch_blocks_until_student_leaves(self):
        r = self.go(self.sa, self.bb)
        self.assertEqual((r.status_code, self.error_code(r)), (409, "has_active_class"))
        self.assertEqual(SchoolStudent.objects.get(pk=self.sa["id"]).branch_id, self.ba.pk)
        r = self.client.patch(self.url("school-student-detail", self.sa["id"]), {"status": "left"})
        self.assertEqual(r.status_code, 200, r.content)
        r = self.go(self.sa, self.bb)
        self.assertEqual(r.status_code, 201, r.content)
        self.assertEqual(SchoolStudent.objects.get(pk=self.sa["id"]).branch_id, self.bb.pk)

    def test_student_without_class_is_transferred_with_history_and_audit(self):
        s = self.student("Vali", "Yangi", self.ba)
        self.as_role("direktor", Role.DIRECTOR)
        r = self.go(s, self.bb)
        self.assertEqual(r.status_code, 201, r.content)
        t = BranchTransfer.objects.get()
        self.assertEqual((t.kind, t.target_id, t.from_branch_id, t.to_branch_id), ("school_student", s["id"], self.ba.pk, self.bb.pk))
        self.assertEqual(t.target_name, SchoolStudent.objects.get(pk=s["id"]).full_name)
        self.assertTrue(AuditLog.objects.filter(action="school_student.branch_transferred").exists())

    def test_branch_staff_and_non_managers_cannot_transfer(self):
        s = self.student("Vali", "Yangi", self.ba)
        self.login(self.adm)  # A filialiga biriktirilgan administrator
        self.assertEqual(self.go(s, self.bb).status_code, 403)
        self.as_role("buxgalter", Role.ACCOUNTANT)
        self.assertEqual(self.go(s, self.bb).status_code, 403)
        self.assertFalse(BranchTransfer.objects.exists())

    def test_reason_required_and_same_branch_conflict(self):
        s = self.student("Vali", "Yangi", self.ba)
        self.assertEqual(self.go(s, self.bb, reason="  ").status_code, 400)
        r = self.go(s, self.ba)
        self.assertEqual((r.status_code, self.error_code(r)), (409, "same_branch"))
