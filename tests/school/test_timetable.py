import threading
from datetime import date, time

from django.contrib.auth import get_user_model
from django.db import connection
from django.test import TransactionTestCase

from apps.audit.models import AuditLog
from apps.organizations.models import Branch, Membership, Organization
from apps.organizations.roles import Role
from apps.school import services, timetable
from apps.school.models import BellPeriod, Classroom, SchoolClass, TimetableEntry
from tests.school.test_curriculum import Helpers

User = get_user_model()


class TT(Helpers):
    """Jadval testlari uchun tayyor: yil, daraja, 2 ta sinf, 2 ta fan, o'qituvchi, qo'ng'iroqlar."""

    def setUp(self):
        super().setUp()
        self.y = self.year()
        self.l5 = self.level()
        self.a = self.klass(self.y, self.l5, "A")
        self.b = self.klass(self.y, self.l5, "B")
        self.math = self.subject("Matematika")
        self.phys = self.subject("Fizika")
        self.curriculum(self.l5, self.math, 3)
        self.curriculum(self.l5, self.phys, 2)
        self.t1 = self.teacher("t1")
        self.t2 = self.teacher("t2")
        self.as_a_math = self.assign(self.a, self.math, self.t1)
        self.as_b_math = self.assign(self.b, self.math, self.t1)
        self.as_a_phys = self.assign(self.a, self.phys, self.t2)
        r = self.client.post(self.url("school-bell-generate"), {"first_start": "08:00", "count": 6})
        self.assertEqual(r.status_code, 201, r.content)
        self.periods = r.json()

    def room(self, name="101", expect=201, **extra):
        r = self.client.post(self.url("school-classroom-list"), {"name": name, **extra})
        self.assertEqual(r.status_code, expect, r.content)
        return r.json()

    def put(self, assignment, weekday, period_no, classroom=None, expect=201):
        data = {"assignment": assignment["id"], "weekday": weekday, "period": self.periods[period_no - 1]["id"]}
        if classroom:
            data["classroom"] = classroom["id"]
        r = self.client.post(self.url("school-timetable-list"), data)
        self.assertEqual(r.status_code, expect, r.content)
        return r.json()

    def code(self, r):
        return (r.status_code, self.error_code(r))


class ClassroomTests(TT):
    def test_crud_uniqueness_and_in_use(self):
        r101 = self.room("101", kind="classroom", capacity=30)
        self.assertEqual((r101["kind"], r101["capacity"]), ("classroom", 30))
        r = self.client.post(self.url("school-classroom-list"), {"name": "101"})
        self.assertEqual(self.code(r), (409, "classroom_exists"))
        self.assertEqual(self.client.post(self.url("school-classroom-list"), {"name": " "}).status_code, 400)
        self.assertEqual(self.client.post(self.url("school-classroom-list"),
                                          {"name": "X", "capacity": 0}).status_code, 400)
        lab = self.room("Kimyo lab", kind="lab")
        u = self.url("school-classroom-detail", lab["id"])
        self.assertFalse(self.client.patch(u, {"is_active": False}).json()["is_active"])
        r = self.client.patch(u, {"name": "101"})
        self.assertEqual(self.code(r), (409, "classroom_exists"))
        g = lambda **p: len(self.client.get(self.url("school-classroom-list"), p).json())  # noqa: E731
        self.assertEqual((g(), g(active=1)), (2, 1))
        self.put(self.as_a_math, 0, 1, classroom=r101)
        r = self.client.delete(self.url("school-classroom-detail", r101["id"]))
        self.assertEqual(self.code(r), (409, "classroom_in_use"))
        self.assertEqual(self.client.delete(u).status_code, 204)
        self.assertTrue(AuditLog.objects.filter(action="classroom.created").exists())

    def test_branch_must_belong_to_org(self):
        other_owner = self.make_user("o2")
        other = self.make_school("Boshqa", other_owner)
        foreign = Branch.objects.filter(organization=other).first()
        r = self.client.post(self.url("school-classroom-list"), {"name": "Z", "branch": foreign.pk})
        self.assertEqual(r.status_code, 400)

    def test_roles_and_isolation(self):
        rm = self.room()
        other_owner = self.make_user("o3")
        other = self.make_school("Boshqa", other_owner)
        self.login(other_owner)
        self.assertEqual(self.client.get(self.url("school-classroom-detail", rm["id"], org=other)).status_code, 404)
        self.login(self.owner)
        self.as_role("tch", Role.TEACHER)
        self.assertEqual(self.client.get(self.url("school-classroom-list")).status_code, 200)
        self.assertEqual(self.client.post(self.url("school-classroom-list"), {"name": "Q"}).status_code, 403)
        self.as_role("acc", Role.ACCOUNTANT)
        self.assertEqual(self.client.delete(self.url("school-classroom-detail", rm["id"])).status_code, 403)

    def test_learning_center_is_rejected(self):
        owner = self.make_user("lc")
        lc = self.make_org("Markaz", owner=owner)
        self.login(owner)
        r = self.client.get(self.url("school-classroom-list", org=lc))
        self.assertEqual(self.code(r), (403, "not_private_school"))


