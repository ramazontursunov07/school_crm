import shutil
import tempfile
import threading
from datetime import date, timedelta
from unittest import mock

from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import connection
from django.test import TransactionTestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from apps.audit.models import AuditLog
from apps.billing.models import Subscription
from apps.crm import academic
from apps.crm.models import Assessment, Course, Enrollment, Grade, Group, Homework, Lesson, Material, Student
from apps.organizations.models import Organization
from apps.organizations.roles import Role
from tests.organizations.helpers import TenantTestCase

PDF = b"%PDF-1.4\n1 0 obj\n<< /Type /Catalog >>\nendobj\ntrailer\n<< /Root 1 0 R >>\n%%EOF\n"


class Base(TenantTestCase):
    def setUp(self):
        self.owner = self.make_user("owner")
        self.org = self.make_org("Nur Markaz", owner=self.owner)
        self.login(self.owner)
        self.teacher = self.make_user("teacher")
        self.join(self.teacher, self.org, Role.TEACHER)
        self.course = Course.objects.create(organization=self.org, name="Ingliz", price_monthly=1)
        self.group = self.make_group("G-1", self.teacher)
        self.other_group = self.make_group("G-2", self.make_user("t2"))
        self.ali = self.student_in(self.group, "Ali")
        self.vali = self.student_in(self.group, "Vali")
        self.today = timezone.localdate()

    def make_group(self, name, teacher=None):
        return Group.objects.create(organization=self.org, course=self.course, name=name,
                                    teacher=teacher, status="active")

    def student_in(self, group, name, joined=date(2026, 1, 1), left=None):
        s = Student.objects.create(organization=self.org, first_name=name)
        Enrollment.objects.create(group=group, student=s, joined_at=joined, left_at=left,
                                  status="left" if left else "active")
        return s

    def url(self, name, *args, org=None):
        return reverse(name, args=[(org or self.org).pk, *args])

    def assessment(self, group=None, expect=201, **extra):
        data = {"group": (group or self.group).pk, "title": "Unit 1", "date": str(self.today), "max_score": "100"}
        data.update(extra)
        r = self.client.post(self.url("assessment-list"), data)
        self.assertEqual(r.status_code, expect, r.content)
        return r.json()

    def grades(self, aid, records):
        return self.client.put(self.url("assessment-grades", aid), {"records": records}, format="json")


