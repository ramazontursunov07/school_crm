import threading
from datetime import date, time
from decimal import Decimal
from unittest import mock

from django.contrib.auth import get_user_model
from django.db import connection
from django.test import TransactionTestCase

from apps.audit.models import AuditLog
from apps.organizations.models import Membership, Organization
from apps.organizations.roles import Role
from apps.school import journal, services, timetable
from apps.school.models import (
    ClassEnrollment,
    SchoolAttendance,
    SchoolGrade,
    SchoolLesson,
    SchoolStudent,
)
from tests.school.test_timetable import TT

User = get_user_model()
TODAY = date(2026, 10, 15)  # payshanba
MON1, MON2 = "2026-10-05", "2026-10-12"


class JB(TT):
    """Jurnal testlari: sinf A (Mat dushanba 1-dars, Fizika dushanba 2-dars), o'quvchilar s1, s2; B sinfda s3."""

    def setUp(self):
        super().setUp()
        patcher = mock.patch("apps.school.journal.today", return_value=TODAY)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.put(self.as_a_math, 0, 1)
        self.put(self.as_a_phys, 0, 2)
        self.s1 = self.student("Ali", "Valiyev")
        self.s2 = self.student("Vali", "Karimov")
        self.s3 = self.student("Sami", "Rahimov")
        for s in (self.s1, self.s2):
            self.enroll(s, self.a, date="2026-09-01")
        self.enroll(self.s3, self.b, date="2026-09-01")
        r = self.client.post(self.url("school-lesson-generate"), {"from_date": MON1, "to_date": "2026-10-11"})
        self.assertEqual(r.status_code, 201, r.content)
        self.lessons = self.rows("school-lesson-list", school_class=self.a["id"])
        self.l_math, self.l_phys = self.lessons  # sana bir xil, 1- va 2-dars tartibida

    def rows(self, name, **params):
        d = self.client.get(self.url(name), params).json()
        return d["results"] if isinstance(d, dict) else d

    def student(self, first, last):
        r = self.client.post(self.url("school-student-list"), {"first_name": first, "last_name": last,
                                                                "birth_date": "2018-03-10"})
        self.assertEqual(r.status_code, 201, r.content)
        return r.json()

    def enroll(self, student, klass, **extra):
        r = self.client.post(self.url("school-student-enroll", student["id"]), {"school_class": klass["id"], **extra})
        self.assertEqual(r.status_code, 201, r.content)
        return r.json()

    def mark(self, lesson, records=None, expect=200, **extra):
        data = {**extra}
        if records is not None:
            data["records"] = [{"student": s["id"], "status": st} for s, st in records]
        r = self.client.put(self.url("school-lesson-attendance", lesson["id"]), data, format="json")
        self.assertEqual(r.status_code, expect, r.content)
        return r

    def grade(self, student, assignment, value=5, expect=201, **extra):
        data = {"student": student["id"], "assignment": assignment["id"], "date": MON1, **extra}
        if value is not None:
            data["value"] = value
        r = self.client.post(self.url("school-grade-list"), data)
        self.assertEqual(r.status_code, expect, r.content)
        return r.json()

    def as_teacher(self, user):
        self.login(user)