class BellTests(TT):
    def test_generate_uses_lesson_minutes_and_breaks(self):
        self.assertEqual([(p["number"], p["start_time"], p["end_time"]) for p in self.periods[:3]],
                         [(1, "08:00:00", "08:45:00"), (2, "08:55:00", "09:40:00"), (3, "09:50:00", "10:35:00")])
        r = self.client.post(self.url("school-bell-generate"), {})
        self.assertEqual(self.code(r), (409, "periods_exist"))

    def test_generate_with_long_break(self):
        BellPeriod.objects.all().delete()
        r = self.client.post(self.url("school-bell-generate"),
                             {"first_start": "08:00", "count": 3, "break_minutes": 5,
                              "long_break_after": 1, "long_break_minutes": 20})
        d = r.json()
        self.assertEqual((d[1]["start_time"], d[2]["start_time"]), ("09:05:00", "09:55:00"))

    def test_manual_validation(self):
        BellPeriod.objects.all().delete()
        c = lambda n, s, e: self.client.post(self.url("school-bell-list"),  # noqa: E731
                                             {"number": n, "start_time": s, "end_time": e})
        self.assertEqual(c(1, "08:00", "08:45").status_code, 201)
        self.assertEqual(self.code(c(1, "09:00", "09:45")), (409, "period_exists"))
        self.assertEqual(self.code(c(2, "08:30", "09:15")), (409, "period_overlap"))
        self.assertEqual(self.code(c(2, "07:00", "07:45")), (409, "period_order"))
        self.assertEqual(c(2, "09:45", "09:00").status_code, 400)
        self.assertEqual(c(13, "10:00", "10:45").status_code, 400)
        self.assertEqual(c(2, "08:55", "09:40").status_code, 201)

    def test_update_and_delete_rules(self):
        p1, p2 = self.periods[0], self.periods[1]
        u = self.url("school-bell-detail", p1["id"])
        self.assertEqual(self.client.patch(u, {"end_time": "08:40"}).json()["end_time"], "08:40:00")
        self.assertEqual(self.code(self.client.patch(u, {"end_time": "09:00"})), (409, "period_overlap"))
        self.put(self.as_a_math, 0, 1)
        self.assertEqual(self.code(self.client.delete(u)), (409, "period_in_use"))
        self.assertEqual(self.code(self.client.patch(u, {"number": 9, "start_time": "15:00",
                                                         "end_time": "15:45"})), (409, "period_in_use"))
        self.assertEqual(self.client.delete(self.url("school-bell-detail", p2["id"])).status_code, 204)


