import threading

from django.db import connection
from django.test import TransactionTestCase
from django.urls import reverse

from apps.audit.models import AuditLog
from apps.billing.models import Plan, Subscription
from apps.crm import services
from apps.crm.models import Guardian, Lead, Student
from apps.marketplace.models import Application, Listing
from apps.organizations.models import Branch, Organization
from apps.organizations.roles import Role
from tests.organizations.helpers import TenantTestCase


class CrmBase(TenantTestCase):
    def setUp(self):
        self.owner = self.make_user("owner")
        self.org = self.make_org("Nur Markaz", owner=self.owner)
        self.login(self.owner)
        self.branch = Branch.objects.filter(organization=self.org).first()

    def url(self, name, *args, org=None):
        return reverse(name, args=[(org or self.org).pk, *args])

    def student(self, **extra):
        data = {"first_name": "Ali", "last_name": "Valiyev", "phone": "+998 90 111-22-33"}
        data.update(extra)
        r = self.client.post(self.url("student-list"), data)
        self.assertEqual(r.status_code, 201, r.content)
        return r.json()

    def set_limit(self, students):
        plan = Subscription.objects.get(organization=self.org).plan
        Plan.objects.filter(pk=plan.pk).update(max_students=students)


class StudentTests(CrmBase):
    def test_create_normalizes_and_audits(self):
        d = self.student(status="archived")
        self.assertEqual(d["status"], "active")  # yaratishda holat majburan faol
        self.assertEqual(d["phone"], "+998901112233")
        self.assertTrue(AuditLog.objects.filter(action="student.created").exists())

    def test_validation(self):
        for data in ({"first_name": " "}, {"first_name": "A", "phone": "abc"},
                     {"first_name": "A", "birth_date": "2999-01-01"}):
            self.assertEqual(self.client.post(self.url("student-list"), data).status_code, 400, data)

    def test_branch_must_belong_to_org(self):
        other = self.make_org("Boshqa", owner=self.make_user("o2"))
        foreign = Branch.objects.filter(organization=other).first()
        self.assertEqual(self.client.post(self.url("student-list"),
                         {"first_name": "A", "branch": foreign.pk}).status_code, 400)
        self.assertEqual(self.client.post(self.url("student-list"),
                         {"first_name": "A", "branch": self.branch.pk}).status_code, 201)

    def test_list_filters_and_archive(self):
        a = self.student(first_name="Ali")
        self.student(first_name="Vali", phone="+998902223344")
        self.client.patch(self.url("student-detail", a["id"]), {"status": "archived"})
        names = lambda **p: [x["first_name"] for x in self.client.get(self.url("student-list"), p).json()["results"]]
        self.assertEqual(names(), ["Vali"])
        self.assertEqual(names(status="archived"), ["Ali"])
        self.assertEqual(names(q="vali"), ["Vali"])
        self.assertEqual(names(q="2223"), ["Vali"])

    def test_no_delete(self):
        a = self.student()
        self.assertEqual(self.client.delete(self.url("student-detail", a["id"])).status_code, 405)

    def test_limit_enforced_archived_not_counted(self):
        self.set_limit(2)
        a = self.student()
        self.student(first_name="B")
        r = self.client.post(self.url("student-list"), {"first_name": "C"})
        self.assertEqual(r.status_code, 403)
        self.assertEqual(self.error_code(r), "plan_limit_reached")
        self.client.patch(self.url("student-detail", a["id"]), {"status": "archived"})
        self.assertEqual(self.client.post(self.url("student-list"), {"first_name": "C"}).status_code, 201)
        # Arxivdan qaytarish ham limitga tushadi
        r = self.client.patch(self.url("student-detail", a["id"]), {"status": "active"})
        self.assertEqual(r.status_code, 403)

    def test_read_only_without_subscription(self):
        a = self.student()
        Subscription.objects.filter(organization=self.org).delete()
        self.assertEqual(self.client.get(self.url("student-list")).status_code, 200)
        r = self.client.patch(self.url("student-detail", a["id"]), {"note": "x"})
        self.assertEqual(r.status_code, 403)
        self.assertEqual(self.error_code(r), "subscription_inactive")

    def test_roles(self):
        self.student()
        acc, teacher, admin = (self.make_user(n) for n in ("acc", "teacher", "adm"))
        self.join(acc, self.org, Role.ACCOUNTANT)
        self.join(teacher, self.org, Role.TEACHER)
        self.join(admin, self.org, Role.ADMIN)
        self.login(acc)
        self.assertEqual(self.client.get(self.url("student-list")).status_code, 200)
        self.assertEqual(self.client.post(self.url("student-list"), {"first_name": "X"}).status_code, 403)
        self.login(teacher)
        self.assertEqual(self.client.get(self.url("student-list")).status_code, 403)
        self.login(admin)
        self.assertEqual(self.client.post(self.url("student-list"), {"first_name": "X"}).status_code, 201)

    def test_private_school_has_no_crm(self):
        Organization.objects.filter(pk=self.org.pk).update(type="private_school")
        r = self.client.get(self.url("student-list"))
        self.assertEqual(r.status_code, 403)
        self.assertEqual(self.error_code(r), "not_learning_center")

    def test_isolation(self):
        a = self.student()
        o2 = self.make_user("o2")
        other = self.make_org("Boshqa", owner=o2)
        self.login(o2)
        self.assertEqual(self.client.get(self.url("student-list", org=other)).json()["count"], 0)
        self.assertEqual(self.client.get(self.url("student-detail", a["id"], org=other)).status_code, 404)
        self.assertEqual(self.client.get(self.url("student-detail", a["id"])).status_code, 404)  # a'zo emas


