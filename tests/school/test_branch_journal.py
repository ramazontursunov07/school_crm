"""Maktab jurnali: filialga biriktirilgan xodim faqat o'z filiali darslari, davomati va baholari bilan ishlaydi.

(10-bosqich, 2-qadam, 2-qism: darslar, davomat, baholar, fan jurnali, o'quvchi hisoboti.)
"""

from datetime import date

from apps.organizations.roles import Role
from apps.school.models import ClassEnrollment, SchoolGrade, SchoolLesson
from tests.school.test_branch_isolation import MONDAY, BranchBase, ids, rows

WEEK = {"from_date": MONDAY, "to_date": "2026-09-13"}


class JournalBranchBase(BranchBase):
    """A filial: sinf A, o'quvchi sa, dars la. B filial: sinf B, o'quvchi sb, dars lb (dushanba)."""

    def setUp(self):
        super().setUp()
        ClassEnrollment.objects.update(joined_on=date(2026, 9, 1))  # o'tgan sanaga baho qo'yish uchun
        r = self.client.post(self.url("school-lesson-generate"), WEEK)
        self.assertEqual((r.status_code, r.json()["created"]), (201, 2), r.content)
        self.la = SchoolLesson.objects.get(school_class=self.a["id"]).pk
        self.lb = SchoolLesson.objects.get(school_class=self.b["id"]).pk

    def grade(self, student, assignment, expect=201):
        r = self.client.post(self.url("school-grade-list"), {
            "student": student["id"], "assignment": assignment["id"], "date": MONDAY, "value": 5})
        self.assertEqual(r.status_code, expect, r.content)
        return r


class ReadTests(JournalBranchBase):
    def test_lists_show_only_own_branch(self):
        ga = self.grade(self.sa, self.as_a_math).json()["id"]
        gb = self.grade(self.sb, self.as_b_math).json()["id"]
        self.login(self.adm)
        self.assertEqual(ids(self.get("school-lesson-list")), {self.la})
        self.assertEqual(ids(self.get("school-grade-list")), {ga})
        # boshqa filialni so'rov parametri bilan ochib bo'lmaydi
        self.assertEqual(rows(self.get("school-lesson-list", school_class=self.b["id"])), [])
        self.assertEqual(rows(self.get("school-grade-list", student=self.sb["id"])), [])
        self.login(self.owner)
        self.assertEqual(ids(self.get("school-lesson-list")), {self.la, self.lb})
        self.assertEqual(ids(self.get("school-grade-list")), {ga, gb})

    def test_unassigned_staff_and_director_see_everything(self):
        free_admin = self.staff("adm_all", Role.ADMIN, None)
        director = self.staff("dir_a", Role.DIRECTOR, self.ba)
        for user in (free_admin, director):
            self.login(user)
            self.assertEqual(ids(self.get("school-lesson-list")), {self.la, self.lb}, user.username)

    def test_other_branch_objects_are_404(self):
        gb = self.grade(self.sb, self.as_b_math).json()["id"]
        self.login(self.adm)
        for name, args, params in (
                ("school-lesson-detail", (self.lb,), {}), ("school-lesson-attendance", (self.lb,), {}),
                ("school-grade-detail", (gb,), {}), ("school-journal", (), {"assignment": self.as_b_math["id"]}),
                ("school-attendance-summary", (), {"school_class": self.b["id"]}),
                ("school-student-report", (self.sb["id"],), {})):
            self.assertEqual(self.get(name, *args, **params).status_code, 404, name)
        for name, args, params in (
                ("school-lesson-detail", (self.la,), {}), ("school-lesson-attendance", (self.la,), {}),
                ("school-journal", (), {"assignment": self.as_a_math["id"]}),
                ("school-attendance-summary", (), {"school_class": self.a["id"]}),
                ("school-student-report", (self.sa["id"],), {})):
            self.assertEqual(self.get(name, *args, **params).status_code, 200, name)


