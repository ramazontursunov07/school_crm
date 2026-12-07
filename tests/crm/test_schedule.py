import threading
from datetime import date, timedelta

from django.db import connection
from django.test import TransactionTestCase
from django.urls import reverse
from django.utils import timezone

from apps.audit.models import AuditLog
from apps.billing.models import Subscription
from apps.crm import schedule
from apps.crm.models import Attendance, Course, Enrollment, Group, Lesson, Room, ScheduleSlot, Student
from apps.organizations.models import Organization
from apps.organizations.roles import Role
from tests.organizations.helpers import TenantTestCase


def next_weekday(weekday, after=None):
    d = (after or timezone.localdate()) + timedelta(days=1)
    while d.weekday() != weekday:
        d += timedelta(days=1)
    return d


class Base(TenantTestCase):
    def setUp(self):
        self.owner = self.make_user("owner")
        self.org = self.make_org("Nur Markaz", owner=self.owner)
        self.login(self.owner)
        self.teacher = self.make_user("teacher")
        self.join(self.teacher, self.org, Role.TEACHER)
        self.course = Course.objects.create(organization=self.org, name="Ingliz", price_monthly=1)
        self.room = Room.objects.create(organization=self.org, name="101")
        self.group = self.make_group("G-1", self.teacher)

    def make_group(self, name, teacher=None, status="active"):
        return Group.objects.create(organization=self.org, course=self.course, name=name,
                                    teacher=teacher, status=status)

    def url(self, name, *args, org=None):
        return reverse(name, args=[(org or self.org).pk, *args])

    def slot(self, group=None, weekday=0, start="10:00", end="11:30", room="default", expect=201):
        room = self.room if room == "default" else room
        data = {"weekday": weekday, "start_time": start, "end_time": end}
        if room is not None:
            data["room"] = room.pk
        r = self.client.post(self.url("slot-list", (group or self.group).pk), data)
        self.assertEqual(r.status_code, expect, r.content)
        return r.json()

    def student_in(self, group, name="Ali", joined=None):
        s = Student.objects.create(organization=self.org, first_name=name)
        Enrollment.objects.create(group=group, student=s, joined_at=joined or date(2026, 1, 1))
        return s

    def lesson(self, group=None, day=None, start="10:00", end="11:00"):
        return Lesson.objects.create(group=group or self.group, date=day or timezone.localdate(),
                                     start_time=start, end_time=end)


class RoomTests(Base):
    def test_crud_unique_roles_isolation(self):
        r = self.client.post(self.url("room-list"), {"name": "202", "capacity": 12})
        self.assertEqual(r.status_code, 201)
        self.assertEqual(self.client.post(self.url("room-list"), {"name": "202"}).status_code, 409)
        self.assertEqual(self.client.post(self.url("room-list"), {"name": "X", "capacity": 0}).status_code, 400)
        self.assertEqual(self.client.patch(self.url("room-detail", r.json()["id"]), {"is_active": False}).status_code, 200)
        self.login(self.teacher)
        self.assertEqual(self.client.get(self.url("room-list")).status_code, 200)
        self.assertEqual(self.client.post(self.url("room-list"), {"name": "303"}).status_code, 403)
        o2 = self.make_user("o2")
        other = self.make_org("Boshqa", owner=o2)
        self.login(o2)
        self.assertEqual(self.client.get(self.url("room-detail", self.room.pk, org=other)).status_code, 404)