class GuardianTests(CrmBase):
    def guardian(self, phone="+998909998877", **extra):
        r = self.client.post(self.url("guardian-list"), dict({"full_name": "Karim Valiyev", "phone": phone}, **extra))
        self.assertEqual(r.status_code, 201, r.content)
        return r.json()

    def test_duplicate_phone(self):
        self.guardian()
        r = self.client.post(self.url("guardian-list"), {"full_name": "Boshqa", "phone": "+998 90 999 88 77"})
        self.assertEqual(r.status_code, 409)
        self.assertEqual(self.error_code(r), "guardian_exists")

    def test_link_unlink_and_primary(self):
        s = self.student()
        g1, g2 = self.guardian(), self.guardian(phone="+998901010101", full_name="Nigora")
        url = self.url("student-guardian-link", s["id"])
        r = self.client.post(url, {"guardian": g1["id"], "relation": "father", "is_primary": True})
        self.assertEqual(r.status_code, 201, r.content)
        self.assertEqual(self.client.post(url, {"guardian": g1["id"]}).status_code, 409)
        self.client.post(url, {"guardian": g2["id"], "relation": "mother", "is_primary": True})
        d = self.client.get(self.url("student-detail", s["id"])).json()
        self.assertEqual([(x["full_name"], x["is_primary"]) for x in d["guardians"]],
                         [("Nigora", True), ("Karim Valiyev", False)])
        self.assertEqual(self.client.delete(self.url("student-guardian-unlink", s["id"], g2["id"])).status_code, 204)
        self.assertEqual(self.client.delete(self.url("student-guardian-unlink", s["id"], g2["id"])).status_code, 404)

    def test_shared_guardian_and_foreign_guardian(self):
        s1, s2 = self.student(), self.student(first_name="Vali")
        g = self.guardian()
        for s in (s1, s2):
            self.client.post(self.url("student-guardian-link", s["id"]), {"guardian": g["id"]})
        self.assertEqual(sorted(self.client.get(self.url("guardian-detail", g["id"])).json()["students"]),
                         sorted([s1["id"], s2["id"]]))
        o2 = self.make_user("o2")
        other = self.make_org("Boshqa", owner=o2)
        self.login(o2)
        fg = self.client.post(self.url("guardian-list", org=other),
                              {"full_name": "X", "phone": "+998911111111"}).json()
        self.login(self.owner)
        r = self.client.post(self.url("student-guardian-link", s1["id"]), {"guardian": fg["id"]})
        self.assertEqual(r.status_code, 404)


