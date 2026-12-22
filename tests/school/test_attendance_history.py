"""Maktab davomati o'zgarishlari tarixi."""

from apps.audit.models import AuditLog  # noqa: F401
from apps.school.models import SchoolAttendanceChange
from tests.school.test_journal import JB


class SchoolAttendanceHistoryTests(JB):
    def hist(self, lesson=None, **params):
        r = self.client.get(self.url("school-lesson-attendance-history", (lesson or self.l_math)["id"]), params)
        return r

    def test_first_mark_and_changes_are_recorded(self):
        self.mark(self.l_math, [(self.s1, "present"), (self.s2, "absent")])
        self.assertEqual(SchoolAttendanceChange.objects.count(), 2)
        self.mark(self.l_math, [(self.s1, "present")])  # o'zgarmadi
        self.assertEqual(SchoolAttendanceChange.objects.count(), 2)
        self.mark(self.l_math, [(self.s2, "excused")])
        rows = self.hist(student=self.s2["id"]).json()
        self.assertEqual([(x["old_status"], x["new_status"]) for x in rows], [("absent", "excused"), ("", "absent")])
        self.assertEqual(rows[0]["changed_by"], self.owner.pk)
        self.assertEqual(len(self.hist().json()), 3)

    def test_default_status_is_recorded(self):
        self.mark(self.l_math, [(self.s2, "late")], default_status="present")
        by = {x["student"]: x["new_status"] for x in self.hist().json()}
        self.assertEqual(by, {self.s1["id"]: "present", self.s2["id"]: "late"})

    def test_history_is_append_only(self):
        self.mark(self.l_math, [(self.s1, "present")])
        row = SchoolAttendanceChange.objects.get()
        with self.assertRaises(ValueError):
            row.delete()
        row.new_note = "x"
        with self.assertRaises(ValueError):
            row.save()

    def test_teacher_sees_only_own_lessons(self):
        self.mark(self.l_math, [(self.s1, "present")])
        self.as_teacher(self.t1)
        self.assertEqual(len(self.hist().json()), 1)
        self.as_teacher(self.t2)
        self.assertEqual(self.hist().status_code, 404)
