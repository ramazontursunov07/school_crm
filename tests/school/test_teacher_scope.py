"""O'qituvchi chegarasi (maktab): o'qituvchi faqat o'zi dars beradigan sinflar ma'lumotini ko'radi."""

from tests.school.test_homework_exams import HW


class TeacherScopeTests(HW):
    """t1: A va B sinflarda matematika. t2: faqat A sinfda fizika."""

    def setUp(self):
        super().setUp()
        self.put(self.as_b_math, 1, 1)
        r = self.client.post(self.url("school-lesson-generate"), {"from_date": "2026-10-05", "to_date": "2026-10-11"})
        self.assertEqual(r.status_code, 201, r.content)
        self.l_b = self.rows("school-lesson-list", school_class=self.b["id"])[0]
        self.g_b = self.grade(self.s3, self.as_b_math)
        self.g_a_phys = self.grade(self.s1, self.as_a_phys)
        self.hw_b = self.hw(self.as_b_math)
        self.hw_phys = self.hw(self.as_a_phys)
        self.ex_b = self.exam(self.as_b_math)
        self.ex_phys = self.exam(self.as_a_phys)

    def exam(self, assignment, expect=201):
        data = {"assignment": assignment["id"], "kind": "test", "title": "1-nazorat", "date": "2026-10-09"}
        r = self.client.post(self.url("school-exam-list"), data)
        self.assertEqual(r.status_code, expect, r.content)
        return r.json()

    def ids(self, name, **params):
        return {x["id"] for x in self.rows(name, **params)}

    def test_teacher_sees_only_own_subject_data(self):
        self.login(self.t2)
        self.assertEqual(self.ids("school-grade-list"), {self.g_a_phys["id"]})
        self.assertEqual(self.ids("school-homework-list"), {self.hw_phys["id"]})
        self.assertEqual(self.ids("school-exam-list"), {self.ex_phys["id"]})
        self.assertEqual(self.ids("school-lesson-list"), {self.l_phys["id"]})

    def test_other_teacher_objects_are_hidden_on_read(self):
        self.login(self.t2)
        g = self.client.get
        for name, obj in (("school-grade-detail", self.g_b), ("school-homework-detail", self.hw_b),
                          ("school-homework-results", self.hw_b), ("school-exam-detail", self.ex_b),
                          ("school-exam-results", self.ex_b), ("school-lesson-detail", self.l_b),
                          ("school-lesson-attendance", self.l_b), ("school-grade-detail", self.g_b)):
            self.assertEqual(g(self.url(name, obj["id"])).status_code, 404, name)
        self.assertEqual(g(self.url("school-journal"), {"assignment": self.as_b_math["id"]}).status_code, 404)
        self.assertEqual(g(self.url("school-attendance-summary"), {"school_class": self.b["id"]}).status_code, 404)
        self.assertEqual(g(self.url("school-student-report", self.s3["id"])).status_code, 404)
        self.assertEqual(g(self.url("school-student-homework", self.s3["id"])).status_code, 404)

    def test_teacher_still_sees_own_class_students_and_journal(self):
        self.login(self.t2)
        g = self.client.get
        self.assertEqual(g(self.url("school-journal"), {"assignment": self.as_a_phys["id"]}).status_code, 200)
        self.assertEqual(g(self.url("school-attendance-summary"), {"school_class": self.a["id"]}).status_code, 200)
        self.assertEqual(g(self.url("school-student-report", self.s1["id"])).status_code, 200)
        self.assertEqual(g(self.url("school-grade-detail", self.g_a_phys["id"])).status_code, 200)

    def test_teacher_cannot_write_to_other_teacher_objects(self):
        self.login(self.t2)
        self.assertEqual(self.client.patch(self.url("school-grade-detail", self.g_b["id"]), {"value": 3}).status_code, 403)
        self.assertEqual(self.client.delete(self.url("school-grade-detail", self.g_b["id"])).status_code, 403)
        self.assertEqual(self.client.patch(self.url("school-homework-detail", self.hw_b["id"]),
                                           {"title": "Boshqa"}).status_code in (403, 404), True)
        self.assertEqual(self.client.put(self.url("school-lesson-attendance", self.l_b["id"]), {"default_status": "present"},
                                           format="json").status_code, 403)

    def test_homeroom_teacher_sees_own_class(self):
        r = self.client.patch(self.url("school-class-detail", self.b["id"]), {"homeroom_teacher": self.t2.pk})
        self.assertEqual(r.status_code, 200, r.content)
        self.login(self.t2)
        self.assertEqual(self.client.get(self.url("school-student-report", self.s3["id"])).status_code, 200)
        self.assertEqual(self.client.get(self.url("school-attendance-summary"),
                                         {"school_class": self.b["id"]}).status_code, 200)

    def test_admin_and_owner_see_everything(self):
        self.as_role("adm", "admin")
        self.assertEqual(len(self.ids("school-grade-list")), 2)
        self.assertEqual(len(self.ids("school-homework-list")), 2)
        self.login(self.owner)
        self.assertEqual(len(self.ids("school-exam-list")), 2)
