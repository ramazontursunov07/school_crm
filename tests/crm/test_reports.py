from datetime import timedelta
from decimal import Decimal

from django.urls import reverse
from django.utils import timezone

from apps.crm.models import (
    Attendance,
    Course,
    Enrollment,
    Expense,
    Group,
    Lead,
    Lesson,
    Student,
    TuitionPayment,
)
from apps.organizations.models import Branch, Membership, Organization
from apps.organizations.roles import Role
from tests.organizations.helpers import TenantTestCase

D = Decimal


class Base(TenantTestCase):
    def setUp(self):
        self.owner = self.make_user("owner")
        self.org = self.make_org("Nur Markaz", owner=self.owner)
        self.login(self.owner)
        self.today = timezone.localdate()
        self.b1 = Branch.objects.create(organization=self.org, name="Chilonzor")
        self.b2 = Branch.objects.create(organization=self.org, name="Yunusobod")
        self.course = Course.objects.create(organization=self.org, name="Ingliz", price_monthly=D("100000"))
        self.g1 = Group.objects.create(organization=self.org, course=self.course, name="A-1", status="active",
                                       branch=self.b1, capacity=10)
        self.g2 = Group.objects.create(organization=self.org, course=self.course, name="B-1", status="active",
                                       branch=self.b2)
        self.g0 = Group.objects.create(organization=self.org, course=self.course, name="Z-0", status="planned")

    def url(self, name, *args, org=None):
        return reverse(name, args=[(org or self.org).pk, *args])

    def student(self, name, group=None, branch=None, status="active", months=1):
        s = Student.objects.create(organization=self.org, first_name=name, branch=branch, status=status)
        if group:
            Enrollment.objects.create(group=group, student=s, joined_at=self.today.replace(day=1) - timedelta(days=30 * months))
        return s

    def pay(self, student, group, amount, status="valid"):
        return TuitionPayment.objects.create(
            organization=self.org, student=student, group=group, amount=D(amount), paid_at=self.today, status=status,
            voided_at=timezone.now() if status == "voided" else None)

    def expense(self, amount, branch=None, status="valid"):
        return Expense.objects.create(organization=self.org, branch=branch, amount=D(amount), spent_at=self.today,
                                      status=status, voided_at=timezone.now() if status == "voided" else None)

    def get(self, name, **params):
        return self.client.get(self.url(name), params)

    def as_role(self, name, role, branch=None):
        u = self.make_user(name)
        self.join(u, self.org, role)
        if branch:
            Membership.objects.filter(user=u, organization=self.org).update(branch=branch)
        self.login(u)
        return u


class OverviewTests(Base):
    def test_counts_and_branch_filter(self):
        self.student("A", self.g1, self.b1)
        self.student("B", self.g1, self.b1, status="paused")
        self.student("C", self.g2, self.b2, status="archived")
        self.student("D", None, None)
        d = self.get("report-overview").json()
        self.assertEqual(d["students"], {"active": 2, "paused": 1, "archived": 1, "new_in_period": 4})
        self.assertEqual(d["groups"], {"active": 2, "planned": 1})
        self.assertIsNone(d["branch"])
        d = self.get("report-overview", branch=self.b1.pk).json()
        self.assertEqual((d["students"]["active"], d["students"]["paused"], d["groups"]["active"], d["branch"]),
                         (1, 1, 1, self.b1.pk))

    def test_new_students_respect_period(self):
        s = self.student("Eski", self.g1, self.b1)
        Student.objects.filter(pk=s.pk).update(created_at=timezone.now() - timedelta(days=90))
        self.student("Yangi", self.g1, self.b1)
        self.assertEqual(self.get("report-overview").json()["students"]["new_in_period"], 1)
        r = self.get("report-overview", **{"from": str(self.today - timedelta(days=120)), "to": str(self.today)}).json()
        self.assertEqual(r["students"]["new_in_period"], 2)

    def test_finance_numbers_by_branch(self):
        a = self.student("A", self.g1, self.b1)
        b = self.student("B", self.g2, self.b2)
        self.pay(a, self.g1, "300000")
        self.pay(b, self.g2, "200000")
        self.pay(b, self.g2, "999", status="voided")
        self.expense("50000", self.b1)
        self.expense("70000", self.b2)
        self.expense("1000", None)
        self.expense("5", self.b1, status="voided")
        f = self.get("report-overview").json()["finance"]
        self.assertEqual((f["income"], f["expense"], f["net"]), ("500000.00", "121000.00", "379000.00"))
        f = self.get("report-overview", branch=self.b1.pk).json()["finance"]
        self.assertEqual((f["income"], f["expense"], f["net"]), ("300000.00", "50000.00", "250000.00"))

    def test_debt_by_branch(self):
        a = self.student("A", self.g1, self.b1, months=0)  # 1 oy: 100 000
        self.student("B", self.g2, self.b2, months=0)
        f = self.get("report-overview", branch=self.b1.pk).json()["finance"]
        total = self.get("report-overview").json()["finance"]
        self.assertGreater(D(total["debt"]), D(f["debt"]))
        self.assertGreater(D(f["debt"]), 0)
        self.pay(a, self.g1, "100000000")
        self.assertEqual(self.get("report-overview", branch=self.b1.pk).json()["finance"]["debt"], "0.00")

    def test_attendance_rate_and_cancelled_excluded(self):
        s1, s2 = self.student("A", self.g1, self.b1), self.student("B", self.g1, self.b1)
        lesson = Lesson.objects.create(group=self.g1, date=self.today, start_time="10:00", end_time="11:00", status="held")
        Attendance.objects.create(lesson=lesson, student=s1, status="present")
        Attendance.objects.create(lesson=lesson, student=s2, status="absent")
        cancelled = Lesson.objects.create(group=self.g1, date=self.today, start_time="12:00", end_time="13:00", status="cancelled")
        Attendance.objects.create(lesson=cancelled, student=s2, status="absent")
        d = self.get("report-overview").json()["attendance"]
        self.assertEqual((d["present"], d["absent"], d["rate"]), (1, 1, 50.0))
        self.assertIsNone(self.get("report-overview", branch=self.b2.pk).json()["attendance"]["rate"])

    def test_validation(self):
        self.assertEqual(self.get("report-overview", branch="abc").status_code, 400)
        self.assertEqual(self.get("report-overview", branch=999999).status_code, 400)
        self.assertEqual(self.get("report-overview", **{"from": "2026-05-02", "to": "2026-05-01"}).status_code, 400)
        self.assertEqual(self.get("report-overview", **{"from": "2020-01-01", "to": "2026-01-01"}).status_code, 400)
        self.assertEqual(self.get("report-overview", **{"from": "bad"}).status_code, 400)
        other = self.make_org("Boshqa", owner=self.make_user("o2"))
        foreign = Branch.objects.filter(organization=other).first()
        self.assertEqual(self.get("report-overview", branch=foreign.pk).status_code, 400)

    def test_default_period_is_current_month(self):
        d = self.get("report-overview").json()
        self.assertEqual(d["period"], {"from": str(self.today.replace(day=1)), "to": str(self.today)})