class LeadTests(CrmBase):
    def lead(self, **extra):
        data = {"name": "Dilnoza Karimova", "phone": "+998 93 123 45 67", "source": "phone"}
        data.update(extra)
        r = self.client.post(self.url("lead-list"), data)
        self.assertEqual(r.status_code, 201, r.content)
        return r.json()

    def test_create_and_duplicate_open_phone(self):
        d = self.lead()
        self.assertEqual(d["status"], "new")
        self.assertEqual(d["phone"], "+998931234567")
        r = self.client.post(self.url("lead-list"), {"name": "Boshqa", "phone": "+998931234567"})
        self.assertEqual(r.status_code, 409)
        self.assertEqual(self.error_code(r), "duplicate_lead")

    def test_status_flow_and_lost_reason(self):
        d = self.lead()
        u = self.url("lead-detail", d["id"])
        self.assertEqual(self.client.patch(u, {"status": "contacted"}).json()["status"], "contacted")
        self.assertEqual(self.client.patch(u, {"status": "converted"}).status_code, 400)
        self.assertEqual(self.client.patch(u, {"status": "lost"}).status_code, 400)  # sabab shart
        r = self.client.patch(u, {"status": "lost", "lost_reason": "Qimmat"})
        self.assertEqual(r.json()["status"], "lost")
        # Yo'qotilgach shu raqam bilan yangi mijoz ochish mumkin
        self.lead()
        self.assertEqual(self.client.patch(u, {"status": "new"}).status_code, 409)  # ochiq dublikat bor

    def test_assignee_must_be_member(self):
        outsider = self.make_user("outsider")
        r = self.client.post(self.url("lead-list"), {"name": "Ali", "phone": "+998901111111",
                                                       "assigned_to": outsider.pk})
        self.assertEqual(r.status_code, 400)
        r = self.client.post(self.url("lead-list"), {"name": "Ali", "phone": "+998901111111",
                                                       "assigned_to": self.owner.pk})
        self.assertEqual(r.status_code, 201)

    def test_convert_creates_student_once(self):
        d = self.lead()
        r = self.client.post(self.url("lead-convert", d["id"]), {})
        self.assertEqual(r.status_code, 201, r.content)
        s = r.json()
        self.assertEqual((s["first_name"], s["last_name"]), ("Dilnoza", "Karimova"))
        lead = Lead.objects.get(pk=d["id"])
        self.assertEqual(lead.status, "converted")
        self.assertEqual(lead.student_id, s["id"])
        self.assertEqual(self.client.post(self.url("lead-convert", d["id"]), {}).status_code, 409)
        self.assertEqual(self.client.patch(self.url("lead-detail", d["id"]), {"note": "x"}).status_code, 409)
        self.assertEqual(Student.objects.count(), 1)

    def test_convert_respects_student_limit_atomically(self):
        self.set_limit(0)
        d = self.lead()
        r = self.client.post(self.url("lead-convert", d["id"]), {})
        self.assertEqual(r.status_code, 403)
        self.assertEqual(Lead.objects.get(pk=d["id"]).status, "new")
        self.assertEqual(Student.objects.count(), 0)

    def test_lost_lead_cannot_convert(self):
        d = self.lead()
        self.client.patch(self.url("lead-detail", d["id"]), {"status": "lost", "lost_reason": "x"})
        self.assertEqual(self.client.post(self.url("lead-convert", d["id"]), {}).status_code, 409)

    def test_filters_and_roles(self):
        self.lead()
        self.lead(name="Boshqa", phone="+998944444444", source="walk_in")
        names = lambda **p: [x["name"] for x in self.client.get(self.url("lead-list"), p).json()["results"]]
        self.assertEqual(names(source="walk_in"), ["Boshqa"])
        self.assertEqual(names(q="2345"), ["Dilnoza Karimova"])
        acc = self.make_user("acc")
        self.join(acc, self.org, Role.ACCOUNTANT)
        self.login(acc)
        self.assertEqual(self.client.get(self.url("lead-list")).status_code, 403)


class ApplicationToLeadTests(CrmBase):
    def setUp(self):
        super().setUp()
        self.listing = Listing.objects.create(
            organization=self.org, kind="course", title="Ingliz tili", description="x",
            region="tashkent_city", phone="+998900000000", status="published")
        self.applicant = self.make_user("ariza")
        self.app = Application.objects.create(
            listing=self.listing, organization=self.org, applicant=self.applicant,
            name="Sardor", phone="+998 95 000 11 22", message="Narx qancha?")

    def test_creates_lead_once(self):
        u = self.url("application-to-lead", self.app.pk)
        r = self.client.post(u)
        self.assertEqual(r.status_code, 201, r.content)
        d = r.json()
        self.assertEqual((d["source"], d["interest"], d["note"], d["application"]),
                         ("marketplace", "Ingliz tili", "Narx qancha?", self.app.pk))
        r2 = self.client.post(u)
        self.assertEqual(r2.status_code, 200)
        self.assertEqual(r2.json()["id"], d["id"])
        self.assertEqual(Lead.objects.count(), 1)

    def test_foreign_application_not_found_and_roles(self):
        o2 = self.make_user("o2")
        other = self.make_org("Boshqa", owner=o2)
        self.login(o2)
        self.assertEqual(self.client.post(self.url("application-to-lead", self.app.pk, org=other)).status_code, 404)
        acc = self.make_user("acc")
        self.join(acc, self.org, Role.ACCOUNTANT)
        self.login(acc)
        self.assertEqual(self.client.post(self.url("application-to-lead", self.app.pk)).status_code, 403)

    def test_existing_open_lead_with_same_phone_conflicts(self):
        self.client.post(self.url("lead-list"), {"name": "Sardor", "phone": "+998950001122"})
        r = self.client.post(self.url("application-to-lead", self.app.pk))
        self.assertEqual(r.status_code, 409)


class ConcurrencyTests(TransactionTestCase):
    def test_student_limit_not_bypassed_by_parallel_requests(self):
        from django.contrib.auth import get_user_model
        from django.utils import timezone
        from datetime import timedelta

        user = get_user_model().objects.create_user("u", password="x")
        org = Organization.objects.create(name="O", type=Organization.Type.LEARNING_CENTER)
        plan = Plan.objects.create(code="p", name="P", price_monthly=1000, max_students=2)
        now = timezone.now()
        Subscription.objects.create(organization=org, plan=plan, status="trialing",
                                    trial_started_at=now, trial_ends_at=now + timedelta(days=14))
        results = []

        def worker(i):
            try:
                services.create_student(organization=org, user=user, data={"first_name": f"S{i}"})
                results.append("ok")
            except Exception as e:  # noqa: BLE001
                results.append(type(e).__name__)
            finally:
                connection.close()

        threads = [threading.Thread(target=worker, args=(i,)) for i in range(6)]
        [t.start() for t in threads]
        [t.join() for t in threads]
        self.assertEqual(results.count("ok"), 2, results)
        self.assertEqual(Student.objects.count(), 2)
