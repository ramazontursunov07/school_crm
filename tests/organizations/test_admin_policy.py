"""Direktor tashkilot sozlamalarini boshqaradi va administrator huquqlarini cheklaydi."""

from apps.audit.models import AuditLog
from apps.organizations import roles
from apps.organizations.models import Branch, Membership, Organization
from apps.organizations.roles import Role

from .helpers import TenantTestCase


class Base(TenantTestCase):
    def setUp(self):
        self.owner = self.make_user("owner")
        self.org = self.make_org("A", owner=self.owner)
        self.director = self.make_user("dir")
        self.join(self.director, self.org, Role.DIRECTOR)
        self.admin = self.make_user("adm")
        self.join(self.admin, self.org, Role.ADMIN)
        self.teacher = self.make_user("tch")
        self.join(self.teacher, self.org, Role.TEACHER)
        self.policy = f"/api/v1/organizations/{self.org.pk}/admin-permissions/"
        self.detail = f"/api/v1/organizations/{self.org.pk}/"
        self.branches = f"/api/v1/organizations/{self.org.pk}/branches/"


class DirectorOrgTests(Base):
    def test_director_edits_name_and_country_but_not_type(self):
        self.login(self.director)
        r = self.client.patch(self.detail, {"name": "Yangi nom", "country": "KZ"})
        self.assertEqual(r.status_code, 200, r.content)
        r = self.client.patch(self.detail, {"type": "private_school"})
        self.assertEqual(r.status_code, 403, r.content)
        self.org.refresh_from_db()
        self.assertEqual((self.org.name, self.org.country, self.org.type), ("Yangi nom", "KZ", "learning_center"))
        self.login(self.owner)
        self.assertEqual(self.client.patch(self.detail, {"type": "private_school"}).status_code, 200)

    def test_admin_and_below_cannot_edit_organization(self):
        for u in (self.admin, self.teacher):
            self.login(u)
            self.assertEqual(self.client.patch(self.detail, {"name": "Hack"}).status_code, 403)
            self.assertEqual(self.client.get(self.policy).status_code, 403)


class AdminPolicyTests(Base):
    def test_defaults_and_delegable_list(self):
        self.login(self.director)
        d = self.client.get(self.policy).json()
        self.assertEqual(d["denied"], [])
        self.assertIn(roles.BRANCH_MANAGE, d["delegable"])
        self.assertNotIn(roles.ORG_VIEW, d["delegable"])  # o'qish minimumi olinmaydi

    def test_director_can_take_branch_manage_from_admin(self):
        self.login(self.admin)
        self.assertEqual(self.client.post(self.branches, {"name": "Yangi filial"}).status_code, 201)
        self.login(self.director)
        r = self.client.put(self.policy, {"denied": [roles.BRANCH_MANAGE]}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        self.login(self.admin)
        self.assertEqual(self.client.post(self.branches, {"name": "Yana filial"}).status_code, 403)
        self.assertEqual(self.client.get(self.branches).status_code, 200)  # ko'rish saqlanadi
        # boshqa rollarga ta'sir qilmaydi
        self.login(self.director)
        self.assertEqual(self.client.post(self.branches, {"name": "Direktor filiali"}).status_code, 201)
        log = AuditLog.objects.get(action="organization.admin_permissions_changed")
        self.assertEqual(log.metadata["denied"]["new"], [roles.BRANCH_MANAGE])

    def test_members_manage_denied_blocks_role_changes_too(self):
        self.login(self.director)
        self.client.put(self.policy, {"denied": [roles.MEMBERS_MANAGE]}, format="json")
        m = Membership.objects.get(user=self.teacher)
        self.login(self.admin)
        r = self.client.patch(f"/api/v1/organizations/{self.org.pk}/members/{m.pk}/", {"is_active": False})
        self.assertEqual(r.status_code, 403)
        m.refresh_from_db()
        self.assertTrue(m.is_active)

    def test_validation_and_isolation(self):
        self.login(self.director)
        self.assertEqual(self.client.put(self.policy, {"denied": ["org.manage"]}, format="json").status_code, 400)
        self.assertEqual(self.client.put(self.policy, {"denied": ["hack"]}, format="json").status_code, 400)
        other_owner = self.make_user("o2")
        other = self.make_org("B", owner=other_owner)
        self.login(other_owner)
        self.client.put(f"/api/v1/organizations/{other.pk}/admin-permissions/",
                        {"denied": [roles.BRANCH_MANAGE]}, format="json")
        self.org.refresh_from_db()
        self.assertEqual(self.org.admin_denied_permissions, [])  # boshqa tashkilot sozlamasi bu yerga tegmaydi
        self.assertEqual(Organization.objects.get(pk=other.pk).admin_denied_permissions, [roles.BRANCH_MANAGE])
        self.assertEqual(self.client.put(self.policy, {"denied": []}, format="json").status_code, 404)

    def test_same_value_is_not_logged_again_and_can_be_restored(self):
        self.login(self.director)
        for _ in range(2):
            self.client.put(self.policy, {"denied": [roles.BRANCH_MANAGE]}, format="json")
        self.assertEqual(AuditLog.objects.filter(action="organization.admin_permissions_changed").count(), 1)
        self.client.put(self.policy, {"denied": []}, format="json")
        self.login(self.admin)
        self.assertEqual(self.client.post(self.branches, {"name": "Qaytdi"}).status_code, 201)
        self.assertTrue(Branch.objects.filter(name="Qaytdi").exists())