class RoleTests(Base):
    def test_admin_sees_operations_but_not_money(self):
        self.as_role("adm", Role.ADMIN)
        d = self.get("report-overview").json()
        self.assertIsNone(d["finance"])
        self.assertEqual(self.get("report-leads").status_code, 200)
        g = self.get("report-groups").json()["groups"]
        self.assertTrue(all(x["debt"] is None for x in g))
        self.assertEqual(self.get("report-branches").status_code, 403)

    def test_accountant_sees_money(self):
        self.as_role("acc", Role.ACCOUNTANT)
        self.assertIsNotNone(self.get("report-overview").json()["finance"])
        self.assertEqual(self.get("report-branches").status_code, 200)
        self.assertIsNotNone(self.get("report-groups").json()["groups"][0]["debt"])

    def test_teacher_has_no_access(self):
        self.as_role("tch", Role.TEACHER)
        for name in ("report-overview", "report-branches", "report-leads", "report-groups"):
            self.assertEqual(self.get(name).status_code, 403, name)

    def test_branch_bound_staff_is_locked_to_own_branch(self):
        a = self.student("A", self.g1, self.b1)
        b = self.student("B", self.g2, self.b2)
        self.pay(a, self.g1, "100")
        self.pay(b, self.g2, "900")
        self.as_role("acc1", Role.ACCOUNTANT, branch=self.b1)
        d = self.get("report-overview").json()
        self.assertEqual((d["branch"], d["students"]["active"], d["finance"]["income"]), (self.b1.pk, 1, "100.00"))
        self.assertEqual(self.get("report-overview", branch=self.b1.pk).status_code, 200)
        r = self.get("report-overview", branch=self.b2.pk)
        self.assertEqual((r.status_code, self.error_code(r)), (403, "branch_forbidden"))
        rows = self.get("report-branches").json()["branches"]
        self.assertEqual([x["branch"] for x in rows], [self.b1.pk])
        self.assertEqual([x["name"] for x in self.get("report-groups").json()["groups"]], ["A-1"])

    def test_owner_and_director_with_branch_still_see_everything(self):
        Membership.objects.filter(user=self.owner, organization=self.org).update(branch=self.b1)
        self.assertEqual(len(self.get("report-branches").json()["branches"]), 4)
        self.assertIsNone(self.get("report-overview").json()["branch"])