class LessonTests(JB):
    def test_generate_is_idempotent_and_skips_holidays(self):
        self.assertEqual(len(self.lessons), 2)
        self.assertEqual((self.l_math["subject_name"], self.l_math["period_number"], self.l_math["status"]),
                         ("Matematika", 1, "scheduled"))
        self.assertEqual(self.l_math["teacher"], self.t1.pk)
        self.assertFalse(self.l_math["is_substitute"])
        self.client.post(self.url("school-holiday-list"), {"name": "Bayram", "start_date": MON2, "end_date": MON2})
        u = self.url("school-lesson-generate")
        r = self.client.post(u, {"from_date": MON1, "to_date": "2026-10-18"})
        self.assertEqual(r.json(), {"created": 0})
        self.assertEqual(SchoolLesson.objects.count(), 2)  # 12-oktabr bayram
        self.client.delete(self.url("school-holiday-detail", self.client.get(
            self.url("school-holiday-list")).json()[0]["id"]))
        self.assertEqual(self.client.post(u, {"from_date": MON1, "to_date": "2026-10-18"}).json(), {"created": 2})
        self.assertEqual(self.client.post(u, {"from_date": "2026-10-01", "to_date": "2026-12-31"}).status_code, 400)
        self.assertEqual(self.client.post(u, {"from_date": MON1, "to_date": "2026-10-01"}).status_code, 400)
        self.assertTrue(AuditLog.objects.filter(action="lessons.generated").exists())

    def test_generate_for_one_class_and_roles(self):
        self.put(self.as_b_math, 1, 1)
        r = self.client.post(self.url("school-lesson-generate"),
                             {"from_date": MON1, "to_date": "2026-10-11", "school_class": self.b["id"]})
        self.assertEqual(r.json(), {"created": 1})
        self.as_teacher(self.t1)
        r = self.client.post(self.url("school-lesson-generate"), {"from_date": MON1, "to_date": MON1})
        self.assertEqual(r.status_code, 403)
        self.assertEqual(self.client.get(self.url("school-lesson-list")).status_code, 200)

    def test_extra_lesson_rules(self):
        u = self.url("school-lesson-list")
        body = {"assignment": self.as_a_math["id"], "date": "2026-10-06", "period": self.periods[2]["id"],
                "topic": "Qo'shimcha"}
        r = self.client.post(u, body)
        self.assertEqual((r.status_code, r.json()["topic"]), (201, "Qo'shimcha"))
        self.assertEqual(self.code(self.client.post(u, body)), (409, "lesson_exists"))
        # o'qituvchi shu vaqtda B sinfda dars beradi
        self.client.post(u, {**body, "assignment": self.as_b_math["id"], "period": self.periods[3]["id"]})
        r = self.client.post(u, {**body, "assignment": self.as_a_math["id"], "period": self.periods[3]["id"]})
        self.assertEqual(self.code(r), (409, "teacher_busy"))
        r = self.client.post(u, {**body, "date": "2027-08-01"})
        self.assertEqual(r.status_code, 400)
        self.client.post(self.url("school-holiday-list"), {"name": "B", "start_date": "2026-10-07",
                                                           "end_date": "2026-10-07"})
        r = self.client.post(u, {**body, "date": "2026-10-07", "period": self.periods[4]["id"]})
        self.assertEqual(self.code(r), (409, "holiday"))

    def test_update_substitute_cancel_and_permissions(self):
        u = self.url("school-lesson-detail", self.l_math["id"])
        self.as_teacher(self.t1)
        r = self.client.patch(u, {"topic": "Kasrlar", "status": "held"})
        self.assertEqual((r.status_code, r.json()["topic"], r.json()["status"]), (200, "Kasrlar", "held"))
        self.assertEqual(self.client.patch(u, {"teacher": self.t2.pk}).status_code, 403)  # almashtirishni o'qituvchi belgilamaydi
        self.as_teacher(self.t2)
        self.assertEqual(self.code(self.client.patch(u, {"topic": "x"})), (403, "not_your_lesson"))
        self.login(self.owner)
        r = self.client.patch(u, {"teacher": self.t2.pk})
        self.assertEqual((r.status_code, r.json()["is_substitute"], r.json()["teacher"]), (200, True, self.t2.pk))
        self.as_teacher(self.t2)
        self.assertEqual(self.client.patch(u, {"topic": "Almashtiruvchi"}).status_code, 200)
        self.login(self.owner)
        outsider = self.make_user("outsider")
        self.assertEqual(self.client.patch(u, {"teacher": outsider.pk}).status_code, 400)
        # almashtiruvchi o'sha vaqtda boshqa darsda band bo'lmasin: t2 fizikani 2-darsda beradi, matematika 1-dars -> bo'sh
        r = self.client.patch(self.url("school-lesson-detail", self.l_math["id"]), {"teacher": None})
        self.assertEqual(r.json()["is_substitute"], False)

    def test_cancel_rules(self):
        u = self.url("school-lesson-detail", self.l_math["id"])
        self.mark(self.l_math, [(self.s1, "present")])
        r = self.client.patch(u, {"status": "cancelled", "cancel_reason": "Kasal"})
        self.assertEqual(self.code(r), (409, "lesson_has_records"))
        u2 = self.url("school-lesson-detail", self.l_phys["id"])
        r = self.client.patch(u2, {"status": "cancelled", "cancel_reason": "Kasal"})
        self.assertEqual((r.status_code, r.json()["cancel_reason"]), (200, "Kasal"))
        self.mark(self.l_phys, [(self.s1, "present")], expect=409)
        r = self.client.patch(u2, {"status": "scheduled"})
        self.assertEqual((r.json()["status"], r.json()["cancel_reason"]), ("scheduled", ""))

    def test_delete_rules(self):
        self.mark(self.l_math, [(self.s1, "present")])
        r = self.client.delete(self.url("school-lesson-detail", self.l_math["id"]))
        self.assertEqual(self.code(r), (409, "lesson_has_records"))
        self.assertEqual(self.client.delete(self.url("school-lesson-detail", self.l_phys["id"])).status_code, 204)
        self.as_teacher(self.t1)
        r = self.client.delete(self.url("school-lesson-detail", self.l_math["id"]))
        self.assertEqual(r.status_code, 403)

    def test_filters(self):
        g = lambda **p: len(self.rows("school-lesson-list", **p))  # noqa: E731
        self.assertEqual((g(), g(teacher=self.t2.pk), g(assignment=self.as_a_math["id"]), g(status="held"),
                          g(**{"from": "2026-10-06"})), (2, 1, 1, 0, 0))


