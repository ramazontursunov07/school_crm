"""Uy vazifalari va imtihonlar: filialga biriktirilgan xodim faqat o'z filiali ma'lumoti bilan ishlaydi.

(10-bosqich, 2-qadam, 3-qism.)
"""

from datetime import date

from apps.organizations.roles import Role
from apps.school.models import ClassEnrollment, SchoolExam, SchoolHomework
from tests.school.test_branch_isolation import MONDAY, BranchBase, ids, rows

DUE = "2026-09-14"


class HomeworkBranchBase(BranchBase):
    """A filialda uy vazifasi va imtihon (ha, ea), B filialda ham (hb, eb)."""

    def setUp(self):
        super().setUp()
        ClassEnrollment.objects.update(joined_on=date(2026, 9, 1))
        self.ha = self.homework(self.as_a_math)
        self.hb = self.homework(self.as_b_math)
        self.ea = self.exam(self.as_a_math)
        self.eb = self.exam(self.as_b_math)

    def homework(self, assignment, expect=201):
        r = self.client.post(self.url("school-homework-list"), {
            "assignment": assignment["id"], "title": "Mashq", "assigned_date": MONDAY, "due_date": DUE})
        self.assertEqual(r.status_code, expect, r.content)
        return r.json()

    def exam(self, assignment, expect=201, **extra):
        r = self.client.post(self.url("school-exam-list"), {
            "assignment": assignment["id"], "title": "Nazorat", "date": "2026-09-15", **extra})
        self.assertEqual(r.status_code, expect, r.content)
        return r.json()


class ReadTests(HomeworkBranchBase):
    def test_lists_show_only_own_branch(self):
        self.login(self.adm)
        self.assertEqual(ids(self.get("school-homework-list")), {self.ha["id"]})
        self.assertEqual(ids(self.get("school-exam-list")), {self.ea["id"]})
        self.assertEqual(rows(self.get("school-homework-list", school_class=self.b["id"])), [])
        self.assertEqual(rows(self.get("school-exam-list", school_class=self.b["id"])), [])
        self.login(self.owner)
        self.assertEqual(ids(self.get("school-homework-list")), {self.ha["id"], self.hb["id"]})
        self.assertEqual(ids(self.get("school-exam-list")), {self.ea["id"], self.eb["id"]})

    def test_unassigned_staff_and_director_see_everything(self):
        for user in (self.staff("adm_all", Role.ADMIN, None), self.staff("dir_a", Role.DIRECTOR, self.ba)):
            self.login(user)
            self.assertEqual(len(rows(self.get("school-homework-list"))), 2, user.username)
            self.assertEqual(len(rows(self.get("school-exam-list"))), 2, user.username)

    def test_other_branch_objects_are_404(self):
        self.login(self.adm)
        for name, pk in (("school-homework-detail", self.hb["id"]), ("school-homework-results", self.hb["id"]),
                         ("school-exam-detail", self.eb["id"]), ("school-exam-results", self.eb["id"]),
                         ("school-student-homework", self.sb["id"])):
            self.assertEqual(self.get(name, pk).status_code, 404, name)
        for name, pk in (("school-homework-detail", self.ha["id"]), ("school-homework-results", self.ha["id"]),
                         ("school-exam-detail", self.ea["id"]), ("school-exam-results", self.ea["id"]),
                         ("school-student-homework", self.sa["id"])):
            self.assertEqual(self.get(name, pk).status_code, 200, name)


class WriteTests(HomeworkBranchBase):
    def test_other_branch_homework_cannot_be_changed_or_marked(self):
        self.login(self.adm)
        self.assertEqual(self.client.patch(self.url("school-homework-detail", self.hb["id"]),
                                           {"title": "x"}).status_code, 404)
        self.assertEqual(self.client.delete(self.url("school-homework-detail", self.hb["id"])).status_code, 404)
        r = self.client.put(self.url("school-homework-results", self.hb["id"]),
                            {"default_status": "done"}, format="json")
        self.assertEqual(r.status_code, 404)
        self.assertEqual(SchoolHomework.objects.get(pk=self.hb["id"]).title, "Mashq")
        r = self.client.patch(self.url("school-homework-detail", self.ha["id"]), {"title": "Yangi"})
        self.assertEqual(r.status_code, 200, r.content)

    def test_other_branch_exam_cannot_be_changed_or_graded(self):
        self.login(self.adm)
        self.assertEqual(self.client.patch(self.url("school-exam-detail", self.eb["id"]),
                                           {"title": "x"}).status_code, 404)
        self.assertEqual(self.client.delete(self.url("school-exam-detail", self.eb["id"])).status_code, 404)
        r = self.client.put(self.url("school-exam-results", self.eb["id"]), {"records": []}, format="json")
        self.assertEqual(r.status_code, 404)
        self.assertEqual(SchoolExam.objects.get(pk=self.eb["id"]).title, "Nazorat")
        r = self.client.patch(self.url("school-exam-detail", self.ea["id"]), {"title": "Yangi"})
        self.assertEqual(r.status_code, 200, r.content)

    def test_creation_only_for_own_branch_class(self):
        self.login(self.adm)
        r = self.client.post(self.url("school-homework-list"), {
            "assignment": self.as_b_math["id"], "title": "Begona", "due_date": DUE})
        self.assertEqual(self.denied(r), (403, "branch_forbidden"))
        r = self.client.post(self.url("school-exam-list"), {
            "assignment": self.as_b_math["id"], "title": "Begona", "date": "2026-09-16"})
        self.assertEqual(self.denied(r), (403, "branch_forbidden"))
        self.homework(self.as_a_phys)
        self.assertEqual(SchoolHomework.objects.filter(school_class=self.b["id"]).count(), 1)

    def test_exam_classroom_must_be_in_own_branch(self):
        self.login(self.adm)
        r = self.client.post(self.url("school-exam-list"), {
            "assignment": self.as_a_phys["id"], "title": "Xona", "date": "2026-09-16",
            "classroom": self.room_b["id"]})
        self.assertEqual(self.denied(r), (403, "branch_forbidden"))
        r = self.client.patch(self.url("school-exam-detail", self.ea["id"]), {"classroom": self.room_b["id"]})
        self.assertEqual(self.denied(r), (403, "branch_forbidden"))
        r = self.client.patch(self.url("school-exam-detail", self.ea["id"]), {"classroom": self.room_a["id"]})
        self.assertEqual(r.status_code, 200, r.content)

    def test_owner_and_unassigned_admin_can_write_in_any_branch(self):
        for user in (self.owner, self.staff("adm_all", Role.ADMIN, None)):
            self.login(user)
            r = self.client.patch(self.url("school-homework-detail", self.hb["id"]), {"title": user.username})
            self.assertEqual(r.status_code, 200, (user.username, r.content))
            r = self.client.patch(self.url("school-exam-detail", self.eb["id"]), {"title": user.username})
            self.assertEqual(r.status_code, 200, (user.username, r.content))