class AssessmentTests(Base):
    def test_create_validation_and_audit(self):
        d = self.assessment(kind="exam")
        self.assertEqual((d["kind"], d["group_name"]), ("exam", "G-1"))
        self.assertTrue(AuditLog.objects.filter(action="assessment.created").exists())
        for bad in ({"max_score": "0"}, {"max_score": "-5"}, {"title": " "}, {"kind": "zzz"}, {"date": "bad"}):
            self.assessment(expect=400, **bad)
        self.assessment(expect=404, group=Group(pk=999999))

    def test_foreign_org_group_rejected(self):
        o2 = self.make_user("o2")
        other = self.make_org("Boshqa", owner=o2)
        c = Course.objects.create(organization=other, name="C", price_monthly=1)
        g = Group.objects.create(organization=other, course=c, name="X", status="active")
        self.assessment(group=g, expect=404)

    def test_grades_flow_stats_and_clear(self):
        a = self.assessment()
        sheet = self.client.get(self.url("assessment-grades", a["id"])).json()
        self.assertEqual([(r["name"], r["score"]) for r in sheet["records"]], [("Ali", None), ("Vali", None)])
        r = self.grades(a["id"], [{"student": self.ali.pk, "score": "80"},
                                  {"student": self.vali.pk, "score": "60.5", "comment": "Yaxshi"}])
        self.assertEqual(r.status_code, 200, r.content)
        d = r.json()
        self.assertEqual((d["stats"]["graded"], d["stats"]["students"], d["stats"]["average_percent"]), (2, 2, 70.2))
        self.assertEqual((d["stats"]["min"], d["stats"]["max"]), ("60.50", "80.00"))
        self.assertEqual(d["records"][1]["comment"], "Yaxshi")
        r = self.grades(a["id"], [{"student": self.ali.pk, "score": None}])
        self.assertEqual(r.json()["stats"]["graded"], 1)
        self.assertEqual(Grade.objects.count(), 1)
        self.assertTrue(AuditLog.objects.filter(action="grades.saved").exists())

    def test_grade_validation(self):
        a = self.assessment(max_score="50")
        outsider = Student.objects.create(organization=self.org, first_name="Boshqa")
        late = self.student_in(self.group, "Keyin", joined=self.today + timedelta(days=3))
        for rec in ([{"student": self.ali.pk, "score": "51"}],
                    [{"student": self.ali.pk, "score": "-1"}],
                    [{"student": outsider.pk, "score": "10"}],
                    [{"student": late.pk, "score": "10"}],
                    [{"student": self.ali.pk, "score": "10"}, {"student": self.ali.pk, "score": "20"}],
                    [{"student": self.ali.pk, "score": "abc"}],
                    []):
            self.assertEqual(self.grades(a["id"], rec).status_code, 400, rec)
        self.assertEqual(Grade.objects.count(), 0)  # xato bo'lsa hech narsa yozilmaydi
        self.assertEqual(self.grades(a["id"], [{"student": self.ali.pk, "score": "50"}]).status_code, 200)

    def test_one_bad_record_rolls_back_whole_request(self):
        a = self.assessment(max_score="10")
        r = self.grades(a["id"], [{"student": self.ali.pk, "score": "5"}, {"student": self.vali.pk, "score": "99"}])
        self.assertEqual(r.status_code, 400)
        self.assertEqual(Grade.objects.count(), 0)

    def test_update_and_delete_rules(self):
        a = self.assessment()
        self.grades(a["id"], [{"student": self.ali.pk, "score": "90"}])
        u = self.url("assessment-detail", a["id"])
        r = self.client.patch(u, {"max_score": "80"})
        self.assertEqual((r.status_code, self.error_code(r)), (409, "max_score_below_grades"))
        self.assertEqual(self.client.patch(u, {"max_score": "120", "title": "Yangi"}).json()["title"], "Yangi")
        r = self.client.delete(u)
        self.assertEqual((r.status_code, self.error_code(r)), (409, "has_grades"))
        self.grades(a["id"], [{"student": self.ali.pk, "score": None}])
        self.assertEqual(self.client.delete(u).status_code, 204)

    def test_changing_date_checks_graded_students(self):
        a = self.assessment()
        self.grades(a["id"], [{"student": self.ali.pk, "score": "90"}])
        r = self.client.patch(self.url("assessment-detail", a["id"]), {"date": "2025-01-01"})
        self.assertEqual(r.status_code, 400)

    def test_list_filters_and_teacher_scope(self):
        mine = self.assessment(kind="quiz")
        other = self.assessment(group=self.other_group, title="Boshqa", date=str(self.today - timedelta(days=40)))
        r = self.client.get(self.url("assessment-list")).json()
        self.assertEqual(r["count"], 2)
        self.assertEqual(self.client.get(self.url("assessment-list"), {"kind": "quiz"}).json()["count"], 1)
        self.assertEqual(self.client.get(self.url("assessment-list"), {"group": self.other_group.pk}).json()["count"], 1)
        self.assertEqual(self.client.get(self.url("assessment-list"),
                                         {"from": str(self.today - timedelta(days=5))}).json()["count"], 1)
        self.assertEqual(self.client.get(self.url("assessment-list"), {"from": "bad"}).status_code, 400)
        self.login(self.teacher)
        r = self.client.get(self.url("assessment-list")).json()
        self.assertEqual([x["id"] for x in r["results"]], [mine["id"]])
        self.assertEqual(self.client.get(self.url("assessment-detail", other["id"])).status_code, 404)
        self.assertEqual(self.grades(other["id"], [{"student": self.ali.pk, "score": "1"}]).status_code, 404)
        self.assessment(group=self.other_group, expect=404)
        self.assessment(expect=201)  # o'z guruhiga mumkin

    def test_roles_and_isolation(self):
        a = self.assessment()
        acc = self.make_user("acc")
        self.join(acc, self.org, Role.ACCOUNTANT)
        self.login(acc)
        self.assertEqual(self.client.get(self.url("assessment-list")).status_code, 403)
        o2 = self.make_user("o2")
        other = self.make_org("Boshqa", owner=o2)
        self.login(o2)
        self.assertEqual(self.client.get(self.url("assessment-detail", a["id"], org=other)).status_code, 404)
        self.assertEqual(self.client.get(self.url("assessment-list", org=other)).json()["count"], 0)

    def test_read_only_without_subscription_and_private_school(self):
        a = self.assessment()
        Subscription.objects.filter(organization=self.org).delete()
        self.assertEqual(self.client.get(self.url("assessment-list")).status_code, 200)
        r = self.grades(a["id"], [{"student": self.ali.pk, "score": "1"}])
        self.assertEqual((r.status_code, self.error_code(r)), (403, "subscription_inactive"))
        Organization.objects.filter(pk=self.org.pk).update(type="private_school")
        self.assertEqual(self.client.get(self.url("assessment-list")).status_code, 403)

    def test_gradebook_and_student_grades(self):
        a1 = self.assessment(max_score="100")
        a2 = self.assessment(title="Unit 2", max_score="10", date=str(self.today - timedelta(days=1)))
        self.grades(a1["id"], [{"student": self.ali.pk, "score": "50"}, {"student": self.vali.pk, "score": "100"}])
        self.grades(a2["id"], [{"student": self.ali.pk, "score": "10"}])
        rows = self.client.get(self.url("group-gradebook", self.group.pk)).json()
        self.assertEqual([(r["name"], r["graded"], r["average_percent"]) for r in rows],
                         [("Vali", 1, 100.0), ("Ali", 2, 75.0)])
        rows = self.client.get(self.url("group-gradebook", self.group.pk),
                               {"from": str(self.today)}).json()
        self.assertEqual([(r["name"], r["average_percent"]) for r in rows], [("Vali", 100.0), ("Ali", 50.0)])
        g = self.client.get(self.url("student-grades", self.ali.pk)).json()
        self.assertEqual([(x["title"], x["percent"]) for x in g], [("Unit 1", 50.0), ("Unit 2", 100.0)])
        stranger = Student.objects.create(organization=self.org, first_name="Begona")
        self.login(self.teacher)
        self.assertEqual(self.client.get(self.url("student-grades", self.ali.pk)).status_code, 200)
        self.assertEqual(self.client.get(self.url("student-grades", stranger.pk)).status_code, 404)
        self.assertEqual(self.client.get(self.url("group-gradebook", self.other_group.pk)).status_code, 404)


