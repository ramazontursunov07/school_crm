import threading
from datetime import date

from django.contrib.auth import get_user_model
from django.db import connection
from django.test import TransactionTestCase

from apps.audit.models import AuditLog
from apps.organizations.models import Membership, Organization
from apps.organizations.roles import Role
from apps.school import homework_exams, services
from apps.school.models import ClassEnrollment, SchoolExam, SchoolGrade, SchoolHomeworkResult, SchoolStudent
from tests.school.test_journal import JB, MON1, MON2, TODAY  # noqa: F401

User = get_user_model()


class HW(JB):
    def hw(self, assignment=None, expect=201, **extra):
        data = {"assignment": (assignment or self.as_a_math)["id"], "title": "5-mashq", "assigned_date": MON1,
                "due_date": MON2, **extra}
        r = self.client.post(self.url("school-homework-list"), data)
        self.assertEqual(r.status_code, expect, r.content)
        return r.json()

    def hmark(self, hw, records=None, expect=200, **extra):
        data = dict(extra)
        if records is not None:
            data["records"] = records
        r = self.client.put(self.url("school-homework-results", hw["id"]), data, format="json")
        self.assertEqual(r.status_code, expect, r.content)
        return r


class HomeworkTests(HW):
    def test_create_and_validation(self):
        h = self.hw(lesson=self.l_math["id"])
        self.assertEqual((h["class_name"], h["subject_name"], h["due_date"], h["checked"]),
                         ("5-sinf A", "Matematika", MON2, 0))
        self.hw(due_date="2026-10-01", expect=400)           # muddat berilgan sanadan oldin
        self.hw(due_date="2027-08-01", expect=400)           # o'quv yilidan tashqari
        self.hw(title="  ", expect=400)
        self.hw(lesson=self.l_phys["id"], expect=400)        # boshqa fan darsi
        self.client.patch(self.url("school-class-detail", self.a["id"]), {"is_active": False})
        r = self.client.post(self.url("school-homework-list"),
                             {"assignment": self.as_a_math["id"], "title": "x", "due_date": MON2})
        self.assertEqual(self.code(r), (409, "class_inactive"))
        self.assertTrue(AuditLog.objects.filter(action="homework.created").exists())

    def test_teacher_scope_and_default_assigned_date(self):
        self.as_teacher(self.t2)
        self.hw(self.as_a_math, expect=403)
        h = self.hw(self.as_a_phys)
        self.assertEqual(h["assigned_date"], MON1)
        r = self.client.post(self.url("school-homework-list"), {"assignment": self.as_a_phys["id"],
                                                                "title": "x", "due_date": "2026-10-20"})
        self.assertEqual(r.json()["assigned_date"], str(TODAY))
        self.as_teacher(self.t1)
        self.assertEqual(self.client.patch(self.url("school-homework-detail", h["id"]),
                                           {"title": "x"}).status_code, 403)
        self.assertEqual(self.client.delete(self.url("school-homework-detail", h["id"])).status_code, 403)

    def test_update_and_delete(self):
        h = self.hw()
        u = self.url("school-homework-detail", h["id"])
        self.assertEqual(self.client.patch(u, {"due_date": "2026-10-14", "title": "Yangi"}).json()["title"], "Yangi")
        self.assertEqual(self.client.patch(u, {"due_date": "2026-10-01"}).status_code, 400)
        self.hmark(h, [{"student": self.s1["id"], "status": "done"}])
        self.assertEqual(self.code(self.client.delete(u)), (409, "homework_has_results"))
        h2 = self.hw(title="Boshqa")
        self.assertEqual(self.client.delete(self.url("school-homework-detail", h2["id"])).status_code, 204)

    def test_marking_statuses_and_grade_link(self):
        h = self.hw()
        r = self.client.get(self.url("school-homework-results", h["id"])).json()
        self.assertEqual({x["student_name"]: x["status"] for x in r},
                         {"Karimov Vali": "pending", "Valiyev Ali": "pending"})
        r = self.hmark(h, [{"student": self.s1["id"], "status": "done", "value": 5},
                           {"student": self.s2["id"], "status": "missing", "note": "Daftar yo'q"}]).json()
        by = {x["student_name"]: x for x in r}
        self.assertEqual((by["Valiyev Ali"]["grade"], by["Karimov Vali"]["note"]), ("5.00", "Daftar yo'q"))
        g = SchoolGrade.objects.get()
        self.assertEqual((g.kind, g.assignment_id, str(g.date)), ("homework", self.as_a_math["id"], str(TODAY)))
        # qayta baholash — o'sha baho yangilanadi, ikkinchisi paydo bo'lmaydi
        self.hmark(h, [{"student": self.s1["id"], "status": "late", "value": 4}])
        self.assertEqual(SchoolGrade.objects.count(), 1)
        self.assertEqual(SchoolGrade.objects.get().value, 4)
        self.assertEqual(SchoolHomeworkResult.objects.get(student_id=self.s1["id"]).status, "late")
        self.assertEqual(self.client.get(self.url("school-homework-detail", h["id"])).json()["checked"], 2)

    def test_default_status_and_validation(self):
        h = self.hw()
        self.hmark(h, [{"student": self.s1["id"], "status": "done"}], default_status="missing")
        st = {r.student_id: r.status for r in SchoolHomeworkResult.objects.all()}
        self.assertEqual(st, {self.s1["id"]: "done", self.s2["id"]: "missing"})
        self.hmark(h, [{"student": self.s3["id"], "status": "done"}], expect=400)
        self.hmark(h, [{"student": self.s1["id"], "status": "done"}, {"student": self.s1["id"], "status": "late"}],
                   expect=400)
        self.hmark(h, [{"student": self.s1["id"], "status": "done", "value": 9}], expect=400)
        self.assertEqual(self.client.put(self.url("school-homework-results", h["id"]), {}, format="json").status_code,
                         400)

    def test_student_homework_list(self):
        h1 = self.hw(title="A")
        self.hw(title="B", due_date="2026-10-20")
        self.hmark(h1, [{"student": self.s1["id"], "status": "done", "value": 5}])
        r = self.client.get(self.url("school-student-homework", self.s1["id"])).json()
        self.assertEqual({x["homework"]["title"]: x["status"] for x in r}, {"A": "done", "B": "pending"})
        self.assertEqual([x["grade"] for x in r if x["homework"]["title"] == "A"], ["5.00"])
        r = self.client.get(self.url("school-student-homework", self.s1["id"]), {"status": "pending"}).json()
        self.assertEqual([x["homework"]["title"] for x in r], ["B"])
        self.assertEqual(self.client.get(self.url("school-student-homework", self.s3["id"])).json(), [])

    def test_filters_roles_isolation(self):
        self.hw()
        self.hw(self.as_a_phys, title="F")
        g = lambda **p: len(self.rows("school-homework-list", **p))  # noqa: E731
        self.assertEqual((g(), g(assignment=self.as_a_phys["id"]), g(due_from="2026-10-13"), g(due_to="2026-10-12")),
                         (2, 1, 0, 2))
        self.as_role("acc", Role.ACCOUNTANT)
        self.assertEqual(g(), 2)
        self.assertEqual(self.client.post(self.url("school-homework-list"), {
            "assignment": self.as_a_math["id"], "title": "x", "due_date": MON2}).status_code, 403)
        other_owner = self.make_user("oo")
        other = self.make_school("Boshqa", other_owner)
        self.login(other_owner)
        self.assertEqual(self.client.get(self.url("school-homework-list", org=other)).json()["count"], 0)

    def test_blocks_assignment_and_class_removal(self):
        self.hw()
        for e in self.client.get(self.url("school-timetable-list")).json():
            self.client.delete(self.url("school-timetable-detail", e["id"]))
        # jurnal darslari ham yo'q bo'lsin
        SchoolGrade.objects.all().delete()
        from apps.school.models import SchoolLesson

        SchoolLesson.objects.all().delete()
        r = self.client.delete(self.url("school-assignment-detail", self.as_a_math["id"]))
        self.assertEqual(self.code(r), (409, "assignment_has_journal"))
        self.assertEqual(self.client.delete(self.url("school-class-detail", self.a["id"])).status_code, 409)


