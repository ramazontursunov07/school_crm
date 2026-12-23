"""Kurs–filial bog'lanishi: filialga bog'langan kursdan faqat shu filial guruhi ochiladi."""

from apps.organizations.roles import Role
from tests.crm.test_branch_isolation import BranchBase, results


class CourseBranchTests(BranchBase):
    def test_branch_course_only_for_that_branch_groups(self):
        c = self.course("A-kurs", branch=self.a.pk)
        self.assertEqual(c["branch"], self.a.pk)
        r = self.client.post(self.url("group-list"), {
            "name": "Guruh-X", "course": c["id"], "teacher": self.teacher.pk, "branch": self.b.pk})
        self.assertEqual(r.status_code, 400, r.content)
        self.assertIn("course", r.json()["error"]["details"])
        r = self.client.post(self.url("group-list"), {
            "name": "Guruh-Y", "course": c["id"], "teacher": self.teacher.pk, "branch": self.a.pk})
        self.assertEqual(r.status_code, 201, r.content)

    def test_branch_course_rejects_group_without_branch(self):
        c = self.course("A-kurs", branch=self.a.pk)
        r = self.client.post(self.url("group-list"), {"name": "Guruh-Z", "course": c["id"], "teacher": self.teacher.pk})
        self.assertEqual(r.status_code, 400, r.content)

    def test_group_branch_change_checked_against_course(self):
        c = self.course("A-kurs", branch=self.a.pk)
        g = self.group(c, name="Guruh-Q", branch=self.a.pk)
        r = self.client.patch(self.url("group-detail", g["id"]), {"branch": self.b.pk})
        self.assertEqual(r.status_code, 400, r.content)

    def test_cannot_bind_course_with_other_branch_groups(self):
        r = self.client.patch(self.url("course-detail", self.course_["id"]), {"branch": self.a.pk})
        self.assertEqual(r.status_code, 400, r.content)
        self.assertIn("branch", r.json()["error"]["details"])

    def test_global_course_unchanged(self):
        self.assertIsNone(self.course_["branch"])

    def test_restricted_user_sees_own_and_global_courses(self):
        ca = self.course("A-kurs", branch=self.a.pk)
        cb = self.course("B-kurs", branch=self.b.pk)
        self.as_(self.adm)
        ids = {c["id"] for c in results(self.client.get(self.url("course-list")))}
        self.assertIn(ca["id"], ids)
        self.assertIn(self.course_["id"], ids)
        self.assertNotIn(cb["id"], ids)
        self.assertEqual(self.client.get(self.url("course-detail", cb["id"])).status_code, 404)

    def test_restricted_user_create_defaults_to_own_branch_and_cannot_use_other(self):
        self.as_(self.adm)
        r = self.client.post(self.url("course-list"), {"name": "Yangi", "price_monthly": "1000"})
        self.assertEqual(r.status_code, 201, r.content)
        self.assertEqual(r.json()["branch"], self.a.pk)
        r = self.client.post(self.url("course-list"), {"name": "Boshqa", "price_monthly": "1000", "branch": self.b.pk})
        self.assertEqual(r.status_code, 403, r.content)

    def test_restricted_user_cannot_edit_global_course(self):
        self.as_(self.adm)
        r = self.client.patch(self.url("course-detail", self.course_["id"]), {"price_monthly": "5"})
        self.assertEqual(r.status_code, 403, r.content)
        self.assertEqual(r.json()["error"]["code"], "branch_forbidden")

    def test_other_org_branch_rejected(self):
        from apps.organizations.models import Branch
        from apps.organizations.models import Organization
        other = Organization.objects.exclude(pk=self.org.pk).first()
        if other is None:
            return
        ob = Branch.objects.filter(organization=other).first() or Branch.objects.create(organization=other, name="x")
        r = self.client.post(self.url("course-list"), {"name": "Q", "price_monthly": "1", "branch": ob.pk})
        self.assertEqual(r.status_code, 400, r.content)