class AttendanceTests(JB):
    def test_roster_mark_and_update(self):
        r = self.client.get(self.url("school-lesson-attendance", self.l_math["id"])).json()
        self.assertEqual([(x["student_name"], x["status"]) for x in r],
                         [("Karimov Vali", None), ("Valiyev Ali", None)])
        self.as_teacher(self.t1)
        r = self.mark(self.l_math, [(self.s1, "present"), (self.s2, "absent")]).json()
        self.assertEqual({x["student_name"]: x["status"] for x in r}, {"Valiyev Ali": "present",
                                                                       "Karimov Vali": "absent"})
        self.assertEqual(self.client.get(self.url("school-lesson-detail", self.l_math["id"])).json()["status"],
                         "held")
        self.mark(self.l_math, [(self.s2, "excused")])
        self.assertEqual(SchoolAttendance.objects.filter(lesson_id=self.l_math["id"]).count(), 2)
        self.assertEqual(SchoolAttendance.objects.get(student_id=self.s2["id"],
                                                      lesson_id=self.l_math["id"]).status, "excused")
        self.assertTrue(AuditLog.objects.filter(action="attendance.marked").exists())

    def test_default_status_fills_only_unmarked(self):
        self.mark(self.l_math, [(self.s2, "late")], default_status="present")
        st = {a.student_id: a.status for a in SchoolAttendance.objects.filter(lesson_id=self.l_math["id"])}
        self.assertEqual(st, {self.s1["id"]: "present", self.s2["id"]: "late"})
        self.assertEqual(self.client.put(self.url("school-lesson-attendance", self.l_phys["id"]), {},
                                         format="json").status_code, 400)

    def test_validation(self):
        self.mark(self.l_math, [(self.s3, "present")], expect=400)  # boshqa sinf o'quvchisi
        self.mark(self.l_math, [(self.s1, "present"), (self.s1, "absent")], expect=400)
        self.mark(self.l_math, [(self.s1, "kelmadi")], expect=400)

    def test_roster_respects_dates(self):
        late = self.student("Kech", "Kelgan")
        self.enroll(late, self.a, date="2026-10-10")
        r = self.client.get(self.url("school-lesson-attendance", self.l_math["id"])).json()
        self.assertEqual(len(r), 2)  # 5-oktabrda hali yo'q edi
        self.mark(self.l_math, [(late, "present")], expect=400)
        self.client.post(self.url("school-lesson-generate"), {"from_date": MON2, "to_date": MON2})
        l12 = self.rows("school-lesson-list", **{"from": MON2, "to": MON2, "school_class": self.a["id"]})[0]
        self.assertEqual(len(self.client.get(self.url("school-lesson-attendance", l12["id"])).json()), 3)
        # chiqib ketgan o'quvchi keyingi darsda ro'yxatda yo'q
        ClassEnrollment.objects.filter(student_id=self.s2["id"]).update(
            status="left", left_on=date(2026, 10, 6), left_reason="x")
        self.assertEqual(len(self.client.get(self.url("school-lesson-attendance", l12["id"])).json()), 2)
        self.assertEqual(len(self.client.get(self.url("school-lesson-attendance", self.l_math["id"])).json()), 2)

    def test_future_lesson_rejected(self):
        self.client.post(self.url("school-lesson-generate"), {"from_date": "2026-10-19", "to_date": "2026-10-19"})
        fut = self.rows("school-lesson-list", **{"from": "2026-10-19"})[0]
        r = self.mark(fut, [(self.s1, "present")], expect=409)
        self.assertEqual(self.error_code(r), "lesson_in_future")

    def test_other_teacher_forbidden_and_roles(self):
        self.as_teacher(self.t2)  # matematika t1 niki
        r = self.mark(self.l_math, [(self.s1, "present")], expect=403)
        self.assertEqual(self.error_code(r), "not_your_lesson")
        self.mark(self.l_phys, [(self.s1, "present")])  # fizika t2 niki
        self.as_role("acc", Role.ACCOUNTANT)
        self.assertEqual(self.client.get(self.url("school-lesson-attendance", self.l_math["id"])).status_code, 200)
        self.mark(self.l_math, [(self.s1, "present")], expect=403)
        self.as_role("adm", Role.ADMIN)
        self.mark(self.l_math, [(self.s1, "present")])

    def test_summary(self):
        self.mark(self.l_math, [(self.s1, "present"), (self.s2, "absent")])
        self.mark(self.l_phys, [(self.s1, "late"), (self.s2, "present")])
        r = self.client.get(self.url("school-attendance-summary"),
                            {"school_class": self.a["id"], "from": MON1, "to": "2026-10-11"}).json()
        by = {x["student_name"]: x for x in r}
        self.assertEqual((by["Valiyev Ali"]["present"], by["Valiyev Ali"]["late"], by["Valiyev Ali"]["attendance_rate"]),
                         (1, 1, 100.0))
        self.assertEqual((by["Karimov Vali"]["absent"], by["Karimov Vali"]["attendance_rate"]), (1, 50.0))
        self.assertEqual(self.client.get(self.url("school-attendance-summary")).status_code, 400)
        # bekor qilingan dars hisobga olinmaydi
        r = self.client.get(self.url("school-attendance-summary"),
                            {"school_class": self.a["id"], "from": "2026-11-01", "to": "2026-11-30"}).json()
        self.assertEqual(r, [])


