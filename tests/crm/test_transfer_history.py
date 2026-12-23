"""Guruhdan guruhga o'tkazish tarixi va davomat o'zgarishlari tarixi (CRM, 3-bosqich)."""

from datetime import timedelta

from django.utils import timezone

from apps.audit.models import AuditLog
from apps.crm.models import Attendance, AttendanceChange, Enrollment, Student
from apps.organizations.models import Branch
from apps.organizations.roles import Role
from tests.crm.test_schedule import Base


class TransferBase(Base):
    def setUp(self):
        super().setUp()
        self.g2 = self.make_group("G-2", self.teacher)
        self.ali = self.student_in(self.group, "Ali")
        self.enr = Enrollment.objects.get(student=self.ali)
        Enrollment.objects.filter(pk=self.enr.pk).update(price_monthly=250000)
        self.enr.refresh_from_db()

    def transfer(self, enrollment=None, to=None, expect=201, **extra):
        e = enrollment or self.enr
        r = self.client.post(self.url("enrollment-transfer", e.group_id, e.pk),
                             {"to_group": (to or self.g2).pk, **extra})
        self.assertEqual(r.status_code, expect, r.content)
        return r


class TransferTests(TransferBase):
    def test_transfer_closes_old_creates_new_and_keeps_history(self):
        r = self.transfer(reason="Vaqti mos kelmadi")
        new = Enrollment.objects.get(pk=r.json()["id"])
        self.enr.refresh_from_db()
        self.assertEqual((self.enr.status, self.enr.left_reason), ("left", "Vaqti mos kelmadi"))
        self.assertEqual((new.status, new.group_id, new.transferred_from_id), ("active", self.g2.pk, self.enr.pk))
        self.assertEqual(r.json()["transferred_from"], self.enr.pk)
        self.assertEqual(new.price_monthly, self.enr.price_monthly)  # chegirma saqlanadi
        rows = self.client.get(self.url("student-enrollments", self.ali.pk)).json()
        self.assertEqual({x["group"] for x in rows}, {self.group.pk, self.g2.pk})
        log = AuditLog.objects.get(action="enrollment.transferred")
        self.assertEqual((log.metadata["from_group"], log.metadata["to_group"]), (self.group.pk, self.g2.pk))

    def test_price_can_be_overridden_and_default_reason(self):
        r = self.transfer(price_monthly=None)
        self.assertIsNone(r.json()["price_monthly"])
        self.enr.refresh_from_db()
        self.assertIn("G-2", self.enr.left_reason)

    def test_attendance_and_payments_stay_with_old_group(self):
        lesson = self.lesson(day=timezone.localdate() - timedelta(days=1))
        r = self.client.put(self.url("lesson-attendance", lesson.pk),
                            {"records": [{"student": self.ali.pk, "status": "present"}]})
        self.assertEqual(r.status_code, 200, r.content)
        p = self.client.post(self.url("fin-payment-list"),
                             {"student": self.ali.pk, "group": self.group.pk, "amount": "100000"})
        self.assertEqual(p.status_code, 201, p.content)
        self.transfer()
        self.assertEqual(Attendance.objects.filter(student=self.ali, lesson=lesson).count(), 1)
        roster = self.client.get(self.url("lesson-attendance", lesson.pk)).json()
        self.assertEqual([(x["name"], x["status"]) for x in roster], [("Ali", "present")])  # o'tgan dars ro'yxati saqlanadi
        pays = self.client.get(self.url("fin-payment-list"), {"student": self.ali.pk}).json()
        self.assertEqual(pays["count"], 1)

    def test_leaving_group_keeps_attendance_and_payments(self):
        lesson = self.lesson(day=timezone.localdate() - timedelta(days=1))
        self.client.put(self.url("lesson-attendance", lesson.pk),
                        {"records": [{"student": self.ali.pk, "status": "late"}]})
        self.client.post(self.url("fin-payment-list"),
                         {"student": self.ali.pk, "group": self.group.pk, "amount": "50000"})
        r = self.client.post(self.url("enrollment-leave", self.group.pk, self.enr.pk), {"reason": "Ketdi"})
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(Attendance.objects.filter(student=self.ali).count(), 1)
        self.assertEqual(self.client.get(self.url("fin-payment-list"), {"student": self.ali.pk}).json()["count"], 1)
        self.assertEqual(Enrollment.objects.filter(student=self.ali).count(), 1)

    def test_validation_and_rollback(self):
        self.transfer(to=self.group, expect=400)
        self.make_group("G-full", self.teacher)
        full = self.make_group("G-3", self.teacher)
        full.capacity = 1
        full.save()
        other = self.student_in(full, "Vali")
        self.assertTrue(other)
        self.transfer(to=full, expect=409)
        self.enr.refresh_from_db()
        self.assertEqual(self.enr.status, "active")  # xato bo'lsa eski qabul yopilmaydi
        done = self.make_group("G-done", self.teacher, status="finished")
        self.transfer(to=done, expect=409)
        self.enr.refresh_from_db()
        self.assertEqual(self.enr.status, "active")
        self.transfer()
        self.transfer(expect=409)  # eski qabul allaqachon yopilgan

    def test_already_enrolled_in_target(self):
        Enrollment.objects.create(group=self.g2, student=self.ali, joined_at=timezone.localdate())
        self.transfer(expect=409)
        self.enr.refresh_from_db()
        self.assertEqual(self.enr.status, "active")

    def test_roles_and_foreign_org(self):
        for role in (Role.ACCOUNTANT, Role.TEACHER):
            u = self.make_user(f"x_{role.value}")
            self.join(u, self.org, role)
            self.login(u)
            self.transfer(expect=403)
        outsider = self.make_user("outsider")
        other = self.make_org("Boshqa", owner=outsider)
        self.login(outsider)
        r = self.client.post(self.url("enrollment-transfer", self.group.pk, self.enr.pk, org=other),
                             {"to_group": self.g2.pk})
        self.assertEqual(r.status_code, 404)

    def test_branch_admin_cannot_cross_branches(self):
        a = Branch.objects.get(organization=self.org)
        b = Branch.objects.create(organization=self.org, name="B")
        self.group.branch = a
        self.group.save()
        self.g2.branch = b
        self.g2.save()
        adm = self.make_user("adm")
        self.join(adm, self.org, Role.ADMIN, branch=a)
        self.login(adm)
        self.transfer(expect=404)  # B guruh ko'rinmaydi
        self.enr.refresh_from_db()
        self.assertEqual(self.enr.status, "active")