class ExamTests(HW):
    def exam(self, assignment=None, expect=201, **extra):
        data = {"assignment": (assignment or self.as_a_math)["id"], "kind": "test", "title": "1-nazorat",
                "date": "2026-10-09", **extra}
        r = self.client.post(self.url("school-exam-list"), data)
        self.assertEqual(r.status_code, expect, r.content)
        return r.json()

    def results(self, exam, records, expect=200):
        r = self.client.put(self.url("school-exam-results", exam["id"]), {"records": records}, format="json")
        self.assertEqual(r.status_code, expect, r.content)
        return r

    def test_create_and_validation(self):
        rm = self.room("101")
        e = self.exam(period=self.periods[0]["id"], classroom=rm["id"], duration_minutes=45)
        self.assertEqual((e["class_name"], e["subject_name"], e["period_number"], e["classroom_name"], e["results_count"]),
                         ("5-sinf A", "Matematika", 1, "101", 0))
        self.exam(date="2027-08-01", expect=400)
        self.exam(duration_minutes=0, expect=400)
        self.exam(title=" ", expect=400)
        self.client.post(self.url("school-holiday-list"), {"name": "B", "start_date": "2026-10-10",
                                                           "end_date": "2026-10-10"})
        self.assertEqual(self.code(self.client.post(self.url("school-exam-list"), {
            "assignment": self.as_a_math["id"], "title": "x", "date": "2026-10-10"})), (409, "holiday"))
        self.assertTrue(AuditLog.objects.filter(action="exam.created").exists())

    def test_foreign_period_rejected(self):
        other_owner = self.make_user("oo2")
        other = self.make_school("Boshqa", other_owner)
        self.login(other_owner)
        pid = self.client.post(self.url("school-bell-generate", org=other), {}).json()[0]["id"]
        self.login(self.owner)
        self.exam(period=pid, expect=400)

    def test_daily_exam_limits(self):
        self.exam(title="N1")
        self.exam(self.as_a_phys, title="N2")
        r = self.client.post(self.url("school-exam-list"), {"assignment": self.as_a_math["id"], "title": "N3",
                                                            "date": "2026-10-09"})
        self.assertEqual(self.code(r), (409, "exam_day_busy"))
        r = self.client.post(self.url("school-exam-list"), {"assignment": self.as_a_math["id"], "title": "M",
                                                            "kind": "midterm", "date": "2026-10-09"})
        self.assertEqual(self.code(r), (409, "exam_day_busy"))
        mid = self.exam(kind="midterm", date="2026-10-13", title="Oraliq")
        r = self.client.post(self.url("school-exam-list"), {"assignment": self.as_a_phys["id"], "title": "T",
                                                            "date": "2026-10-13"})
        self.assertEqual(self.code(r), (409, "exam_day_busy"))
        r = self.client.post(self.url("school-exam-list"), {"assignment": self.as_a_phys["id"], "title": "F",
                                                            "kind": "final", "date": "2026-10-13"})
        self.assertEqual(self.code(r), (409, "exam_day_busy"))
        # boshqa sinfda xuddi shu kun joiz
        self.exam(self.as_b_math, kind="midterm", date="2026-10-13", title="B-oraliq")
        # ko'chirish ham tekshiriladi
        u = self.url("school-exam-detail", mid["id"])
        self.assertEqual(self.code(self.client.patch(u, {"date": "2026-10-09"})), (409, "exam_day_busy"))
        self.assertEqual(self.client.patch(u, {"date": "2026-10-14", "title": "Oraliq-2"}).json()["date"],
                         "2026-10-14")

    def test_teacher_scope(self):
        self.as_teacher(self.t2)
        self.exam(self.as_a_math, expect=403)
        e = self.exam(self.as_a_phys)
        self.as_teacher(self.t1)
        self.assertEqual(self.client.patch(self.url("school-exam-detail", e["id"]), {"title": "x"}).status_code, 403)
        self.assertEqual(self.client.delete(self.url("school-exam-detail", e["id"])).status_code, 403)
        self.assertEqual(self.client.put(self.url("school-exam-results", e["id"]), {"records": [
            {"student": self.s1["id"], "status": "absent"}]}, format="json").status_code, 403)

    def test_results_grades_and_absence(self):
        self.client.post(self.url("school-term-generate", self.y["id"]))
        e = self.exam()
        r = self.client.get(self.url("school-exam-results", e["id"])).json()
        self.assertEqual([(x["student_name"], x["status"]) for x in r],
                         [("Karimov Vali", None), ("Valiyev Ali", None)])
        r = self.results(e, [{"student": self.s1["id"], "status": "graded", "value": 5, "comment": "Zo'r"},
                             {"student": self.s2["id"], "status": "absent"}]).json()
        by = {x["student_name"]: x for x in r}
        self.assertEqual((by["Valiyev Ali"]["grade"], by["Valiyev Ali"]["comment"], by["Karimov Vali"]["status"]),
                         ("5.00", "Zo'r", "absent"))
        g = SchoolGrade.objects.get()
        self.assertEqual((g.kind, g.exam_id, str(g.date), g.term_id is not None), ("test", e["id"], "2026-10-09", True))
        # baho o'zgartirish yangilaydi, qatnashmadi -> baho o'chadi, sababli -> yana baho yo'q
        self.results(e, [{"student": self.s1["id"], "status": "graded", "value": 4}])
        self.assertEqual((SchoolGrade.objects.count(), SchoolGrade.objects.get().value), (1, 4))
        self.results(e, [{"student": self.s1["id"], "status": "excused"}])
        self.assertEqual(SchoolGrade.objects.count(), 0)
        self.assertEqual(self.client.get(self.url("school-exam-detail", e["id"])).json()["results_count"], 2)
        self.assertTrue(AuditLog.objects.filter(action="exam.results").exists())

    def test_midterm_grade_kind_and_validation(self):
        e = self.exam(kind="midterm", title="Oraliq")
        self.results(e, [{"student": self.s1["id"], "status": "graded", "value": 3}])
        self.assertEqual(SchoolGrade.objects.get().kind, "exam")
        self.results(e, [{"student": self.s2["id"], "status": "graded"}], expect=400)  # baho yo'q
        self.results(e, [{"student": self.s2["id"], "status": "graded", "value": 7}], expect=400)
        self.results(e, [{"student": self.s3["id"], "status": "absent"}], expect=400)
        self.results(e, [{"student": self.s1["id"], "status": "absent"}, {"student": self.s1["id"], "status": "absent"}],
                     expect=400)
        self.assertEqual(self.client.put(self.url("school-exam-results", e["id"]), {"records": []},
                                         format="json").status_code, 400)

    def test_future_exam_has_no_results_yet(self):
        e = self.exam(date="2026-10-20")
        r = self.results(e, [{"student": self.s1["id"], "status": "absent"}], expect=409)
        self.assertEqual(self.error_code(r), "exam_not_held")

    def test_roster_follows_exam_date(self):
        late = self.student("Kech", "Kelgan")
        self.enroll(late, self.a, date="2026-10-12")
        e = self.exam()
        self.assertEqual(len(self.client.get(self.url("school-exam-results", e["id"])).json()), 2)
        self.results(e, [{"student": late["id"], "status": "absent"}], expect=400)

    def test_delete_and_update_rules(self):
        e = self.exam()
        u = self.url("school-exam-detail", e["id"])
        self.results(e, [{"student": self.s1["id"], "status": "graded", "value": 5}])
        self.assertEqual(self.code(self.client.delete(u)), (409, "exam_has_results"))
        self.assertEqual(self.code(self.client.patch(u, {"date": "2026-10-08"})), (409, "exam_has_results"))
        self.assertEqual(self.client.patch(u, {"title": "Yangi nom"}).status_code, 200)
        e2 = self.exam(date="2026-10-14", title="Boshqa")
        self.assertEqual(self.client.delete(self.url("school-exam-detail", e2["id"])).status_code, 204)

    def test_exam_grade_shows_in_journal_and_report(self):
        e = self.exam()
        self.results(e, [{"student": self.s1["id"], "status": "graded", "value": 4}])
        d = self.client.get(self.url("school-journal"), {"assignment": self.as_a_math["id"], "from": MON1,
                                                         "to": "2026-10-11"}).json()
        row = next(r for r in d["students"] if r["student_name"] == "Valiyev Ali")
        self.assertEqual((row["average"], row["grades"][0]["kind"]), ("4.00", "test"))

    def test_list_filters_roles(self):
        self.exam()
        self.exam(self.as_a_phys, kind="midterm", date="2026-10-13", title="M")
        g = lambda **p: len(self.rows("school-exam-list", **p))  # noqa: E731
        self.assertEqual((g(), g(kind="midterm"), g(**{"from": "2026-10-10"}), g(school_class=self.b["id"])),
                         (2, 1, 1, 0))
        self.as_role("acc", Role.ACCOUNTANT)
        self.assertEqual(g(), 2)
        self.assertEqual(self.client.post(self.url("school-exam-list"), {
            "assignment": self.as_a_math["id"], "title": "x", "date": "2026-10-20"}).status_code, 403)

    def test_blocks_class_year_change(self):
        self.exam()
        y2 = self.year("2027-2028", "2027-09-01", "2028-05-31")
        r = self.client.patch(self.url("school-class-detail", self.a["id"]), {"year": y2["id"]})
        self.assertEqual(r.status_code, 409)

    def test_subscription_needed_for_writes(self):
        from apps.billing.models import Subscription

        Subscription.objects.filter(organization=self.org).delete()
        self.exam(expect=403)
        self.assertEqual(self.client.get(self.url("school-exam-list")).status_code, 200)