class WriteTests(JournalBranchBase):
    def test_other_branch_lesson_cannot_be_changed_or_marked(self):
        self.login(self.adm)
        self.assertEqual(self.client.patch(self.url("school-lesson-detail", self.lb), {"topic": "x"}).status_code, 404)
        self.assertEqual(self.client.delete(self.url("school-lesson-detail", self.lb)).status_code, 404)
        r = self.client.put(self.url("school-lesson-attendance", self.lb),
                            {"default_status": "present"}, format="json")
        self.assertEqual(r.status_code, 404)
        self.assertEqual(SchoolLesson.objects.get(pk=self.lb).topic, "")
        r = self.client.put(self.url("school-lesson-attendance", self.la),
                            {"default_status": "present"}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(self.client.patch(self.url("school-lesson-detail", self.la), {"topic": "Kirish"}).status_code,
                         200)

    def test_grades_only_in_own_branch(self):
        gb = self.grade(self.sb, self.as_b_math).json()["id"]
        self.login(self.adm)
        self.assertEqual(self.denied(self.grade(self.sb, self.as_b_math, expect=403)), (403, "branch_forbidden"))
        # o'z sinfi fani, lekin boshqa filial o'quvchisi
        self.assertEqual(self.denied(self.grade(self.sb, self.as_a_math, expect=403)), (403, "branch_forbidden"))
        ga = self.grade(self.sa, self.as_a_math).json()["id"]
        self.assertEqual(self.client.patch(self.url("school-grade-detail", ga), {"value": 4}).status_code, 200)
        self.assertEqual(self.client.patch(self.url("school-grade-detail", gb), {"value": 2}).status_code, 404)
        self.assertEqual(self.client.delete(self.url("school-grade-detail", gb)).status_code, 404)
        self.assertEqual(SchoolGrade.objects.get(pk=gb).value, 5)
        self.assertEqual(self.client.delete(self.url("school-grade-detail", ga)).status_code, 204)

    def test_extra_lesson_only_for_own_branch_class(self):
        self.login(self.adm)
        data = {"date": "2026-09-08", "period": self.periods[2]["id"]}
        r = self.client.post(self.url("school-lesson-list"), {"assignment": self.as_b_math["id"], **data})
        self.assertEqual(self.denied(r), (403, "branch_forbidden"))
        r = self.client.post(self.url("school-lesson-list"), {"assignment": self.as_a_math["id"], **data})
        self.assertEqual(r.status_code, 201, r.content)

    def test_generate_is_limited_to_own_branch(self):
        SchoolLesson.objects.all().delete()
        self.login(self.adm)
        r = self.client.post(self.url("school-lesson-generate"), WEEK)
        self.assertEqual((r.status_code, r.json()["created"]), (201, 1), r.content)
        self.assertEqual(set(SchoolLesson.objects.values_list("school_class_id", flat=True)), {self.a["id"]})
        r = self.client.post(self.url("school-lesson-generate"), {**WEEK, "school_class": self.b["id"]})
        self.assertEqual(r.status_code, 404, r.content)
        self.login(self.owner)  # egasi hamma filial uchun yaratadi
        r = self.client.post(self.url("school-lesson-generate"), WEEK)
        self.assertEqual((r.status_code, r.json()["created"]), (201, 1), r.content)
        self.assertEqual(SchoolLesson.objects.count(), 2)

    def test_owner_and_unassigned_admin_can_write_in_any_branch(self):
        free_admin = self.staff("adm_all", Role.ADMIN, None)
        for user in (self.owner, free_admin):
            self.login(user)
            r = self.client.put(self.url("school-lesson-attendance", self.lb),
                                {"default_status": "present"}, format="json")
            self.assertEqual(r.status_code, 200, (user.username, r.content))
        self.assertEqual(self.grade(self.sb, self.as_b_math).status_code, 201)