class BranchesReportTests(Base):
    def test_rows_per_branch_and_unassigned(self):
        a = self.student("A", self.g1, self.b1)
        self.student("B", self.g1, self.b1)
        c = self.student("C", self.g2, self.b2)
        self.student("D", None, None)
        self.pay(a, self.g1, "300")
        self.pay(c, self.g2, "100")
        self.pay(c, self.g0, "50")  # filialsiz guruh
        self.expense("40", self.b1)
        self.expense("7", None)
        rows = {r["name"]: r for r in self.get("report-branches").json()["branches"]}
        self.assertEqual(list(rows), ["Umumiy (filialsiz)", "Asosiy filial", "Chilonzor", "Yunusobod"])
        self.assertEqual((rows["Chilonzor"]["active_students"], rows["Chilonzor"]["active_groups"],
                          rows["Chilonzor"]["income"], rows["Chilonzor"]["expense"], rows["Chilonzor"]["net"]),
                         (2, 1, "300.00", "40.00", "260.00"))
        self.assertEqual((rows["Yunusobod"]["income"], rows["Yunusobod"]["net"]), ("100.00", "100.00"))
        u = rows["Umumiy (filialsiz)"]
        self.assertEqual((u["branch"], u["active_students"], u["income"], u["expense"]), (None, 1, "50.00", "7.00"))

    def test_isolated_from_other_organizations(self):
        other = self.make_org("Boshqa", owner=self.make_user("o2"))
        ids = {r["branch"] for r in self.get("report-branches").json()["branches"]}
        self.assertFalse(ids & set(Branch.objects.filter(organization=other).values_list("pk", flat=True)))
        self.expense("1")
        self.login(Organization.objects.get(pk=other.pk).memberships.first().user)
        rows = self.client.get(self.url("report-branches", org=other)).json()["branches"]
        self.assertTrue(all(r["expense"] == "0.00" for r in rows))


class LeadFunnelTests(Base):
    def lead(self, name, status="new", source="other", branch=None, days_ago=0):
        lead = Lead.objects.create(organization=self.org, name=name, phone="+998900000000", status=status,
                                   source=source, branch=branch)
        if days_ago:
            Lead.objects.filter(pk=lead.pk).update(created_at=timezone.now() - timedelta(days=days_ago))
        return lead

    def test_funnel_counts_and_conversion(self):
        self.lead("a", "new", "instagram", self.b1)
        self.lead("b", "converted", "instagram", self.b1)
        self.lead("c", "lost", "marketplace", self.b2)
        self.lead("d", "converted", "marketplace", self.b2)
        self.lead("eski", "converted", "other", days_ago=90)
        d = self.get("report-leads").json()
        self.assertEqual(d["total"], 4)
        self.assertEqual(d["by_status"], {"new": 1, "contacted": 0, "trial": 0, "converted": 2, "lost": 1})
        self.assertEqual(d["by_source"], {"instagram": 2, "marketplace": 2})
        self.assertEqual(d["conversion_rate"], 50.0)
        d = self.get("report-leads", branch=self.b1.pk).json()
        self.assertEqual((d["total"], d["conversion_rate"]), (2, 50.0))
        d = self.get("report-leads", **{"from": str(self.today - timedelta(days=120)), "to": str(self.today)}).json()
        self.assertEqual(d["total"], 5)

    def test_empty_funnel(self):
        d = self.get("report-leads").json()
        self.assertEqual((d["total"], d["conversion_rate"]), (0, None))
        self.assertEqual(sum(d["by_status"].values()), 0)


class GroupsReportTests(Base):
    def test_fill_attendance_and_debt(self):
        for n in ("A", "B", "C"):
            self.student(n, self.g1, self.b1)
        left = self.student("L", self.g1, self.b1)
        Enrollment.objects.filter(student=left).update(status="left", left_at=self.today)
        lesson = Lesson.objects.create(group=self.g1, date=self.today, start_time="10:00", end_time="11:00", status="held")
        s = Student.objects.filter(first_name="A").get()
        Attendance.objects.create(lesson=lesson, student=s, status="present")
        Attendance.objects.create(lesson=lesson, student=Student.objects.get(first_name="B"), status="late")
        Attendance.objects.create(lesson=lesson, student=Student.objects.get(first_name="C"), status="absent")
        rows = {r["name"]: r for r in self.get("report-groups").json()["groups"]}
        self.assertEqual(sorted(rows), ["A-1", "B-1", "Z-0"])
        a = rows["A-1"]
        self.assertEqual((a["students"], a["capacity"], a["fill_percent"], a["attendance_rate"]), (3, 10, 30.0, 66.7))
        self.assertGreater(D(a["debt"]), 0)
        self.assertEqual((rows["B-1"]["students"], rows["B-1"]["fill_percent"], rows["B-1"]["attendance_rate"]), (0, None, None))
        self.assertEqual(rows["A-1"]["course"], "Ingliz")

    def test_finished_groups_excluded_and_branch_filter(self):
        Group.objects.filter(pk=self.g2.pk).update(status="finished")
        names = [r["name"] for r in self.get("report-groups").json()["groups"]]
        self.assertEqual(names, ["A-1", "Z-0"])
        self.assertEqual([r["name"] for r in self.get("report-groups", branch=self.b1.pk).json()["groups"]], ["A-1"])


class MiscTests(Base):
    def test_private_school_and_isolation(self):
        other_owner = self.make_user("o2")
        other = self.make_org("Boshqa", owner=other_owner)
        self.login(other_owner)
        d = self.client.get(self.url("report-overview", org=other)).json()
        self.assertEqual((d["students"]["active"], d["groups"]["active"]), (0, 0))
        self.assertEqual(self.client.get(self.url("report-overview")).status_code, 404)
        self.login(self.owner)
        Organization.objects.filter(pk=self.org.pk).update(type="private_school")
        self.assertEqual(self.get("report-overview").status_code, 403)