class GradeTests(JB):
    def test_add_update_delete_and_validation(self):
        g = self.grade(self.s1, self.as_a_math, 5)
        self.assertEqual((g["value"], g["kind"], g["subject_name"]), ("5.00", "lesson", "Matematika"))
        self.grade(self.s1, self.as_a_math, 6, expect=400)
        self.grade(self.s1, self.as_a_math, 0, expect=400)
        self.grade(self.s1, self.as_a_math, 3.5, expect=400)  # qadam 1
        self.grade(self.s1, self.as_a_math, None, expect=400)
        u = self.url("school-grade-detail", g["id"])
        self.assertEqual(self.client.patch(u, {"value": 4, "comment": "Yaxshi"}).json()["value"], "4.00")
        self.assertEqual(self.client.patch(u, {"value": 9}).status_code, 400)
        self.assertEqual(self.client.delete(u).status_code, 204)
        self.assertEqual(self.client.get(u).status_code, 404)
        for a in ("grade.added", "grade.updated", "grade.deleted"):
            self.assertTrue(AuditLog.objects.filter(action=a).exists(), a)

    def test_student_and_date_rules(self):
        self.grade(self.s3, self.as_a_math, 5, expect=400)  # boshqa sinf o'quvchisi
        self.grade(self.s1, self.as_a_math, 5, date="2026-08-01", expect=400)  # yildan oldin
        self.grade(self.s1, self.as_a_math, 5, date="2026-10-20", expect=409)  # kelajak
        late = self.student("Kech", "Kelgan")
        self.enroll(late, self.a, date="2026-10-10")
        self.grade(late, self.as_a_math, 5, date=MON1, expect=400)  # hali sinfda yo'q edi
        self.grade(late, self.as_a_math, 5, date="2026-10-12")

    def test_letter_scale(self):
        self.client.patch(self.url("school-settings"), {"grading_scale": "letter_us"})
        self.grade(self.s1, self.as_a_math, 5, expect=400)
        g = self.grade(self.s1, self.as_a_math, None, letter="b")
        self.assertEqual((g["value"], g["label"]), ("3.00", "B"))
        self.grade(self.s1, self.as_a_math, None, letter="Z", expect=400)

    def test_hundred_scale(self):
        self.client.patch(self.url("school-settings"), {"grading_scale": "hundred_point"})
        self.assertEqual(self.grade(self.s1, self.as_a_math, 87)["value"], "87.00")
        self.grade(self.s1, self.as_a_math, 101, expect=400)

    def test_term_derivation_and_finals(self):
        self.client.post(self.url("school-term-generate", self.y["id"]))
        terms = self.client.get(self.url("school-term-list", self.y["id"])).json()
        g = self.grade(self.s1, self.as_a_math, 5)
        self.assertEqual(g["term"], terms[0]["id"])
        f = self.grade(self.s1, self.as_a_math, 5, kind="term_final", term=terms[0]["id"])
        self.assertEqual(f["term"], terms[0]["id"])
        r = self.client.post(self.url("school-grade-list"), {
            "student": self.s1["id"], "assignment": self.as_a_math["id"], "date": MON1, "value": 4,
            "kind": "term_final", "term": terms[0]["id"]})
        self.assertEqual(self.code(r), (409, "final_exists"))
        self.grade(self.s1, self.as_a_math, 4, kind="term_final", expect=400)  # davr yo'q
        self.grade(self.s1, self.as_a_math, 4, kind="term_final", term=terms[1]["id"])
        y = self.grade(self.s1, self.as_a_math, 5, kind="year_final")
        self.assertIsNone(y["term"])
        self.grade(self.s1, self.as_a_math, 4, kind="year_final", expect=409)

    def test_lesson_link_rules(self):
        self.grade(self.s1, self.as_a_math, 5, lesson=self.l_math["id"])
        self.grade(self.s1, self.as_a_math, 5, lesson=self.l_phys["id"], expect=400)  # boshqa fan darsi
        self.grade(self.s1, self.as_a_math, 5, lesson=self.l_math["id"], date=MON2, expect=400)
        self.client.patch(self.url("school-lesson-detail", self.l_phys["id"]),
                          {"status": "cancelled", "cancel_reason": "x"})
        self.grade(self.s1, self.as_a_phys, 5, lesson=self.l_phys["id"], expect=409)
        r = self.client.patch(self.url("school-lesson-detail", self.l_math["id"]), {"status": "cancelled"})
        self.assertEqual(self.code(r), (409, "lesson_has_records"))

    def test_teacher_scope(self):
        self.as_teacher(self.t2)
        self.grade(self.s1, self.as_a_math, 5, expect=403)  # matematika t1 niki
        g = self.grade(self.s1, self.as_a_phys, 4)
        self.as_teacher(self.t1)
        self.assertEqual(self.client.patch(self.url("school-grade-detail", g["id"]), {"value": 5}).status_code, 403)
        self.assertEqual(self.client.delete(self.url("school-grade-detail", g["id"])).status_code, 403)
        self.login(self.owner)
        self.assertEqual(self.client.patch(self.url("school-grade-detail", g["id"]), {"value": 5}).status_code, 200)

    def test_filters(self):
        self.grade(self.s1, self.as_a_math, 5)
        self.grade(self.s2, self.as_a_math, 3)
        self.grade(self.s1, self.as_a_phys, 4, kind="test")
        n = lambda **p: len(self.rows("school-grade-list", **p))  # noqa: E731
        self.assertEqual((n(), n(student=self.s1["id"]), n(kind="test"), n(school_class=self.a["id"]),
                          n(assignment=self.as_a_phys["id"])), (3, 2, 1, 3, 1))