class TimetableEntryTests(TT):
    def test_add_and_serialization(self):
        rm = self.room("101")
        e = self.put(self.as_a_math, 0, 1, classroom=rm)
        self.assertEqual((e["class_name"], e["subject_name"], e["weekday_name"], e["period_number"],
                          e["start_time"], e["classroom_name"]),
                         ("5-sinf A", "Matematika", "Dushanba", 1, "08:00:00", "101"))
        self.assertEqual(e["teacher"], self.t1.pk)
        self.assertTrue(AuditLog.objects.filter(action="timetable.added").exists())

    def test_class_teacher_and_classroom_conflicts(self):
        rm = self.room("101")
        self.put(self.as_a_math, 0, 1, classroom=rm)
        # sinf bandligi: A sinfda 1-dars Dushanba
        r = self.client.post(self.url("school-timetable-list"),
                             {"assignment": self.as_a_phys["id"], "weekday": 0, "period": self.periods[0]["id"]})
        self.assertEqual(self.code(r), (409, "class_busy"))
        # o'qituvchi bandligi: t1 shu vaqtda B sinfda ham dars bera olmaydi
        r = self.client.post(self.url("school-timetable-list"),
                             {"assignment": self.as_b_math["id"], "weekday": 0, "period": self.periods[0]["id"]})
        self.assertEqual(self.code(r), (409, "teacher_busy"))
        self.assertIn("5-sinf A", r.json()["error"]["message"])
        # xona bandligi: B sinf (boshqa fan va boshqa o'qituvchi) o'sha xonani ololmaydi
        t3 = self.teacher("t3")
        b_phys = self.assign(self.b, self.phys, t3)
        r = self.client.post(self.url("school-timetable-list"),
                             {"assignment": b_phys["id"], "weekday": 0, "period": self.periods[0]["id"],
                              "classroom": rm["id"]})
        self.assertEqual(self.code(r), (409, "classroom_busy"))
        # boshqa vaqtda hammasi joiz
        self.put(b_phys, 0, 2, classroom=rm)
        self.put(self.as_b_math, 1, 1)

    def test_hours_limit_follows_curriculum(self):
        for d in range(3):
            self.put(self.as_a_math, d, 1)
        r = self.client.post(self.url("school-timetable-list"),
                             {"assignment": self.as_a_math["id"], "weekday": 3, "period": self.periods[0]["id"]})
        self.assertEqual(self.code(r), (409, "hours_exceeded"))
        # dastur soatini jadvaldagidan kam qilib bo'lmaydi
        items = self.client.get(self.url("school-curriculum-list", self.l5["id"])).json()
        item = next(i for i in items if i["subject"] == self.math["id"])
        u = self.url("school-curriculum-detail", item["id"])
        r = self.client.patch(u, {"hours_per_week": 2})
        self.assertEqual(self.code(r), (409, "hours_below_timetable"))
        self.assertEqual(self.client.patch(u, {"hours_per_week": 3}).status_code, 200)

    def test_weekday_must_fit_school_week(self):
        self.client.patch(self.url("school-settings"), {"school_week_days": 5})
        r = self.client.post(self.url("school-timetable-list"),
                             {"assignment": self.as_a_math["id"], "weekday": 5, "period": self.periods[0]["id"]})
        self.assertEqual(r.status_code, 400)
        self.assertEqual(self.client.post(self.url("school-timetable-list"), {
            "assignment": self.as_a_math["id"], "weekday": 7, "period": self.periods[0]["id"]}).status_code, 400)

    def test_inactive_class_and_inactive_or_foreign_classroom(self):
        rm = self.room("101", is_active=False)
        r = self.client.post(self.url("school-timetable-list"), {
            "assignment": self.as_a_math["id"], "weekday": 0, "period": self.periods[0]["id"],
            "classroom": rm["id"]})
        self.assertEqual(self.code(r), (409, "classroom_inactive"))
        self.client.patch(self.url("school-class-detail", self.a["id"]), {"is_active": False})
        r = self.client.post(self.url("school-timetable-list"), {
            "assignment": self.as_a_math["id"], "weekday": 0, "period": self.periods[0]["id"]})
        self.assertEqual(self.code(r), (409, "class_inactive"))

    def test_classroom_branch_must_match_class_branch(self):
        b2 = Branch.objects.create(organization=self.org, name="Ikkinchi")
        b1 = Branch.objects.filter(organization=self.org).exclude(pk=b2.pk).first()
        self.client.patch(self.url("school-class-detail", self.a["id"]), {"branch": b1.pk})
        rm = self.room("Filial2", branch=b2.pk)
        r = self.client.post(self.url("school-timetable-list"), {
            "assignment": self.as_a_math["id"], "weekday": 0, "period": self.periods[0]["id"],
            "classroom": rm["id"]})
        self.assertEqual(r.status_code, 400)

    def test_foreign_ids_are_rejected(self):
        other_owner = self.make_user("o4")
        other = self.make_school("Boshqa", other_owner)
        self.login(other_owner)
        r = self.client.post(self.url("school-bell-generate", org=other), {})
        pid = r.json()[0]["id"]
        self.login(self.owner)
        r = self.client.post(self.url("school-timetable-list"), {
            "assignment": self.as_a_math["id"], "weekday": 0, "period": pid})
        self.assertEqual(r.status_code, 400)
        r = self.client.post(self.url("school-timetable-list"), {
            "assignment": 99999, "weekday": 0, "period": self.periods[0]["id"]})
        self.assertEqual(r.status_code, 400)

    def test_move_and_delete(self):
        rm = self.room("101")
        e = self.put(self.as_a_math, 0, 1, classroom=rm)
        self.put(self.as_a_phys, 0, 2)
        u = self.url("school-timetable-detail", e["id"])
        r = self.client.patch(u, {"period": self.periods[1]["id"]})
        self.assertEqual(self.code(r), (409, "class_busy"))
        r = self.client.patch(u, {"weekday": 2, "period": self.periods[2]["id"]})
        self.assertEqual((r.status_code, r.json()["weekday"], r.json()["period_number"]), (200, 2, 3))
        self.assertEqual(self.client.patch(u, {"classroom": None}).json()["classroom"], None)
        # o'zining joyiga qaytarilsa to'qnashmaydi
        self.assertEqual(self.client.patch(u, {"weekday": 2}).status_code, 200)
        self.assertEqual(self.client.delete(u).status_code, 204)
        self.assertEqual(self.client.get(u).status_code, 404)
        self.assertTrue(AuditLog.objects.filter(action="timetable.moved").exists())

    def test_move_teacher_conflict(self):
        self.put(self.as_a_math, 0, 1)
        e = self.put(self.as_b_math, 0, 2)
        r = self.client.patch(self.url("school-timetable-detail", e["id"]), {"period": self.periods[0]["id"]})
        self.assertEqual(self.code(r), (409, "teacher_busy"))

    def test_filters(self):
        self.put(self.as_a_math, 0, 1)
        self.put(self.as_b_math, 1, 1)
        self.put(self.as_a_phys, 1, 2)
        g = lambda **p: len(self.client.get(self.url("school-timetable-list"), p).json())  # noqa: E731
        self.assertEqual((g(), g(school_class=self.a["id"]), g(teacher=self.t1.pk), g(weekday=1),
                          g(subject=self.phys["id"])), (3, 2, 2, 2, 1))

    def test_roles(self):
        self.as_role("tch", Role.TEACHER)
        self.assertEqual(self.client.get(self.url("school-timetable-list")).status_code, 200)
        r = self.client.post(self.url("school-timetable-list"), {
            "assignment": self.as_a_math["id"], "weekday": 0, "period": self.periods[0]["id"]})
        self.assertEqual(r.status_code, 403)
        self.as_role("adm", Role.ADMIN)
        self.put(self.as_a_math, 0, 1)

    def test_write_needs_active_subscription(self):
        from apps.billing.models import Subscription

        Subscription.objects.filter(organization=self.org).update(status="expired")
        r = self.client.post(self.url("school-timetable-list"), {
            "assignment": self.as_a_math["id"], "weekday": 0, "period": self.periods[0]["id"]})
        self.assertEqual(self.code(r), (403, "subscription_inactive"))
        self.assertEqual(self.client.get(self.url("school-timetable-list")).status_code, 200)


