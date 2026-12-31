"""Maosh: o'qituvchi almashtirilganda o'tgan hisob o'zgarmaydi; hisob-kitob tarixi saqlanadi."""

from decimal import Decimal as D

from apps.crm.models import SalarySheetChange, TuitionRefund
from tests.crm.test_salary import Base, months_ago


class TeacherSwapTests(Base):
    def swap_teacher(self):
        self.group.teacher = self.other_teacher
        self.group.save()

    def test_past_lessons_stay_with_old_teacher(self):
        self.scheme(kind="per_lesson")
        self.scheme(user=self.other_teacher, kind="per_lesson")
        for i in range(3):
            self.lesson(self.group, self.past.replace(day=5 + i))
        self.swap_teacher()
        self.lesson(self.group, self.past.replace(day=15), hour=12)  # almashtirilgandan keyin — yangisiga
        self.generate()
        self.assertEqual(self.sheet().lessons_count, 3)
        self.assertEqual(self.sheet(user=self.other_teacher).lessons_count, 1)

    def test_past_payments_stay_with_old_teacher(self):
        self.scheme(kind="percent")
        self.scheme(user=self.other_teacher, kind="percent")
        self.tuition(self.group, "1000000", self.past.replace(day=3))
        self.swap_teacher()
        self.tuition(self.group, "500000", self.past.replace(day=10))
        self.generate()
        self.assertEqual(self.sheet().income_base, D("1000000"))
        self.assertEqual(self.sheet(user=self.other_teacher).income_base, D("500000"))

    def test_lesson_marked_held_later_gets_teacher_at_that_time(self):
        lesson = self.lesson(self.group, self.past.replace(day=5), status="scheduled")
        self.assertIsNone(lesson.taught_by_id)
        lesson.status = "held"
        lesson.save()
        self.assertEqual(lesson.taught_by_id, self.teacher.pk)
        self.swap_teacher()
        lesson.refresh_from_db()
        self.assertEqual(lesson.taught_by_id, self.teacher.pk)

    def test_refund_reduces_percent_base(self):
        self.scheme(kind="percent")
        p = self.tuition(self.group, "1000000", self.past.replace(day=3))
        TuitionRefund.objects.create(organization=self.org, payment=p, amount=D("200000"),
                                     refunded_at=self.past.replace(day=20), reason="x")
        self.generate()
        s = self.sheet()
        self.assertEqual((s.income_base, s.calculated), (D("800000"), D("160000")))


class SheetHistoryTests(Base):
    def hist(self, sheet):
        r = self.client.get(self.url("salary-sheet-history", sheet.pk))
        self.assertEqual(r.status_code, 200, r.content)
        return r.json()

    def test_generate_adjust_recalculate_approve_are_recorded(self):
        self.scheme(kind="per_lesson")
        self.lesson(self.group, self.past.replace(day=5))
        self.generate()
        sheet = self.sheet()
        self.generate()  # o'zgarmadi — yozuv yo'q
        self.assertEqual([h["action"] for h in self.hist(sheet)], ["generated"])
        self.lesson(self.group, self.past.replace(day=6), hour=12)
        self.generate()
        r = self.client.patch(self.url("salary-sheet-detail", sheet.pk), {"adjustment": "1000", "adjustment_note": "bonus"})
        self.assertEqual(r.status_code, 200, r.content)
        r = self.client.post(self.url("salary-sheet-approve", sheet.pk))
        self.assertEqual(r.status_code, 200, r.content)
        rows = self.hist(sheet)
        self.assertEqual([h["action"] for h in rows], ["approved", "adjusted", "recalculated", "generated"])
        self.assertEqual([h["calculated"] for h in rows], ["100000.00", "100000.00", "100000.00", "50000.00"])
        self.assertEqual(rows[0]["total"], "101000.00")
        self.assertEqual(rows[0]["changed_by"], self.owner.pk)

    def test_history_is_append_only_and_roles(self):
        self.scheme()
        self.generate()
        sheet = self.sheet()
        row = SalarySheetChange.objects.get(sheet=sheet)
        with self.assertRaises(ValueError):
            row.delete()
        row.total = 1
        with self.assertRaises(ValueError):
            row.save()
        self.as_role("tch", "teacher")
        self.assertEqual(self.client.get(self.url("salary-sheet-history", sheet.pk)).status_code, 403)
        