class HomeworkExamsConcurrencyTests(TransactionTestCase):
    def setUp(self):
        from unittest import mock

        patcher = mock.patch("apps.school.journal.today", return_value=TODAY)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.user = User.objects.create_user("u", password="x")
        self.org = Organization.objects.create(name="O", type=Organization.Type.PRIVATE_SCHOOL)
        Membership.objects.create(user=self.user, organization=self.org, role=Role.OWNER)
        self.year = services.create_year(organization=self.org, user=self.user, data={
            "name": "Y", "start_date": date(2026, 9, 1), "end_date": date(2027, 5, 31)})
        self.level = services.create_level(organization=self.org, user=self.user, data={"name": "5", "ordinal": 5})
        self.klass = services.create_class(organization=self.org, user=self.user,
                                           data={"year": self.year, "level": self.level, "section": "A"})
        self.subject = services.create_subject(organization=self.org, user=self.user, data={"name": "Mat"})
        services.add_curriculum_item(level=self.level, user=self.user, subject=self.subject, hours_per_week=5)
        self.assignment = services.assign_teacher(school_class=self.klass, user=self.user, subject=self.subject,
                                                  teacher=self.user)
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

    def test_only_one_major_exam_per_class_day(self):
        res = self.run_parallel(lambda i: homework_exams.create_exam(
            organization=self.org, user=self.user, role=Role.OWNER, assignment=self.assignment, kind="midterm",
            title=f"E{i}", date=date(2026, 10, 9)))
        self.assertEqual(res.count("ok"), 1, res)
        self.assertEqual(SchoolExam.objects.count(), 1)

    def test_at_most_two_tests_per_class_day(self):
        res = self.run_parallel(lambda i: homework_exams.create_exam(
            organization=self.org, user=self.user, role=Role.OWNER, assignment=self.assignment, kind="test",
            title=f"T{i}", date=date(2026, 10, 9)))
        self.assertEqual(res.count("ok"), 2, res)

    def test_parallel_homework_marking_keeps_one_row(self):
        hw = homework_exams.create_homework(organization=self.org, user=self.user, role=Role.OWNER,
                                            assignment=self.assignment, title="H", assigned_date=date(2026, 10, 5),
                                            due_date=date(2026, 10, 12))
        sts = ["done", "late", "missing", "excused"]
        res = self.run_parallel(lambda i: homework_exams.mark_homework(
            homework=hw, user=self.user, role=Role.OWNER,
            records=[{"student": self.student, "status": sts[i % 4], "note": ""}]), n=8)
        self.assertEqual(res.count("ok"), 8, res)
        self.assertEqual(SchoolHomeworkResult.objects.filter(homework=hw).count(), 1)

    def test_parallel_exam_result_creates_one_grade(self):
        ex = homework_exams.create_exam(organization=self.org, user=self.user, role=Role.OWNER,
                                        assignment=self.assignment, kind="test", title="T", date=date(2026, 10, 9))
        res = self.run_parallel(lambda i: homework_exams.record_exam_results(
            exam=ex, user=self.user, role=Role.OWNER,
            records=[{"student": self.student, "status": "graded", "value": 3 + i % 3, "comment": ""}]), n=6)
        self.assertEqual(res.count("ok"), 6, res)
        self.assertEqual(SchoolGrade.objects.filter(exam=ex).count(), 1)