class IntegrityWithOtherStepsTests(TT):
    def test_change_teacher_conflict(self):
        self.put(self.as_a_math, 0, 1)      # t1: A, 0/1
        self.put(self.as_a_phys, 1, 1)      # t2: A, 1/1
        self.put(self.as_b_math, 1, 1)      # t1: B, 1/1
        # A matematika (0/1) ni t2 ga bersak t2 0/1 da bo'sh -> ok. Lekin B matematika (1/1) ni t2 ga bersak band.
        r = self.client.patch(self.url("school-assignment-detail", self.as_b_math["id"]), {"teacher": self.t2.pk})
        self.assertEqual(self.code(r), (409, "teacher_busy"))

    def test_remove_assignment_blocked_by_timetable(self):
        e = self.put(self.as_a_math, 0, 1)
        u = self.url("school-assignment-detail", self.as_a_math["id"])
        self.assertEqual(self.code(self.client.delete(u)), (409, "assignment_has_timetable"))
        self.client.delete(self.url("school-timetable-detail", e["id"]))
        self.assertEqual(self.client.delete(u).status_code, 204)

    def test_class_delete_removes_timetable_and_year_change_blocked(self):
        self.put(self.as_a_math, 0, 1)
        y2 = self.year("2027-2028", "2027-09-01", "2028-05-31")
        r = self.client.patch(self.url("school-class-detail", self.a["id"]), {"year": y2["id"]})
        self.assertEqual(self.code(r), (409, "class_has_timetable"))
        r = self.client.delete(self.url("school-class-detail", self.a["id"]))
        self.assertEqual(r.status_code, 204, r.content)
        self.assertFalse(TimetableEntry.objects.filter(school_class_id=self.a["id"]).exists())
        self.assertFalse(SchoolClass.objects.filter(pk=self.a["id"]).exists())