class JournalViewsTests(JB):
    def test_gradebook_matrix(self):
        self.mark(self.l_math, [(self.s1, "present"), (self.s2, "absent")])
        self.grade(self.s1, self.as_a_math, 5)
        self.grade(self.s1, self.as_a_math, 3)
        self.grade(self.s1, self.as_a_math, 5, kind="year_final")
        d = self.client.get(self.url("school-journal"), {"assignment": self.as_a_math["id"], "from": MON1,
                                                         "to": "2026-10-11"}).json()
        self.assertEqual([l["id"] for l in d["lessons"]], [self.l_math["id"]])
        rows = {r["student_name"]: r for r in d["students"]}
        self.assertEqual(rows["Valiyev Ali"]["average"], "4.00")  # yakuniy baho o'rtachaga kirmaydi
        self.assertEqual(rows["Valiyev Ali"]["attendance"], {str(self.l_math["id"]): "present"})
        self.assertEqual(rows["Karimov Vali"]["attendance"][str(self.l_math["id"])], "absent")
        self.assertIsNone(rows["Karimov Vali"]["average"])
        self.assertEqual(len(rows["Valiyev Ali"]["grades"]), 3)
        self.assertNotIn("Rahimov Sami", rows)
        self.assertEqual(self.client.get(self.url("school-journal")).status_code, 400)
        self.assertEqual(self.client.get(self.url("school-journal"), {"assignment": 99999}).status_code, 404)

    def test_gradebook_by_term(self):
        self.client.post(self.url("school-term-generate", self.y["id"]))
        t1 = self.client.get(self.url("school-term-list", self.y["id"])).json()[0]
        self.grade(self.s1, self.as_a_math, 4)
        d = self.client.get(self.url("school-journal"), {"assignment": self.as_a_math["id"], "term": t1["id"]}).json()
        self.assertEqual(len(d["lessons"]), 2 - 1)  # faqat matematika darsi

    def test_student_report(self):
        self.client.post(self.url("school-term-generate", self.y["id"]))
        terms = self.client.get(self.url("school-term-list", self.y["id"])).json()
        self.mark(self.l_math, [(self.s1, "present"), (self.s2, "absent")])
        self.mark(self.l_phys, [(self.s1, "late")])
        self.grade(self.s1, self.as_a_math, 5)
        self.grade(self.s1, self.as_a_math, 4)
        self.grade(self.s1, self.as_a_math, 5, kind="term_final", term=terms[0]["id"])
        self.grade(self.s1, self.as_a_phys, 3)
        rep = self.client.get(self.url("school-student-report", self.s1["id"])).json()
        self.assertEqual((rep["class_name"], rep["attendance"]), ("5-sinf A", {"present": 1, "absent": 0, "late": 1,
                                                                              "excused": 0}))
        subj = {s["subject_name"]: s for s in rep["subjects"]}
        self.assertEqual((subj["Matematika"]["average"], subj["Fizika"]["average"]), ("4.50", "3.00"))
        self.assertEqual(len(subj["Matematika"]["term_finals"]), 1)
        self.assertIsNone(subj["Matematika"]["year_final"])
        rep2 = self.client.get(self.url("school-student-report", self.s1["id"]), {"term": terms[1]["id"]}).json()
        self.assertEqual(rep2["attendance"]["present"], 0)
        self.assertEqual(self.client.get(self.url("school-student-report", self.s3["id"])).json()["class_name"],
                         "5-sinf B")

    def test_report_without_class_or_year(self):
        free = self.student("Bo'sh", "Sinfsiz")
        rep = self.client.get(self.url("school-student-report", free["id"])).json()
        self.assertEqual((rep["school_class"], rep["subjects"]), (None, []))


