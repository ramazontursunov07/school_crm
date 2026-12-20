"""Xodimni filiallar orasida o'tkazish va tarix ro'yxati huquqlari."""

from apps.audit.models import AuditLog
from apps.organizations.models import Branch, BranchTransfer, Membership
from apps.organizations.roles import Role
from tests.organizations.helpers import TenantTestCase


class MemberTransferTests(TenantTestCase):
    def setUp(self):
        self.owner = self.make_user("owner")
        self.org = self.make_org("Nur", owner=self.owner)
        self.a = Branch.objects.get(organization=self.org)
        self.b = Branch.objects.create(organization=self.org, name="B filial")
        self.director = self.make_user("dir")
        self.m_dir = self.join(self.director, self.org, Role.DIRECTOR)
        self.director2 = self.make_user("dir2")
        self.m_dir2 = self.join(self.director2, self.org, Role.DIRECTOR)
        self.admin = self.make_user("adm")
        self.m_adm = self.join(self.admin, self.org, Role.ADMIN, branch=self.a)
        self.teacher = self.make_user("tch")
        self.m_tch = self.join(self.teacher, self.org, Role.TEACHER, branch=self.a)
        self.login(self.director)

    def go(self, member, branch=None, reason="Ish joyi o'zgardi"):
        data = {"to_branch": (branch or self.b).pk}
        if reason is not None:
            data["reason"] = reason
        from django.urls import reverse
        return self.client.post(reverse("member-transfer-branch", args=[self.org.pk, member.pk]), data)

    def test_director_moves_teacher_with_history_and_audit(self):
        r = self.go(self.m_tch)
        self.assertEqual(r.status_code, 201, r.content)
        self.m_tch.refresh_from_db()
        self.assertEqual(self.m_tch.branch_id, self.b.pk)
        t = BranchTransfer.objects.get()
        self.assertEqual((t.kind, t.target_id, t.from_branch_id, t.to_branch_id), ("member", self.m_tch.pk, self.a.pk, self.b.pk))
        self.assertTrue(AuditLog.objects.filter(action="member.branch_transferred").exists())

    def test_member_without_branch_can_be_assigned(self):
        m = self.join(self.make_user("free"), self.org, Role.TEACHER)
        self.assertEqual(self.go(m).status_code, 201)
        m.refresh_from_db()
        self.assertEqual(m.branch_id, self.b.pk)
        self.assertIsNone(BranchTransfer.objects.get().from_branch_id)

    def test_equal_or_higher_roles_cannot_be_transferred_by_director(self):
        for target in (self.m_dir2, self.m_dir):
            r = self.go(target)
            self.assertEqual(r.status_code, 403, r.content)
        self.login(self.owner)
        r = self.go(self.m_dir2)
        self.assertEqual(r.status_code, 201, r.content)

    def test_admin_accountant_teacher_cannot_transfer(self):
        acc = self.make_user("acc")
        self.join(acc, self.org, Role.ACCOUNTANT, branch=self.a)
        for user in (self.admin, acc, self.teacher):
            self.login(user)
            self.assertEqual(self.go(self.m_tch).status_code, 403)
        self.m_tch.refresh_from_db()
        self.assertEqual(self.m_tch.branch_id, self.a.pk)

    def test_reason_same_branch_and_foreign_branch(self):
        self.assertEqual(self.go(self.m_tch, reason="").status_code, 400)
        r = self.go(self.m_tch, branch=self.a)
        self.assertEqual((r.status_code, self.error_code(r)), (409, "same_branch"))
        foreign_org = self.make_org("Begona", owner=self.make_user("o2"))
        self.assertEqual(self.go(self.m_tch, branch=Branch.objects.get(organization=foreign_org)).status_code, 400)

    def test_member_of_other_organization_is_404(self):
        foreign_org = self.make_org("Begona", owner=self.make_user("o3"))
        foreign_member = Membership.objects.get(organization=foreign_org)
        self.assertEqual(self.go(foreign_member).status_code, 404)

    def test_outsider_gets_404(self):
        outsider = self.make_user("outsider")
        self.make_org("Boshqa", owner=outsider)
        self.login(outsider)
        self.assertEqual(self.go(self.m_tch).status_code, 404)
        