class ViewsTests(TT):
    def test_week_view(self):
        self.put(self.as_a_math, 0, 2)
        self.put(self.as_a_phys, 0, 1)
        self.put(self.as_a_math, 2, 1)
        d = self.client.get(self.url("school-timetable-week"), {"school_class": self.a["id"]}).json()
        self.assertEqual(d["year"], self.y["id"])
        self.assertEqual([x["name"] for x in d["days"]][:3], ["Dushanba", "Seshanba", "Chorshanba"])
        self.assertEqual(len(d["days"]), 6)
        self.assertEqual([e["period_number"] for e in d["days"][0]["entries"]], [1, 2])
        t = self.client.get(self.url("school-timetable-week"), {"teacher": self.t1.pk}).json()
        self.assertEqual(sum(len(x["entries"]) for x in t["days"]), 2)
        for params in ({}, {"school_class": self.a["id"], "teacher": self.t1.pk}):
            self.assertEqual(self.client.get(self.url("school-timetable-week"), params).status_code, 400)

    def test_schedule_with_holidays_and_year_bounds(self):
        self.put(self.as_a_math, 0, 1)   # dushanba
        self.put(self.as_a_phys, 2, 1)   # chorshanba
        # 2026-09-07 dushanba
        r = self.client.post(self.url("school-holiday-list"),
                             {"name": "Bayram", "kind": "holiday", "start_date": "2026-09-09",
                              "end_date": "2026-09-09"})
        self.assertEqual(r.status_code, 201)
        d = self.client.get(self.url("school-timetable-schedule"),
                            {"from": "2026-09-07", "to": "2026-09-13", "school_class": self.a["id"]}).json()
        by = {x["date"]: x for x in d}
        self.assertEqual(len(by["2026-09-07"]["lessons"]), 1)
        self.assertEqual(by["2026-09-09"]["off_reason"], "holiday")
        self.assertEqual((by["2026-09-09"]["lessons"], by["2026-09-09"]["holiday"]["name"]), ([], "Bayram"))
        self.assertNotIn("2026-09-08", by)  # dars ham, sabab ham yo'q kun chiqmaydi
        # o'quv yilidan oldingi kun
        d = self.client.get(self.url("school-timetable-schedule"),
                            {"from": "2026-08-31", "to": "2026-08-31"}).json()
        self.assertEqual(d[0]["off_reason"], "no_academic_year")
        # o'qituvchi bo'yicha
        d = self.client.get(self.url("school-timetable-schedule"),
                            {"from": "2026-09-07", "to": "2026-09-07", "teacher": self.t1.pk}).json()
        self.assertEqual(d[0]["lessons"][0]["subject_name"], "Matematika")

    def test_schedule_validation(self):
        u = self.url("school-timetable-schedule")
        self.assertEqual(self.client.get(u, {"from": "bad"}).status_code, 400)
        self.assertEqual(self.client.get(u, {"from": "2026-09-10", "to": "2026-09-01"}).status_code, 400)
        self.assertEqual(self.client.get(u, {"from": "2026-09-01", "to": "2026-12-31"}).status_code, 400)
        self.assertEqual(self.client.get(u, {"school_class": 999999}).status_code, 404)
        self.assertEqual(self.client.get(u, {"teacher": self.owner.pk}).status_code, 200)
        outsider = self.make_user("outsider")
        self.assertEqual(self.client.get(u, {"teacher": outsider.pk}).status_code, 404)

    def test_coverage(self):
        self.put(self.as_a_math, 0, 1)
        self.put(self.as_a_math, 1, 1)
        rows = {r["class_name"]: r for r in self.client.get(self.url("school-timetable-coverage")).json()}
        a, b = rows["5-sinf A"], rows["5-sinf B"]
        self.assertEqual((a["required_hours"], a["scheduled_hours"], a["missing_hours"], a["complete"]),
                         (5, 2, 3, False))
        self.assertEqual((b["required_hours"], b["scheduled_hours"], b["unassigned_hours"]), (3, 0, 2))
        self.put(self.as_a_math, 2, 1)
        self.put(self.as_a_phys, 3, 1)
        self.put(self.as_a_phys, 4, 1)
        a = self.client.get(self.url("school-timetable-coverage"), {"school_class": self.a["id"]}).json()[0]
        self.assertEqual((a["missing_hours"], a["complete"]), (0, True))
        self.assertEqual({s["subject_name"]: s["scheduled_hours"] for s in a["subjects"]},
                         {"Matematika": 3, "Fizika": 2})

    def test_empty_when_no_current_year(self):
        BellPeriod.objects.all().delete()
        TimetableEntry.objects.all().delete()
        self.assertEqual(self.client.get(self.url("school-timetable-coverage"), {"year": 99999}).json(), [])


