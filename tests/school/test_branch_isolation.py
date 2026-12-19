"""Maktab moduli: filialga biriktirilgan xodim faqat o'z filiali ma'lumotini ko'radi va o'zgartiradi.

(10-bosqich, 2-qadam, 1-qism: sinflar, o'qituvchi biriktirish, o'quvchilar, qabul (sinfga joylash), xonalar, dars jadvali.)
"""

from apps.organizations.models import Branch
from apps.organizations.roles import Role
from apps.school.models import SchoolStudent
from tests.school.test_timetable import TT

MONDAY = "2026-09-07"  # o'quv yili boshlangan haftaning dushanbasi


def rows(r):
    assert r.status_code == 200, r.content
    body = r.json()
    return body["results"] if isinstance(body, dict) and "results" in body else body


def ids(r):
    return {x["id"] for x in rows(r)}


class BranchBase(TT):
    """Ikki filial: A (asosiy) va B. A sinfi/A o'quvchisi/A xonasi A filialida, B nusxalari B filialida."""

    def setUp(self):
        super().setUp()
        self.ba = Branch.objects.get(organization=self.org)
        self.bb = Branch.objects.create(organization=self.org, name="B filial")
        for klass, branch in ((self.a, self.ba), (self.b, self.bb)):
            r = self.client.patch(self.url("school-class-detail", klass["id"]), {"branch": branch.pk})
            self.assertEqual(r.status_code, 200, r.content)
        self.sa = self.student("Ali", "A-filial", self.ba)
        self.sb = self.student("Bobur", "B-filial", self.bb)
        self.enroll(self.sa, self.a)
        self.enroll(self.sb, self.b)
        self.room_a = self.room("A-xona", branch=self.ba.pk)
        self.room_b = self.room("B-xona", branch=self.bb.pk)
        self.entry_a = self.put(self.as_a_math, 0, 1)
        self.entry_b = self.put(self.as_b_math, 0, 2)
        self.adm = self.staff("adm_a", Role.ADMIN, self.ba)

    def student(self, first, last, branch=None, expect=201, **extra):
        data = {"first_name": first, "last_name": last, "birth_date": "2018-03-10", **extra}
        if branch is not None:
            data["branch"] = branch.pk
        r = self.client.post(self.url("school-student-list"), data)
        self.assertEqual(r.status_code, expect, r.content)
        return r.json()

    def enroll(self, student, klass, expect=201):
        r = self.client.post(self.url("school-student-enroll", student["id"]), {"school_class": klass["id"]})
        self.assertEqual(r.status_code, expect, r.content)
        return r

    def staff(self, name, role, branch):
        user = self.make_user(name)
        self.join(user, self.org, role, branch=branch)
        return user

    def get(self, name, *args, **params):
        return self.client.get(self.url(name, *args), params)

    def denied(self, r):
        return (r.status_code, self.error_code(r))