class HomeworkTests(Base):
    def homework(self, expect=201, **extra):
        data = {"group": self.group.pk, "title": "1-mashq", "assigned_date": str(self.today),
                "due_date": str(self.today + timedelta(days=2))}
        data.update(extra)
        r = self.client.post(self.url("homework-list"), data)
        self.assertEqual(r.status_code, expect, r.content)
        return r.json()

    def results(self, hid, records):
        return self.client.put(self.url("homework-results", hid), {"records": records}, format="json")

    def test_create_validation(self):
        self.homework(max_score="5")
        self.homework(expect=400, due_date=str(self.today - timedelta(days=1)))
        self.homework(expect=400, title=" ")
        self.homework(expect=400, max_score="0")
        foreign = Lesson.objects.create(group=self.other_group, date=self.today, start_time="10:00", end_time="11:00")
        self.homework(expect=400, lesson=foreign.pk)
        own = Lesson.objects.create(group=self.group, date=self.today, start_time="10:00", end_time="11:00")
        self.assertEqual(self.homework(lesson=own.pk)["lesson"], own.pk)

    def test_results_flow(self):
        h = self.homework(max_score="10")
        r = self.results(h["id"], [{"student": self.ali.pk, "status": "done", "score": "9"},
                                   {"student": self.vali.pk, "status": "not_done", "comment": "Unutgan"}])
        self.assertEqual(r.status_code, 200, r.content)
        d = r.json()
        self.assertEqual((d["done"], d["not_done"], d["partial"], d["unchecked"]), (1, 1, 0, 0))
        self.results(h["id"], [{"student": self.vali.pk, "status": "partial", "score": "4"}])
        d = self.client.get(self.url("homework-results", h["id"])).json()
        self.assertEqual((d["done"], d["partial"], d["not_done"]), (1, 1, 0))
        self.assertTrue(AuditLog.objects.filter(action="homework.checked").exists())

    def test_results_validation(self):
        h = self.homework(max_score="10")
        nomax = self.homework(title="Ballsiz")
        outsider = Student.objects.create(organization=self.org, first_name="Boshqa")
        for hid, rec in ((h["id"], [{"student": self.ali.pk, "status": "done", "score": "11"}]),
                         (h["id"], [{"student": self.ali.pk, "status": "zzz"}]),
                         (h["id"], [{"student": outsider.pk, "status": "done"}]),
                         (nomax["id"], [{"student": self.ali.pk, "status": "done", "score": "5"}])):
            self.assertEqual(self.results(hid, rec).status_code, 400, rec)
        self.assertEqual(self.results(nomax["id"], [{"student": self.ali.pk, "status": "done"}]).status_code, 200)

    def test_update_delete_rules_and_scope(self):
        h = self.homework(max_score="10")
        self.results(h["id"], [{"student": self.ali.pk, "status": "done", "score": "9"}])
        u = self.url("homework-detail", h["id"])
        r = self.client.patch(u, {"max_score": "5"})
        self.assertEqual((r.status_code, self.error_code(r)), (409, "max_score_below_grades"))
        self.assertEqual(self.client.patch(u, {"due_date": str(self.today + timedelta(days=9))}).status_code, 200)
        self.assertEqual(self.client.patch(u, {"due_date": str(self.today - timedelta(days=9))}).status_code, 400)
        r = self.client.delete(u)
        self.assertEqual((r.status_code, self.error_code(r)), (409, "has_results"))
        free = self.homework(title="Bo'sh")
        self.assertEqual(self.client.delete(self.url("homework-detail", free["id"])).status_code, 204)
        # o'qituvchi
        foreign = Homework.objects.create(group=self.other_group, title="B", assigned_date=self.today,
                                          due_date=self.today)
        self.login(self.teacher)
        self.assertEqual(self.client.get(self.url("homework-list")).json()["count"], 1)
        self.assertEqual(self.client.get(self.url("homework-detail", foreign.pk)).status_code, 404)
        self.assertEqual(self.results(foreign.pk, [{"student": self.ali.pk, "status": "done"}]).status_code, 404)
        self.homework(expect=201)
        self.homework(expect=404, group=self.other_group.pk)

    def test_accountant_blocked(self):
        acc = self.make_user("acc")
        self.join(acc, self.org, Role.ACCOUNTANT)
        self.login(acc)
        self.assertEqual(self.client.get(self.url("homework-list")).status_code, 403)