class HolidayTests(TT):
    def test_crud_and_validation(self):
        u = self.url("school-holiday-list")
        r = self.client.post(u, {"name": "Navro'z", "start_date": "2027-03-20", "end_date": "2027-03-22"})
        self.assertEqual(r.status_code, 201)
        self.assertEqual(r.json()["kind"], "holiday")
        self.assertEqual(self.code(self.client.post(u, {"name": "navro'z", "start_date": "2027-03-20",
                                                        "end_date": "2027-03-20"})), (409, "holiday_exists"))
        self.assertEqual(self.client.post(u, {"name": "X", "start_date": "2027-03-20",
                                              "end_date": "2027-03-19"}).status_code, 400)
        self.assertEqual(self.client.post(u, {"name": " ", "start_date": "2027-03-20",
                                              "end_date": "2027-03-20"}).status_code, 400)
        h = r.json()
        d = self.url("school-holiday-detail", h["id"])
        self.assertEqual(self.client.patch(d, {"end_date": "2027-03-19"}).status_code, 400)
        self.assertEqual(self.client.patch(d, {"end_date": "2027-03-25", "kind": "break"}).json()["kind"], "break")
        self.client.post(u, {"name": "Yozgi", "kind": "break", "start_date": "2027-06-01", "end_date": "2027-08-31"})
        self.assertEqual(len(self.client.get(u, {"from": "2027-04-01"}).json()), 1)
        self.assertEqual(len(self.client.get(u, {"to": "2027-03-21"}).json()), 1)
        self.assertEqual(self.client.delete(d).status_code, 204)

    def test_roles(self):
        self.as_role("tch", Role.TEACHER)
        self.assertEqual(self.client.get(self.url("school-holiday-list")).status_code, 200)
        self.assertEqual(self.client.post(self.url("school-holiday-list"), {
            "name": "X", "start_date": "2027-03-20", "end_date": "2027-03-20"}).status_code, 403)


