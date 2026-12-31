"""Maktab baholari tarixi."""

from apps.school.models import SchoolGradeChange
from tests.school.test_journal import JB


class SchoolGradeHistoryTests(JB):
    def hist(self, **params):
        r = self.client.get(self.url("school-grade-history"), params)
        self.assertEqual(r.status_code, 200, r.content)
        return r.json()

    def test_add_update_delete_recorded(self):
        g = self.grade(self.s1, self.as_a_math, 5)
        u = self.url("school-grade-detail", g["id"])
        self.assertEqual(self.client.patch(u, {"value": 4, "comment": "xato"}, format="json").status_code, 200)
        self.assertEqual(self.client.patch(u, {"value": 4}, format="json").status_code, 200)  # o'zgarmadi
        self.assertEqual(self.client.delete(u).status_code, 204)
        rows = self.hist(student=self.s1["id"])
        self.assertEqual([(r["action"], r["old_value"], r["new_value"]) for r in rows],
                         [("deleted", "4.00", None), ("updated", "5.00", "4.00"), ("added", None, "5.00")])
        self.assertEqual(rows[1]["new_comment"], "xato")
        self.assertEqual(rows[0]["changed_by"], self.owner.pk)
        self.assertEqual(len(self.hist(assignment=self.as_a_math["id"])), 3)

    def test_append_only(self):
        self.grade(self.s1, self.as_a_math, 5)
        row = SchoolGradeChange.objects.get()
        with self.assertRaises(ValueError):
            row.delete()
        row.new_value = 1
        with self.assertRaises(ValueError):
            row.save()

    def test_teacher_sees_only_own_assignments(self):
        self.grade(self.s1, self.as_a_math, 5)
        self.as_teacher(self.t1)
        self.assertEqual(len(self.hist()), 1)
        self.as_teacher(self.t2)
        self.assertEqual(self.hist(), [])