class IntegrityAndAccessTests(JB):
    def test_other_steps_are_protected(self):
        self.mark(self.l_math, [(self.s1, "present")])
        r = self.client.delete(self.url("school-assignment-detail", self.as_a_math["id"]))
        self.assertEqual(r.status_code, 409)
        # jadvaldagi darslarni olib tashlaymiz; jurnaldagi darslar qolgani uchun baribir bloklanadi
        for e in self.client.get(self.url("school-timetable-list")).json():
            self.client.delete(self.url("school-timetable-detail", e["id"]))
        r = self.client.delete(self.url("school-assignment-detail", self.as_a_math["id"]))
        self.assertEqual(self.code(r), (409, "assignment_has_journal"))
        r = self.client.delete(self.url("school-class-detail", self.a["id"]))
        self.assertEqual(r.status_code, 409)
        r = self.client.delete(self.url("school-bell-detail", self.periods[0]["id"]))
        self.assertEqual(self.code(r), (409, "period_in_use"))
        y2 = self.year("2027-2028", "2027-09-01", "2028-05-31")
        r = self.client.patch(self.url("school-class-detail", self.a["id"]), {"year": y2["id"]})
        self.assertEqual(r.status_code, 409)

    def test_isolation_and_non_school(self):
        other_owner = self.make_user("o9")
        other = self.make_school("Boshqa", other_owner)
        self.login(other_owner)
        for name, args in (("school-lesson-detail", [self.l_math["id"]]),
                           ("school-lesson-attendance", [self.l_math["id"]])):
            self.assertEqual(self.client.get(self.url(name, *args, org=other)).status_code, 404)
        self.assertEqual(self.client.get(self.url("school-journal", org=other),
                                         {"assignment": self.as_a_math["id"]}).status_code, 404)
        self.assertEqual(self.client.get(self.url("school-student-report", self.s1["id"], org=other)).status_code, 404)
        lc_owner = self.make_user("lc2")
        lc = self.make_org("Markaz", owner=lc_owner)
        self.login(lc_owner)
        r = self.client.get(self.url("school-lesson-list", org=lc))
        self.assertEqual(self.code(r), (403, "not_private_school"))

    def test_subscription_needed_for_writes(self):
        from apps.billing.models import Subscription

        Subscription.objects.filter(organization=self.org).delete()
        self.mark(self.l_math, [(self.s1, "present")], expect=403)
        self.assertEqual(self.client.get(self.url("school-lesson-attendance", self.l_math["id"])).status_code, 200)