class TimetableConcurrencyTests(TransactionTestCase):
    def setUp(self):
        self.user = User.objects.create_user("u", password="x")
        self.t = User.objects.create_user("t", password="x")
        self.t2 = User.objects.create_user("t2", password="x")
        self.org = Organization.objects.create(name="O", type=Organization.Type.PRIVATE_SCHOOL)
        for u, role in ((self.user, Role.OWNER), (self.t, Role.TEACHER), (self.t2, Role.TEACHER)):
            Membership.objects.create(user=u, organization=self.org, role=role)
        self.year = services.create_year(organization=self.org, user=self.user, data={
            "name": "Y", "start_date": date(2026, 9, 1), "end_date": date(2027, 5, 31)})
        self.level = services.create_level(organization=self.org, user=self.user, data={"name": "5", "ordinal": 5})
        self.classes = [services.create_class(organization=self.org, user=self.user,
                                              data={"year": self.year, "level": self.level, "section": s})
                        for s in "ABCDEF"]
        self.subject = services.create_subject(organization=self.org, user=self.user, data={"name": "Mat"})
        services.add_curriculum_item(level=self.level, user=self.user, subject=self.subject, hours_per_week=5)
        self.assigns = [services.assign_teacher(school_class=c, user=self.user, subject=self.subject, teacher=self.t)
                        for c in self.classes]
        self.p1 = timetable.create_period(organization=self.org, user=self.user,
                                          data={"number": 1, "start_time": time(8), "end_time": time(8, 45)})
        self.p2 = timetable.create_period(organization=self.org, user=self.user,
                                          data={"number": 2, "start_time": time(9), "end_time": time(9, 45)})
        self.room = timetable.create_classroom(organization=self.org, user=self.user, data={"name": "101"})

    def run_parallel(self, fn, n=6):
        results = []

        def worker(i):
            try:
                fn(i)
                results.append("ok")
            except Exception as e:  # noqa: BLE001
                results.append(type(e).__name__)
            finally:
                connection.close()

        threads = [threading.Thread(target=worker, args=(i,)) for i in range(n)]
        [x.start() for x in threads]
        [x.join() for x in threads]
        return results

    def test_teacher_cannot_be_double_booked_in_parallel(self):
        res = self.run_parallel(lambda i: timetable.add_entry(
            organization=self.org, user=self.user, assignment=self.assigns[i], weekday=0, period=self.p1))
        self.assertEqual(res.count("ok"), 1, res)
        self.assertEqual(TimetableEntry.objects.filter(weekday=0, period=self.p1).count(), 1)

    def test_classroom_cannot_be_double_booked_in_parallel(self):
        # har sinfga alohida o'qituvchi beramiz, shunda faqat xona poygasi qoladi
        for i, a in enumerate(self.assigns[:4]):
            u = User.objects.create_user(f"x{i}", password="x")
            Membership.objects.create(user=u, organization=self.org, role=Role.TEACHER)
            services.change_teacher(assignment=a, user=self.user, teacher=u)
        res = self.run_parallel(lambda i: timetable.add_entry(
            organization=self.org, user=self.user, assignment=self.assigns[i], weekday=1, period=self.p2,
            classroom=self.room), n=4)
        self.assertEqual(res.count("ok"), 1, res)

    def test_hours_limit_holds_in_parallel(self):
        a = self.assigns[0]
        services.change_teacher(assignment=a, user=self.user, teacher=self.t)
        res = self.run_parallel(lambda i: timetable.add_entry(
            organization=self.org, user=self.user, assignment=a, weekday=i % 6, period=self.p1 if i < 6 else self.p2),
            n=6)
        self.assertEqual(res.count("ok"), 5, res)  # dasturda 5 soat
        res = self.run_parallel(lambda i: timetable.add_entry(
            organization=self.org, user=self.user, assignment=a, weekday=5, period=self.p2), n=3)
        self.assertEqual(TimetableEntry.objects.filter(assignment=a).count(), 5)

    def test_teacher_change_races_with_booking(self):
        a0, a1 = self.assigns[0], self.assigns[1]
        timetable.add_entry(organization=self.org, user=self.user, assignment=a0, weekday=2, period=self.p1)

        def op(i):
            if i == 0:
                services.change_teacher(assignment=a1, user=self.user, teacher=self.t2)
            else:
                timetable.add_entry(organization=self.org, user=self.user, assignment=a1, weekday=2, period=self.p1)

        self.run_parallel(op, n=2)
        # istalgan tartibda: bir vaqtda bir o'qituvchi ikki sinfda bo'lmasin
        rows = TimetableEntry.objects.filter(weekday=2, period=self.p1).select_related("assignment")
        teachers = [r.assignment.teacher_id for r in rows]
        self.assertEqual(len(teachers), len(set(teachers)), teachers)
        