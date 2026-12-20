"""Filialga biriktirilgan xodim (masalan A filiali administratori) faqat o'z filiali bilan ishlaydi:
a'zolar, takliflar va filiallar. Filialni o'zgartirish faqat egasi/direktorga."""

from django.urls import reverse

from apps.organizations.models import Branch, Invitation, Membership
from apps.organizations.roles import Role

from .helpers import TenantTestCase


class BranchBoundStaffTests(TenantTestCase):
    def setUp(self):
        self.owner = self.make_user("owner")
        self.org = self.make_org("Nur", owner=self.owner)
        self.a = Branch.objects.get(organization=self.org)
        self.b = Branch.objects.create(organization=self.org, name="B filial")
        self.director = self.make_user("dir")
        self.join(self.director, self.org, Role.DIRECTOR)
        self.adm_a = self.make_user("adm_a")
        self.m_adm_a = self.join(self.adm_a, self.org, Role.ADMIN, branch=self.a)
        self.adm_free = self.make_user("adm_free")
        self.m_adm_free = self.join(self.adm_free, self.org, Role.ADMIN)
        self.tch_a = self.join(self.make_user("tch_a"), self.org, Role.TEACHER, branch=self.a)
        self.tch_b = self.join(self.make_user("tch_b"), self.org, Role.TEACHER, branch=self.b)
        self.tch_free = self.join(self.make_user("tch_free"), self.org, Role.TEACHER)
        self.members_url = reverse("member-list", args=[self.org.pk])
        self.inv_url = reverse("invitation-list", args=[self.org.pk])

    def member_url(self, m):
        return reverse("member-detail", args=[self.org.pk, m.pk])

    def code(self, r):
        return (r.status_code, self.error_code(r))

    # --- a'zolar ---------------------------------------------------------------
    def test_bound_admin_sees_only_own_branch_members(self):
        self.login(self.adm_a)
        ids = {x["id"] for x in self.client.get(self.members_url).json()["results"]}
        self.assertEqual(ids, {self.m_adm_a.pk, self.tch_a.pk})

    def test_unbound_staff_and_owner_still_see_everyone(self):
        total = Membership.objects.filter(organization=self.org).count()
        for user in (self.owner, self.director, self.adm_free):
            self.login(user)
            self.assertEqual(self.client.get(self.members_url).json()["count"], total)

    def test_bound_admin_cannot_touch_other_branch_or_orgwide_member(self):
        self.login(self.adm_a)
        for target in (self.tch_b, self.tch_free):
            r = self.client.patch(self.member_url(target), {"is_active": False})
            self.assertEqual(r.status_code, 404, (target.pk, r.content))
            self.assertTrue(Membership.objects.get(pk=target.pk).is_active)

    def test_bound_admin_manages_own_branch_member_but_cannot_move_it(self):
        self.login(self.adm_a)
        self.assertEqual(self.client.patch(self.member_url(self.tch_a), {"role": "accountant"}).status_code, 200)
        for branch in (self.b.pk, None):
            r = self.client.patch(self.member_url(self.tch_a), {"branch": branch}, format="json")
            self.assertEqual(self.code(r), (403, "branch_forbidden"), branch)
        self.assertEqual(Membership.objects.get(pk=self.tch_a.pk).branch_id, self.a.pk)

    def test_changing_branch_through_patch_needs_transfer_permission(self):
        # filialga biriktirilmagan administrator ham filialni o'zgartira olmaydi
        self.login(self.adm_free)
        r = self.client.patch(self.member_url(self.tch_free), {"branch": self.b.pk})
        self.assertEqual(self.code(r), (403, "branch_forbidden"))
        self.assertIsNone(Membership.objects.get(pk=self.tch_free.pk).branch_id)
        # lekin boshqa maydonlar (rol, faollik) avvalgidek ishlaydi
        self.assertEqual(self.client.patch(self.member_url(self.tch_free), {"is_active": False}).status_code, 200)
        # egasi va direktor ishlaydi
        for user in (self.owner, self.director):
            self.login(user)
            r = self.client.patch(self.member_url(self.tch_free), {"branch": self.b.pk})
            self.assertEqual(r.status_code, 200, r.content)
            self.assertEqual(self.client.patch(self.member_url(self.tch_free), {"branch": None}, format="json").status_code, 200)

    # --- takliflar -------------------------------------------------------------
    def test_bound_admin_invites_only_into_own_branch(self):
        self.login(self.adm_a)
        r = self.client.post(self.inv_url, {"role": "teacher", "email": "x@example.com", "branch": self.b.pk})
        self.assertEqual(self.code(r), (403, "branch_forbidden"))
        r = self.client.post(self.inv_url, {"role": "accountant", "email": "y@example.com"})
        self.assertEqual(r.status_code, 201, r.content)
        # filial ko'rsatilmasa butun tashkilotga emas, o'z filialiga qo'yiladi
        self.assertEqual(Invitation.objects.get(pk=r.json()["id"]).branch_id, self.a.pk)
        r = self.client.post(self.inv_url, {"role": "teacher", "email": "z@example.com", "branch": self.a.pk})
        self.assertEqual(r.status_code, 201, r.content)

    def test_owner_can_still_invite_orgwide_or_any_branch(self):
        self.login(self.owner)
        r = self.client.post(self.inv_url, {"role": "accountant", "email": "w@example.com"})
        self.assertEqual(r.status_code, 201, r.content)
        self.assertIsNone(Invitation.objects.get(pk=r.json()["id"]).branch_id)
        r = self.client.post(self.inv_url, {"role": "teacher", "email": "v@example.com", "branch": self.b.pk})
        self.assertEqual(r.status_code, 201, r.content)

    def test_bound_admin_lists_and_revokes_only_own_branch_invitations(self):
        self.login(self.owner)
        inv_b = self.client.post(self.inv_url, {"role": "teacher", "email": "b@example.com", "branch": self.b.pk}).json()
        inv_a = self.client.post(self.inv_url, {"role": "teacher", "email": "a@example.com", "branch": self.a.pk}).json()
        inv_all = self.client.post(self.inv_url, {"role": "teacher", "email": "all@example.com"}).json()
        self.login(self.adm_a)
        listed = {x["id"] for x in self.client.get(self.inv_url).json()["results"]}
        self.assertEqual(listed, {inv_a["id"]})
        for inv in (inv_b, inv_all):
            r = self.client.delete(reverse("invitation-detail", args=[self.org.pk, inv["id"]]))
            self.assertEqual(r.status_code, 404, r.content)
        r = self.client.delete(reverse("invitation-detail", args=[self.org.pk, inv_a["id"]]))
        self.assertEqual(r.status_code, 204, r.content)

    # --- filiallar -------------------------------------------------------------
    def test_bound_admin_cannot_create_or_edit_other_branches(self):
        self.login(self.adm_a)
        r = self.client.post(reverse("branch-list", args=[self.org.pk]), {"name": "C filial"})
        self.assertEqual(self.code(r), (403, "branch_forbidden"))
        self.assertFalse(Branch.objects.filter(name="C filial").exists())
        r = self.client.patch(reverse("branch-detail", args=[self.org.pk, self.b.pk]), {"is_active": False})
        self.assertEqual(self.code(r), (403, "branch_forbidden"))
        self.assertTrue(Branch.objects.get(pk=self.b.pk).is_active)
        r = self.client.patch(reverse("branch-detail", args=[self.org.pk, self.a.pk]), {"name": "A yangi"})
        self.assertEqual(r.status_code, 200, r.content)

    def test_unbound_admin_and_director_manage_branches(self):
        for user, name in ((self.adm_free, "C filial"), (self.director, "D filial")):
            self.login(user)
            r = self.client.post(reverse("branch-list", args=[self.org.pk]), {"name": name})
            self.assertEqual(r.status_code, 201, r.content)
            