class ReadIsolationTests(BranchBase):
    def test_lists_show_only_own_branch(self):
        self.login(self.adm)
        self.assertEqual(ids(self.get("school-class-list")), {self.a["id"]})
        self.assertEqual(ids(self.get("school-student-list")), {self.sa["id"]})
        self.assertEqual(ids(self.get("school-classroom-list")), {self.room_a["id"]})
        self.assertEqual(ids(self.get("school-assignment-list")), {self.as_a_math["id"], self.as_a_phys["id"]})
        self.assertEqual(ids(self.get("school-timetable-list")), {self.entry_a["id"]})
        self.assertEqual(ids(self.get("school-class-students", self.a["id"])), {self.sa["id"]})
        # boshqa filialni so'rov parametri bilan ochib bo'lmaydi
        self.assertEqual(rows(self.get("school-student-list", branch=self.bb.pk)), [])
        self.assertEqual(rows(self.get("school-class-list", branch=self.bb.pk)), [])

    def test_owner_and_unassigned_staff_see_everything(self):
        free_admin = self.staff("adm_all", Role.ADMIN, None)
        director = self.staff("dir_a", Role.DIRECTOR, self.ba)  # direktor filialga qaramay butun tashkilot bilan
        for user in (self.owner, free_admin, director):
            self.login(user)
            self.assertEqual(ids(self.get("school-class-list")), {self.a["id"], self.b["id"]}, user.username)
            self.assertEqual(ids(self.get("school-student-list")), {self.sa["id"], self.sb["id"]}, user.username)
            self.assertEqual(len(rows(self.get("school-classroom-list"))), 2, user.username)

    def test_other_branch_objects_are_404(self):
        self.login(self.adm)
        for name, pk in (("school-class-detail", self.b["id"]), ("school-class-plan", self.b["id"]),
                         ("school-class-assignments", self.b["id"]), ("school-class-students", self.b["id"]),
                         ("school-assignment-detail", self.as_b_math["id"]),
                         ("school-student-detail", self.sb["id"]), ("school-student-enrollments", self.sb["id"]),
                         ("school-classroom-detail", self.room_b["id"]),
                         ("school-timetable-detail", self.entry_b["id"])):
            self.assertEqual(self.get(name, pk).status_code, 404, name)
        for name, pk in (("school-class-detail", self.a["id"]), ("school-class-plan", self.a["id"]),
                         ("school-student-detail", self.sa["id"]), ("school-classroom-detail", self.room_a["id"]),
                         ("school-timetable-detail", self.entry_a["id"])):
            self.assertEqual(self.get(name, pk).status_code, 200, name)

    def test_teacher_load_counts_only_own_branch_classes(self):
        by_teacher = lambda r: {x["teacher"]: x for x in rows(r)}  # noqa: E731
        self.assertEqual(by_teacher(self.get("school-teacher-load"))[self.t1.pk]["classes"], 2)
        self.login(self.adm)
        self.assertEqual(by_teacher(self.get("school-teacher-load"))[self.t1.pk]["classes"], 1)

    def test_week_schedule_and_coverage_hide_other_branch(self):
        self.login(self.adm)
        week = self.get("school-timetable-week", school_class=self.b["id"]).json()
        self.assertEqual([e for d in week["days"] for e in d["entries"]], [])
        week = self.get("school-timetable-week", teacher=self.t1.pk).json()  # t1 ikkala filialda dars beradi
        self.assertEqual({e["id"] for d in week["days"] for e in d["entries"]}, {self.entry_a["id"]})
        day = rows(self.get("school-timetable-schedule", **{"from": MONDAY, "to": MONDAY}))[0]
        self.assertEqual({lesson["id"] for lesson in day["lessons"]}, {self.entry_a["id"]})
        self.assertEqual({c["school_class"] for c in rows(self.get("school-timetable-coverage"))}, {self.a["id"]})
        self.assertEqual(self.get("school-timetable-coverage", school_class=self.b["id"]).status_code, 404)
        self.assertEqual(self.get("school-timetable-schedule", school_class=self.b["id"]).status_code, 404)
        self.login(self.owner)
        day = rows(self.get("school-timetable-schedule", **{"from": MONDAY, "to": MONDAY}))[0]
        self.assertEqual(len(day["lessons"]), 2)

    def test_branchless_records_hidden_from_branch_staff(self):
        loose_class = self.klass(self.y, self.l5, "V")  # filialsiz
        loose_student = self.student("Filialsiz", "O'quvchi")
        self.login(self.adm)
        self.assertNotIn(loose_class["id"], ids(self.get("school-class-list")))
        self.assertNotIn(loose_student["id"], ids(self.get("school-student-list")))
        self.assertEqual(self.get("school-class-detail", loose_class["id"]).status_code, 404)