class MaterialTests(Base):
    def setUp(self):
        super().setUp()
        self.media = tempfile.mkdtemp()
        p = override_settings(MEDIA_ROOT=self.media)
        p.enable()
        self.addCleanup(p.disable)
        self.addCleanup(shutil.rmtree, self.media, True)

    def upload(self, name="dars.pdf", content=PDF, group=None, expect=201, **extra):
        data = {"group": (group or self.group).pk, "title": "Konspekt", "file": SimpleUploadedFile(name, content)}
        data.update(extra)
        r = self.client.post(self.url("material-list"), data, format="multipart")
        self.assertEqual(r.status_code, expect, r.content)
        return r.json()

    def test_link_material(self):
        r = self.client.post(self.url("material-list"),
                             {"group": self.group.pk, "title": "Video", "link": "https://youtu.be/x"}, format="json")
        self.assertEqual(r.status_code, 201, r.content)
        self.assertFalse(r.json()["has_file"])
        for bad in ({"link": "javascript:alert(1)"}, {"link": "ftp://x.uz/a"}, {"link": ""}, {"title": " ", "link": "https://a.uz"}):
            data = {"group": self.group.pk, "title": "T"}
            data.update(bad)
            self.assertEqual(self.client.post(self.url("material-list"), data, format="json").status_code, 400, bad)

    def test_file_upload_download_delete(self):
        m = self.upload()
        self.assertEqual((m["file_name"], m["has_file"], m["file_size"]), ("dars.pdf", True, len(PDF)))
        obj = Material.objects.get(pk=m["id"])
        self.assertRegex(obj.file_path, r"^crm/org_\d+/materials/[0-9a-f]{32}\.pdf$")
        r = self.client.get(self.url("material-download", m["id"]))
        self.assertEqual(r.status_code, 200)
        self.assertIn("attachment", r["Content-Disposition"])
        self.assertEqual(r["X-Content-Type-Options"], "nosniff")
        self.assertEqual(b"".join(r.streaming_content), PDF)
        with self.captureOnCommitCallbacks(execute=True):
            self.assertEqual(self.client.delete(self.url("material-detail", m["id"])).status_code, 204)
        from django.core.files.storage import default_storage
        self.assertFalse(default_storage.exists(obj.file_path))

    def test_rejects_bad_files(self):
        self.upload(name="x.exe", content=b"MZ\x90", expect=400)
        self.upload(name="fake.pdf", content=b"<html>hi</html>", expect=400)
        self.upload(name="a.php.pdf", content=PDF, expect=400)
        self.assertEqual(Material.objects.count(), 0)
        r = self.client.post(self.url("material-list"), {"group": self.group.pk, "title": "T"}, format="multipart")
        self.assertEqual(r.status_code, 400)

    def test_scope_isolation_and_roles(self):
        mine = self.upload()
        other = self.upload(group=self.other_group)
        self.login(self.teacher)
        self.assertEqual(self.client.get(self.url("material-list")).json()["count"], 1)
        self.assertEqual(self.client.get(self.url("material-download", other["id"])).status_code, 404)
        self.assertEqual(self.client.get(self.url("material-download", mine["id"])).status_code, 200)
        self.upload(group=self.other_group, expect=404)
        self.assertEqual(self.client.patch(self.url("material-detail", mine["id"]), {"title": "Yangi"}).json()["title"], "Yangi")
        o2 = self.make_user("o2")
        foreign_org = self.make_org("Boshqa", owner=o2)
        self.login(o2)
        self.assertEqual(self.client.get(self.url("material-download", mine["id"], org=foreign_org)).status_code, 404)

    def test_cannot_remove_last_content_and_link_has_no_download(self):
        r = self.client.post(self.url("material-list"),
                             {"group": self.group.pk, "title": "V", "link": "https://a.uz"}, format="json").json()
        self.assertEqual(self.client.patch(self.url("material-detail", r["id"]), {"link": ""}).status_code, 400)
        self.assertEqual(self.client.get(self.url("material-download", r["id"])).status_code, 404)

    def test_per_group_limit(self):
        with mock.patch.object(academic, "MAX_MATERIALS_PER_GROUP", 1):
            self.upload()
            r = self.client.post(self.url("material-list"),
                                 {"group": self.group.pk, "title": "V", "link": "https://a.uz"}, format="json")
            self.assertEqual((r.status_code, self.error_code(r)), (409, "material_limit"))


class ConcurrentMaterialTests(TransactionTestCase):
    def test_parallel_creates_cannot_exceed_group_limit(self):
        from django.contrib.auth import get_user_model

        user = get_user_model().objects.create_user("u", password="x")
        org = Organization.objects.create(name="O", type=Organization.Type.LEARNING_CENTER)
        course = Course.objects.create(organization=org, name="C", price_monthly=1)
        group = Group.objects.create(organization=org, course=course, name="G", status="active")
        results = []

        def worker(i):
            try:
                academic.create_material(group=group, user=user, data={"title": f"M{i}", "link": "https://a.uz"})
                results.append("ok")
            except Exception as e:  # noqa: BLE001
                results.append(type(e).__name__)
            finally:
                connection.close()

        with mock.patch.object(academic, "MAX_MATERIALS_PER_GROUP", 2):
            threads = [threading.Thread(target=worker, args=(i,)) for i in range(6)]
            [t.start() for t in threads]
            [t.join() for t in threads]
        self.assertEqual(results.count("ok"), 2, results)
        self.assertEqual(Material.objects.count(), 2)