class SlotTests(Base):
    def test_create_and_validation(self):
        d = self.slot()
        self.assertEqual(d["weekday_display"], "Dushanba")
        for data in ({"weekday": 7, "start_time": "10:00", "end_time": "11:00"},
                     {"weekday": 1, "start_time": "11:00", "end_time": "10:00"},
                     {"weekday": 1, "start_time": "10:00", "end_time": "10:00"}):
            self.assertEqual(self.client.post(self.url("slot-list", self.group.pk), data).status_code, 400, data)

    def test_room_conflict(self):
        self.slot()
        other = self.make_group("G-2", self.make_user("t2"))
        r = self.client.post(self.url("slot-list", other.pk),
                             {"weekday": 0, "start_time": "11:00", "end_time": "12:00", "room": self.room.pk})
        self.assertEqual((r.status_code, self.error_code(r)), (409, "schedule_conflict"))
        self.assertIn("101", str(r.json()))
        # Oraliq chegarasida (11:30 dan boshlansa) to'qnashmaydi
        self.slot(other, start="11:30", end="12:30")

    def test_teacher_conflict_different_rooms(self):
        self.slot()
        room2 = Room.objects.create(organization=self.org, name="102")
        other = self.make_group("G-2", self.teacher)
        r = self.client.post(self.url("slot-list", other.pk),
                             {"weekday": 0, "start_time": "10:30", "end_time": "11:00", "room": room2.pk})
        self.assertEqual(r.status_code, 409)
        self.assertIn("o'qituvchi", str(r.json()))

    def test_same_group_overlap_and_other_weekday_ok(self):
        self.slot()
        r = self.client.post(self.url("slot-list", self.group.pk),
                             {"weekday": 0, "start_time": "11:00", "end_time": "12:00"})
        self.assertEqual(r.status_code, 409)
        self.slot(weekday=2)  # boshqa kun mumkin

    def test_closed_group_slots_do_not_block(self):
        self.slot()
        other = self.make_group("G-2", self.make_user("t2"))
        Group.objects.filter(pk=self.group.pk).update(status="finished")
        self.slot(other)  # tugagan guruh xonani band qilmaydi

    def test_update_checks_conflict_and_deactivate(self):
        a = self.slot()
        other = self.make_group("G-2", self.make_user("t2"))
        b = self.slot(other, weekday=1)
        r = self.client.patch(self.url("slot-detail", other.pk, b["id"]), {"weekday": 0})
        self.assertEqual(r.status_code, 409)
        self.client.patch(self.url("slot-detail", self.group.pk, a["id"]), {"is_active": False})
        self.assertEqual(self.client.patch(self.url("slot-detail", other.pk, b["id"]), {"weekday": 0}).status_code, 200)

    def test_inactive_or_foreign_room_rejected(self):
        self.room.is_active = False
        self.room.save()
        self.slot(expect=400)
        o2 = self.make_user("o2")
        other = self.make_org("Boshqa", owner=o2)
        foreign = Room.objects.create(organization=other, name="X")
        self.slot(room=foreign, expect=400)

    def test_changing_group_teacher_checks_conflicts(self):
        self.slot()
        t2 = self.make_user("t2")
        self.join(t2, self.org, Role.TEACHER)
        g2 = self.make_group("G-2", t2)
        self.slot(g2, room=None)  # shu vaqtda t2 band
        r = self.client.patch(self.url("group-detail", self.group.pk), {"teacher": t2.pk})
        self.assertEqual((r.status_code, self.error_code(r)), (409, "schedule_conflict"))
        self.assertEqual(Group.objects.get(pk=self.group.pk).teacher_id, self.teacher.pk)

    def test_teacher_cannot_manage(self):
        self.login(self.teacher)
        r = self.client.post(self.url("slot-list", self.group.pk),
                             {"weekday": 3, "start_time": "10:00", "end_time": "11:00"})
        self.assertEqual(r.status_code, 403)
        self.assertEqual(self.client.get(self.url("slot-list", self.group.pk)).status_code, 200)
        other = self.make_group("G-2", self.make_user("t2"))
        self.assertEqual(self.client.get(self.url("slot-list", other.pk)).status_code, 404)

    def test_read_only_without_subscription(self):
        Subscription.objects.filter(organization=self.org).delete()
        r = self.client.post(self.url("slot-list", self.group.pk),
                             {"weekday": 3, "start_time": "10:00", "end_time": "11:00"})
        self.assertEqual((r.status_code, self.error_code(r)), (403, "subscription_inactive"))