class JournalConcurrencyTests(TransactionTestCase):
    def setUp(self):
        patcher = mock.patch("apps.school.journal.today", return_value=TODAY)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.user = User.objects.create_user("u", password="x")
        self.t = User.objects.create_user("t", password="x")
        self.org = Organization.objects.create(name="O", type=Organization.Type.PRIVATE_SCHOOL)
        Membership.objects.create(user=self.user, organization=self.org, role=Role.OWNER)
        Membership.objects.create(user=self.t, organization=self.org, role=Role.TEACHER)
        self.year = services.create_year(organization=self.org, user=self.user, data={
            "name": "Y", "start_date": date(2026, 9, 1), "end_date": date(2027, 5, 31)})
        self.level = services.create_level(organization=self.org, user=self.user, data={"name": "5", "ordinal": 5})
        self.klass = services.create_class(organization=self.org, user=self.user,
                                           data={"year": self.year, "level": self.level, "section": "A"})
        self.subject = services.create_subject(organization=self.org, user=self.user, data={"name": "Mat"})
        services.add_curriculum_item(level=self.level, user=self.user, subject=self.subject, hours_per_week=5)
        self.assignment = services.assign_teacher(school_class=self.klass, user=self.user, subject=self.subject,
                                                  teacher=self.t)
        self.period = timetable.create_period(organization=self.org, user=self.user,
                                              data={"number": 1, "start_time": time(8), "end_time": time(8, 45)})
        timetable.add_entry(organization=self.org, user=self.user, assignment=self.assignment, weekday=0,
                            period=self.period)
        self.student = SchoolStudent.objects.create(organization=self.org, first_name="A", last_name="B",
                                                    birth_date=date(2018, 1, 1), joined_on=date(2026, 9, 1))
        ClassEnrollment.objects.create(student=self.student, school_class=self.klass, year=self.year,
                                       joined_on=date(2026, 9, 1))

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

    def test_parallel_generation_creates_each_lesson_once(self):
        res = self.run_parallel(lambda i: journal.generate_lessons(
            organization=self.org, user=self.user, start=date(2026, 10, 1), end=date(2026, 10, 31)))
        self.assertEqual(res.count("ok"), 6, res)
        self.assertEqual(SchoolLesson.objects.count(), 4)  # oktabrda 4 ta dushanba

    def test_parallel_attendance_for_same_student_keeps_one_row(self):
        journal.generate_lessons(organization=self.org, user=self.user, start=date(2026, 10, 5),
                                 end=date(2026, 10, 5))
        lesson = SchoolLesson.objects.get()
        statuses = ["present", "absent", "late", "excused"]
        res = self.run_parallel(lambda i: journal.mark_attendance(
            lesson=lesson, user=self.t, role=Role.TEACHER,
            records=[{"student": self.student, "status": statuses[i % 4], "note": ""}]), n=8)
        self.assertEqual(res.count("ok"), 8, res)
        self.assertEqual(SchoolAttendance.objects.filter(lesson=lesson).count(), 1)

    def test_parallel_final_grade_only_once(self):
        res = self.run_parallel(lambda i: journal.add_grade(
            organization=self.org, user=self.user, role=Role.OWNER, assignment=self.assignment,
            student=self.student, kind="year_final", date=date(2026, 10, 5), value=Decimal("5")))
        self.assertEqual(res.count("ok"), 1, res)
        self.assertEqual(SchoolGrade.objects.filter(kind="year_final").count(), 1)
