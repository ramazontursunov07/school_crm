"""O'quvchi filialini oddiy PATCH bilan o'zgartirib bo'lmaydi: faqat transfer-branch orqali."""

from apps.crm.models import Student
from apps.organizations.models import Branch, BranchTransfer
from apps.school.models import SchoolStudent
from tests.crm.test_groups import GroupBase
from tests.school.test_branch_isolation import BranchBase


class CrmStudentPatchTests(GroupBase):
    def test_patch_cannot_change_branch_but_other_fields_work(self):
        a = Branch.objects.get(organization=self.org)
        b = Branch.objects.create(organization=self.org, name="B filial")
        s = self.client.post(self.url("student-list"), {"first_name": "Ali", "phone": "+998901119999", "branch": a.pk}).json()
        u = self.url("student-detail", s["id"])
        self.assertEqual(self.client.patch(u, {"branch": b.pk}).status_code, 400)
        self.assertEqual(self.client.patch(u, {"branch": None}, format="json").status_code, 400)
        self.assertEqual(Student.objects.get(pk=s["id"]).branch_id, a.pk)
        # o'zgarmagan filialni qayta yuborish va boshqa maydonlar ishlaydi
        self.assertEqual(self.client.patch(u, {"branch": a.pk, "note": "ok"}).status_code, 200)
        self.assertFalse(BranchTransfer.objects.exists())
        # transfer-branch esa ishlaydi
        r = self.client.post(self.url("student-transfer-branch", s["id"]), {"to_branch": b.pk, "reason": "ko'chdi"})
        self.assertEqual(r.status_code, 201, r.content)


class SchoolStudentPatchTests(BranchBase):
    def test_patch_cannot_change_branch(self):
        s = self.student("Vali", "Yangi", self.ba)
        u = self.url("school-student-detail", s["id"])
        self.assertEqual(self.client.patch(u, {"branch": self.bb.pk}).status_code, 400)
        self.assertEqual(SchoolStudent.objects.get(pk=s["id"]).branch_id, self.ba.pk)
        self.assertEqual(self.client.patch(u, {"branch": self.ba.pk, "note": "ok"}).status_code, 200)