class LessonTests(Base):
    def test_generate_for_range_and_idempotent(self):
        self.slot(weekday=0)
        self.slot(weekday=2, start="14:00", end="15:00", room=None)
        start = next_weekday(0)
        end = start + timedelta(days=13)  # 2 hafta: 2 dushanba + 2 chorshanba
        body = {"date_from": str(start), "date_to": str(end)}
        r = self.client.post(self.url("lesson-generate", self.group.pk), body)
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual((r.json()["created"], r.json()["existing"]), (4, 0))
        r = self.client.post(self.url("lesson-generate", self.group.pk), body)
        self.assertEqual((r.json()["created"], r.json()["existing"]), (0, 4))
        self.assertEqual(Lesson.objects.count(), 4)

    def test_generate_respects_group_dates_and_limits(self):
        self.slot(weekday=0)
        start = next_weekday(0)
        Group.objects.filter(pk=self.group.pk).update(start_date=start + timedelta(days=7),
                                                      end_date=start + timedelta(days=7))
        r = self.client.post(self.url("lesson-generate", self.group.pk),
                             {"date_from": str(start), "date_to": str(start + timedelta(days=20))})
        self.assertEqual(r.json()["created"], 1)
        r = self.client.post(self.url("lesson-generate", self.group.pk),
                             {"date_from": str(start), "date_to": str(start + timedelta(days=100))})
        self.assertEqual(r.status_code, 400)
        r = self.client.post(self.url("lesson-generate", self.group.pk),
                             {"date_from": str(start), "date_to": str(start - timedelta(days=1))})
        self.assertEqual(r.status_code, 400)

    def test_generate_without_slots(self):
        r = self.client.post(self.url("lesson-generate", self.group.pk),
                             {"date_from": "2026-12-01", "date_to": "2026-12-07"})
        self.assertEqual((r.status_code, self.error_code(r)), (409, "no_slots"))

    def test_generate_reports_conflicts_without_failing(self):
        self.slot(weekday=0)
        day = next_weekday(0)
        other = self.make_group("G-2", self.make_user("t2"))
        Lesson.objects.create(group=other, date=day, start_time="10:30", end_time="11:00", room=self.room)
        r = self.client.post(self.url("lesson-generate", self.group.pk),
                             {"date_from": str(day), "date_to": str(day + timedelta(days=7))})
        d = r.json()
        self.assertEqual((d["created"], len(d["conflicts"])), (1, 1))
        self.assertEqual(d["conflicts"][0]["date"], str(day))

    def test_one_off_lesson_conflicts_and_cancelled_free_the_slot(self):
        day = next_weekday(1)
        body = {"group": self.group.pk, "date": str(day), "start_time": "09:00", "end_time": "10:00",
                "room": self.room.pk}
        r = self.client.post(self.url("lesson-list"), body)
        self.assertEqual(r.status_code, 201, r.content)
        other = self.make_group("G-2", self.make_user("t2"))
        clash = dict(body, group=other.pk, start_time="09:30")
        self.assertEqual(self.client.post(self.url("lesson-list"), clash).status_code, 409)
        self.client.post(self.url("lesson-cancel", r.json()["id"]), {"reason": "Bayram"})
        self.assertEqual(self.client.post(self.url("lesson-list"), clash).status_code, 201)

    def test_reschedule_and_state_rules(self):
        day = next_weekday(1)
        lesson = self.lesson(day=day)
        u = self.url("lesson-detail", lesson.pk)
        r = self.client.patch(u, {"date": str(day + timedelta(days=1)), "topic": "Kirish"})
        self.assertEqual((r.status_code, r.json()["topic"]), (200, "Kirish"))
        self.client.post(self.url("lesson-cancel", lesson.pk), {})
        self.assertEqual(self.client.patch(u, {"topic": "x"}).status_code, 409)
        self.assertEqual(self.client.post(self.url("lesson-cancel", lesson.pk), {}).status_code, 409)

    def test_list_filters_scoping_and_range(self):
        day = timezone.localdate()
        mine = self.lesson(day=day)
        other = self.make_group("G-2", self.make_user("t2"))
        self.lesson(group=other, day=day, start="12:00", end="13:00")
        r = self.client.get(self.url("lesson-list"), {"from": str(day), "to": str(day)}).json()
        self.assertEqual(r["count"], 2)
        self.assertEqual(self.client.get(self.url("lesson-list"), {"group": other.pk}).json()["count"], 1)
        self.assertEqual(self.client.get(self.url("lesson-list"), {"from": "2026-01-01", "to": "2026-12-31"}).status_code, 400)
        self.assertEqual(self.client.get(self.url("lesson-list"), {"from": "bad"}).status_code, 400)
        self.login(self.teacher)
        r = self.client.get(self.url("lesson-list")).json()
        self.assertEqual([x["id"] for x in r["results"]], [mine.pk])
        self.assertEqual(self.client.get(self.url("lesson-detail", Lesson.objects.exclude(pk=mine.pk).first().pk)).status_code, 404)

    def test_isolation(self):
        lesson = self.lesson()
        o2 = self.make_user("o2")
        other = self.make_org("Boshqa", owner=o2)
        self.login(o2)
        self.assertEqual(self.client.get(self.url("lesson-detail", lesson.pk, org=other)).status_code, 404)
        self.assertEqual(self.client.get(self.url("lesson-list", org=other)).json()["count"], 0)