class AttendanceHistoryTests(Base):
    def setUp(self):
        super().setUp()
        self.today = timezone.localdate()
        self.l = self.lesson(day=self.today)
        self.ali = self.student_in(self.group, "Ali")
        self.vali = self.student_in(self.group, "Vali")
        self.put_url = self.url("lesson-attendance", self.l.pk)
        self.hist = self.url("lesson-attendance-history", self.l.pk)

    def put(self, records):
        r = self.client.put(self.put_url, {"records": records})
        self.assertEqual(r.status_code, 200, r.content)

    def test_history_records_first_mark_and_changes_only(self):
        self.put([{"student": self.ali.pk, "status": "present"},
                  {"student": self.vali.pk, "status": "absent", "note": "Kasal"}])
        self.assertEqual(AttendanceChange.objects.count(), 2)
        self.put([{"student": self.ali.pk, "status": "present"}])  # o'zgarmadi: tarixga yozilmaydi
        self.assertEqual(AttendanceChange.objects.count(), 2)
        self.put([{"student": self.vali.pk, "status": "excused", "note": "Hujjat bor"}])
        rows = self.client.get(self.hist, {"student": self.vali.pk}).json()
        self.assertEqual([(x["old_status"], x["new_status"]) for x in rows], [("absent", "excused"), ("", "absent")])
        self.assertEqual((rows[0]["old_note"], rows[0]["new_note"]), ("Kasal", "Hujjat bor"))
        self.assertEqual(rows[0]["changed_by"], self.owner.pk)
        self.assertEqual(len(self.client.get(self.hist).json()), 3)
        log = AuditLog.objects.filter(action="attendance.marked").order_by("-id").first()
        self.assertEqual(log.metadata["changed"], 1)

    def test_history_is_append_only(self):
        self.put([{"student": self.ali.pk, "status": "present"}])
        row = AttendanceChange.objects.get()
        row.new_note = "x"
        with self.assertRaises(ValueError):
            row.save()
        with self.assertRaises(ValueError):
            row.delete()

    def test_access_rules(self):
        self.put([{"student": self.ali.pk, "status": "present"}])
        self.login(self.teacher)
        self.assertEqual(len(self.client.get(self.hist).json()), 1)
        other = self.make_user("t2")
        self.join(other, self.org, Role.TEACHER)
        self.login(other)
        self.assertEqual(self.client.get(self.hist).status_code, 404)
        outsider = self.make_user("outsider")
        self.make_org("Boshqa", owner=outsider)
        self.login(outsider)
        self.assertEqual(self.client.get(self.hist).status_code, 404)

    def test_branch_admin_cannot_read_other_branch_history(self):
        a = Branch.objects.get(organization=self.org)
        b = Branch.objects.create(organization=self.org, name="B")
        self.group.branch = b
        self.group.save()
        self.put([{"student": self.ali.pk, "status": "present"}])
        adm = self.make_user("adm")
        self.join(adm, self.org, Role.ADMIN, branch=a)
        self.login(adm)
        self.assertEqual(self.client.get(self.hist).status_code, 404)


class TeacherConflictTests(Base):
    def test_one_teacher_cannot_be_in_two_places(self):
        g2 = self.make_group("G-2", self.teacher)
        r2 = type(self.room).objects.create(organization=self.org, name="102")
        self.slot(group=self.group, start="10:00", end="11:00")
        self.slot(group=g2, start="10:30", end="11:30", room=r2, expect=409)
        self.slot(group=g2, start="11:00", end="12:00", room=r2)  # tegib turgan vaqt to'qnashuv emas

    def test_conflict_across_branches_is_still_detected(self):
        a = Branch.objects.get(organization=self.org)
        b = Branch.objects.create(organization=self.org, name="B")
        g2 = self.make_group("G-2", self.teacher)
        self.group.branch = a
        self.group.save()
        g2.branch = b
        g2.save()
        self.slot(group=self.group, start="10:00", end="11:00", room=None)
        self.slot(group=g2, start="10:00", end="11:00", room=None, expect=409)
        