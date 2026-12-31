"""3-bosqich qabul mezoni: ro'yxatdan o'tkazish → guruhga biriktirish → davomad → baho → natijani ko'rish."""

from datetime import date, time

from apps.crm.models import Lesson
from tests.crm.test_groups import GroupBase


class StudentJourneyTests(GroupBase):
    def test_register_enroll_attend_grade_and_view(self):
        student = self.student("Ali", "+998901234500")
        group = self.group(self.course(), name="Ingliz-1")
        self.assertEqual(self.enroll(group, student).status_code, 201)

        today = date.today()
        lesson = Lesson.objects.create(group_id=group["id"], date=today, start_time=time(9), end_time=time(10))
        r = self.client.put(self.url("lesson-attendance", lesson.pk),
                            {"records": [{"student": student["id"], "status": "present"}]}, format="json")
        self.assertEqual(r.status_code, 200, r.content)

        a = self.client.post(self.url("assessment-list"), {
            "group": group["id"], "title": "Unit 1", "date": str(today), "max_score": "100"}).json()
        r = self.client.put(self.url("assessment-grades", a["id"]),
                            {"records": [{"student": student["id"], "score": "85"}]}, format="json")
        self.assertEqual(r.status_code, 200, r.content)

        att = self.client.get(self.url("student-attendance-summary", student["id"]))
        self.assertEqual(att.status_code, 200, att.content)
        self.assertEqual(att.json()["totals"]["present"], 1)
        grades = self.client.get(self.url("student-grades", student["id"]))
        self.assertEqual(grades.status_code, 200)
        body = grades.json()
        rows = body["results"] if isinstance(body, dict) and "results" in body else body
        self.assertEqual(str(rows[0]["score"]), "85.00")
        hist = self.client.get(self.url("assessment-grade-history", a["id"])).json()
        self.assertEqual(len(hist), 1)
        