class AttendanceTests(Base):
    def setUp(self):
        super().setUp()
        self.today = timezone.localdate()
        self.l = self.lesson(day=self.today)
        self.ali = self.student_in(self.group, "Ali")
        self.vali = self.student_in(self.group, "Vali")
        self.url_att = self.url("lesson-attendance", self.l.pk)

    def put(self, records):
        return self.client.put(self.url_att, {"records": records})

    def test_roster_mark_and_update(self):
        r = self.client.get(self.url_att).json()
        self.assertEqual([(x["name"], x["status"]) for x in r], [("Ali", None), ("Vali", None)])
        r = self.put([{"student": self.ali.pk, "status": "present"},
                      {"student": self.vali.pk, "status": "absent", "note": "Kasal"}])
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual([(x["status"], x["note"]) for x in r.json()], [("present", ""), ("absent", "Kasal")])
        self.l.refresh_from_db()
        self.assertEqual(self.l.status, "held")
        self.put([{"student": self.vali.pk, "status": "excused"}])
        self.assertEqual(Attendance.objects.count(), 2)
        self.assertEqual(Attendance.objects.get(student=self.vali).status, "excused")
        self.assertTrue(AuditLog.objects.filter(action="attendance.marked").exists())

    def test_validation(self):
        outsider = Student.objects.create(organization=self.org, first_name="Boshqa")
        self.assertEqual(self.put([{"student": outsider.pk, "status": "present"}]).status_code, 400)
        self.assertEqual(self.put([{"student": self.ali.pk, "status": "present"},
                                   {"student": self.ali.pk, "status": "absent"}]).status_code, 400)
        self.assertEqual(self.put([{"student": self.ali.pk, "status": "yoq"}]).status_code, 400)
        self.assertEqual(self.put([]).status_code, 400)

    def test_roster_follows_enrollment_dates(self):
        late = self.student_in(self.group, "Keyin", joined=self.today + timedelta(days=5))
        left = Student.objects.create(organization=self.org, first_name="Ketgan")
        Enrollment.objects.create(group=self.group, student=left, joined_at=date(2026, 1, 1),
                                  status="left", left_at=self.today - timedelta(days=1))
        names = [x["name"] for x in self.client.get(self.url_att).json()]
        self.assertEqual(names, ["Ali", "Vali"])
        self.assertEqual(self.put([{"student": late.pk, "status": "present"}]).status_code, 400)

    def test_future_and_cancelled_lessons(self):
        future = self.lesson(day=self.today + timedelta(days=1), start="12:00", end="13:00")
        r = self.client.put(self.url("lesson-attendance", future.pk),
                            {"records": [{"student": self.ali.pk, "status": "present"}]})
        self.assertEqual((r.status_code, self.error_code(r)), (409, "lesson_in_future"))
        self.client.post(self.url("lesson-cancel", self.l.pk), {})
        r = self.put([{"student": self.ali.pk, "status": "present"}])
        self.assertEqual((r.status_code, self.error_code(r)), (409, "lesson_cancelled"))

    def test_held_lesson_cannot_be_cancelled(self):
        self.put([{"student": self.ali.pk, "status": "present"}])
        r = self.client.post(self.url("lesson-cancel", self.l.pk), {})
        self.assertEqual((r.status_code, self.error_code(r)), (409, "lesson_held"))

    def test_teacher_marks_own_lesson_within_window_only(self):
        self.login(self.teacher)
        self.assertEqual(self.put([{"student": self.ali.pk, "status": "present"}]).status_code, 200)
        old = self.lesson(day=self.today - timedelta(days=schedule.TEACHER_EDIT_WINDOW_DAYS + 1),
                          start="15:00", end="16:00")
        r = self.client.put(self.url("lesson-attendance", old.pk),
                            {"records": [{"student": self.ali.pk, "status": "present"}]})
        self.assertEqual((r.status_code, self.error_code(r)), (409, "edit_window_closed"))
        self.login(self.owner)  # boshqaruvchi cheklovsiz
        r = self.client.put(self.url("lesson-attendance", old.pk),
                            {"records": [{"student": self.ali.pk, "status": "present"}]})
        self.assertEqual(r.status_code, 200)

    def test_teacher_cannot_mark_foreign_lesson_and_accountant_cannot_mark(self):
        other = self.make_group("G-2", self.make_user("t2"))
        foreign = self.lesson(group=other, day=self.today, start="12:00", end="13:00")
        self.login(self.teacher)
        self.assertEqual(self.client.get(self.url("lesson-attendance", foreign.pk)).status_code, 404)
        acc = self.make_user("acc")
        self.join(acc, self.org, Role.ACCOUNTANT)
        self.login(acc)
        self.assertEqual(self.client.get(self.url_att).status_code, 200)
        self.assertEqual(self.put([{"student": self.ali.pk, "status": "present"}]).status_code, 403)

    def test_group_summary(self):
        plan = [("present", "absent"), ("late", "excused"), ("absent", "present")]
        for i, (a, v) in enumerate(plan):
            lesson = self.l if i == 0 else self.lesson(
                day=self.today - timedelta(days=i), start=f"1{i}:00", end=f"1{i}:30")
            r = self.client.put(self.url("lesson-attendance", lesson.pk),
                                {"records": [{"student": self.ali.pk, "status": a},
                                             {"student": self.vali.pk, "status": v}]})
            self.assertEqual(r.status_code, 200, r.content)
        d = self.client.get(self.url("group-attendance-summary", self.group.pk)).json()
        self.assertEqual(d["lessons_held"], 3)
        by = {x["name"]: x for x in d["students"]}
        self.assertEqual((by["Ali"]["present"], by["Ali"]["late"], by["Ali"]["absent"], by["Ali"]["rate"]),
                         (1, 1, 1, 66.7))
        self.assertEqual((by["Vali"]["excused"], by["Vali"]["rate"]), (1, 50.0))
        self.assertEqual(d["totals"]["present"] + d["totals"]["absent"], 4)

    def test_cancelled_lessons_excluded_from_summary(self):
        self.put([{"student": self.ali.pk, "status": "absent"}])
        Lesson.objects.filter(pk=self.l.pk).update(status="cancelled")
        d = self.client.get(self.url("group-attendance-summary", self.group.pk)).json()
        self.assertIsNone(d["totals"]["rate"])
        self.assertEqual(d["students"], [])

    def test_student_summary_and_teacher_scope(self):
        self.put([{"student": self.ali.pk, "status": "present"}])
        d = self.client.get(self.url("student-attendance-summary", self.ali.pk)).json()
        self.assertEqual((d["totals"]["present"], d["totals"]["rate"]), (1, 100.0))
        self.assertEqual(self.client.get(self.url("student-attendance-summary", 999999)).status_code, 404)
        stranger = Student.objects.create(organization=self.org, first_name="Begona")
        self.login(self.teacher)
        self.assertEqual(self.client.get(self.url("student-attendance-summary", self.ali.pk)).status_code, 200)
        self.assertEqual(self.client.get(self.url("student-attendance-summary", stranger.pk)).status_code, 404)

    def test_private_school_blocked(self):
        Organization.objects.filter(pk=self.org.pk).update(type="private_school")
        self.assertEqual(self.client.get(self.url("lesson-list")).status_code, 403)


class ConcurrentSlotTests(TransactionTestCase):
    def test_parallel_slot_creation_cannot_double_book_room(self):
        from django.contrib.auth import get_user_model

        user = get_user_model().objects.create_user("u", password="x")
        org = Organization.objects.create(name="O", type=Organization.Type.LEARNING_CENTER)
        course = Course.objects.create(organization=org, name="C", price_monthly=1)
        room = Room.objects.create(organization=org, name="R")
        groups = [Group.objects.create(organization=org, course=course, name=f"G{i}", status="active")
                  for i in range(5)]
        results = []

        def worker(group):
            try:
                from datetime import time

                schedule.create_slot(group=group, user=user, data={
                    "weekday": 0, "start_time": time(10, 0), "end_time": time(11, 0), "room": room})
                results.append("ok")
            except Exception as e:  # noqa: BLE001
                results.append(type(e).__name__)
            finally:
                connection.close()

        threads = [threading.Thread(target=worker, args=(g,)) for g in groups]
        [t.start() for t in threads]
        [t.join() for t in threads]
        self.assertEqual(results.count("ok"), 1, results)
        self.assertEqual(ScheduleSlot.objects.count(), 1)