class WriteIsolationTests(BranchBase):
    def test_other_branch_cannot_be_modified_or_deleted(self):
        self.login(self.adm)
        c = self.client
        self.assertEqual(c.patch(self.url("school-student-detail", self.sb["id"]), {"note": "x"}).status_code, 404)
        self.assertEqual(c.patch(self.url("school-class-detail", self.b["id"]), {"capacity": 5}).status_code, 404)
        self.assertEqual(c.delete(self.url("school-class-detail", self.b["id"])).status_code, 404)
        self.assertEqual(c.patch(self.url("school-classroom-detail", self.room_b["id"]), {"name": "x"}).status_code, 404)
        self.assertEqual(c.delete(self.url("school-classroom-detail", self.room_b["id"])).status_code, 404)
        self.assertEqual(c.delete(self.url("school-timetable-detail", self.entry_b["id"])).status_code, 404)
        self.assertEqual(c.patch(self.url("school-assignment-detail", self.as_b_math["id"]),
                                 {"teacher": self.t2.pk}).status_code, 404)
        self.assertEqual(c.post(self.url("school-class-assignments", self.b["id"]),
                                {"subject": self.phys["id"], "teacher": self.t2.pk}).status_code, 404)
        self.assertEqual(c.post(self.url("school-student-guardians", self.sb["id"]),
                                {"full_name": "Begona ota", "phone": "+998901234567"}).status_code, 404)
        self.assertEqual(c.post(self.url("school-student-enroll", self.sb["id"]),
                                {"school_class": self.a["id"]}).status_code, 404)
        self.assertEqual(SchoolStudent.objects.get(pk=self.sb["id"]).note, "")
        self.login(self.owner)
        self.assertEqual(self.get("school-class-detail", self.b["id"]).json()["capacity"], None)

    def test_creation_defaults_to_own_branch_and_rejects_other_branch(self):
        self.login(self.adm)
        own = self.student("Yangi", "O'quvchi")
        self.assertEqual(own["branch"], self.ba.pk)
        self.student("Boshqa", "Filial", self.bb, expect=403)
        r = self.client.post(self.url("school-student-list"), {
            "first_name": "B", "last_name": "Sinf", "birth_date": "2018-03-10", "school_class": self.b["id"]})
        self.assertEqual(self.denied(r), (403, "branch_forbidden"))
        c = self.client.post(self.url("school-class-list"), {"year": self.y["id"], "level": self.l5["id"],
                                                             "section": "V"})
        self.assertEqual((c.status_code, c.json()["branch"]), (201, self.ba.pk))
        r = self.client.post(self.url("school-class-list"), {"year": self.y["id"], "level": self.l5["id"],
                                                             "section": "G", "branch": self.bb.pk})
        self.assertEqual(self.denied(r), (403, "branch_forbidden"))
        room = self.client.post(self.url("school-classroom-list"), {"name": "Yangi xona"})
        self.assertEqual((room.status_code, room.json()["branch"]), (201, self.ba.pk))
        r = self.client.post(self.url("school-classroom-list"), {"name": "B xonasi 2", "branch": self.bb.pk})
        self.assertEqual(self.denied(r), (403, "branch_forbidden"))

    def test_cannot_move_own_records_to_another_branch(self):
        self.login(self.adm)
        for name, pk, own in (("school-student-detail", self.sa["id"], "note"),
                              ("school-class-detail", self.a["id"], "capacity"),
                              ("school-classroom-detail", self.room_a["id"], "capacity")):
            u = self.url(name, pk)
            self.assertEqual(self.denied(self.client.patch(u, {"branch": self.bb.pk})), (403, "branch_forbidden"), name)
            self.assertEqual(self.denied(self.client.patch(u, {"branch": None})), (403, "branch_forbidden"), name)
            self.assertEqual(self.client.patch(u, {own: "5" if own == "capacity" else "ok"}).status_code, 200, name)
        self.login(self.owner)
        self.assertEqual(self.get("school-student-detail", self.sa["id"]).json()["branch"], self.ba.pk)
        self.assertEqual(self.get("school-class-detail", self.a["id"]).json()["branch"], self.ba.pk)

    def test_enroll_and_transfer_only_into_own_branch_classes(self):
        self.login(self.adm)
        fresh = self.student("Yangi", "Talaba")
        self.assertEqual(self.denied(self.enroll(fresh, self.b, expect=403)), (403, "branch_forbidden"))
        self.enroll(fresh, self.a)
        r = self.client.post(self.url("school-student-transfer", self.sa["id"]), {"school_class": self.b["id"]})
        self.assertEqual(self.denied(r), (403, "branch_forbidden"))
        self.assertEqual(len(rows(self.get("school-student-enrollments", self.sa["id"]))), 1)

    def test_timetable_writes_stay_in_own_branch(self):
        self.login(self.adm)
        slot = {"weekday": 1, "period": self.periods[0]["id"]}
        r = self.client.post(self.url("school-timetable-list"), {"assignment": self.as_b_math["id"], **slot})
        self.assertEqual(self.denied(r), (403, "branch_forbidden"))
        r = self.client.post(self.url("school-timetable-list"),
                             {"assignment": self.as_a_math["id"], "classroom": self.room_b["id"], **slot})
        self.assertEqual(self.denied(r), (403, "branch_forbidden"))
        r = self.client.post(self.url("school-timetable-list"),
                             {"assignment": self.as_a_math["id"], "classroom": self.room_a["id"], **slot})
        self.assertEqual(r.status_code, 201, r.content)
        r = self.client.patch(self.url("school-timetable-detail", self.entry_a["id"]), {"classroom": self.room_b["id"]})
        self.assertEqual(self.denied(r), (403, "branch_forbidden"))
        r = self.client.patch(self.url("school-timetable-detail", self.entry_a["id"]), {"classroom": self.room_a["id"]})
        self.assertEqual(r.status_code, 200, r.content)

    def test_teacher_conflict_is_still_detected_across_branches(self):
        """t1 B filialda 0-kun 2-darsda band: A filial xodimi uni o'sha vaqtga qo'ya olmaydi (to'qnashuv)."""
        self.login(self.adm)
        r = self.client.post(self.url("school-timetable-list"), {
            "assignment": self.as_a_math["id"], "weekday": 0, "period": self.periods[1]["id"]})
        self.assertEqual(r.status_code, 409, r.content)
