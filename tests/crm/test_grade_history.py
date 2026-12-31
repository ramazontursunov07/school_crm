"""CRM baholar tarixi: qo'yish, o'zgartirish, olib tashlash — hammasi saqlanadi."""

from apps.crm.models import GradeChange
from tests.crm.test_academic import Base


class GradeHistoryTests(Base):
    def hist(self, aid, **params):
        r = self.client.get(self.url("assessment-grade-history", aid), params)
        self.assertEqual(r.status_code, 200, r.content)
        return r.json()

    def test_set_change_remove_are_recorded(self):
        a = self.assessment()
        self.grades(a["id"], [{"student": self.ali.pk, "score": "50"}])
        self.grades(a["id"], [{"student": self.ali.pk, "score": "50"}])  # o'zgarmadi
        self.assertEqual(GradeChange.objects.count(), 1)
        self.grades(a["id"], [{"student": self.ali.pk, "score": "70", "comment": "yaxshi"}])
        self.grades(a["id"], [{"student": self.ali.pk, "score": None}])
        self.grades(a["id"], [{"student": self.vali.pk, "score": None}])  # baho yo'q edi — yozuv ham yo'q
        rows = self.hist(a["id"], student=self.ali.pk)
        self.assertEqual([(r["old_score"], r["new_score"]) for r in rows],
                         [("70.00", None), ("50.00", "70.00"), (None, "50.00")])
        self.assertEqual(rows[1]["new_comment"], "yaxshi")
        self.assertEqual(rows[0]["changed_by"], self.owner.pk)
        self.assertEqual(len(self.hist(a["id"])), 3)

    def test_history_survives_assessment_deletion_and_is_append_only(self):
        a = self.assessment()
        self.grades(a["id"], [{"student": self.ali.pk, "score": "10"}])
        self.grades(a["id"], [{"student": self.ali.pk, "score": None}])
        self.assertEqual(self.client.delete(self.url("assessment-detail", a["id"])).status_code, 204)
        self.assertEqual(GradeChange.objects.filter(assessment_title="Unit 1").count(), 2)
        row = GradeChange.objects.first()
        with self.assertRaises(ValueError):
            row.delete()
        row.new_score = 1
        with self.assertRaises(ValueError):
            row.save()

    def test_teacher_only_own_group_history(self):
        a = self.assessment()
        self.grades(a["id"], [{"student": self.ali.pk, "score": "10"}])
        other = self.assessment(group=self.other_group)
        self.login(self.teacher)
        self.assertEqual(len(self.hist(a["id"])), 1)
        self.assertEqual(self.client.get(self.url("assessment-grade-history", other["id"])).status_code, 404)
        