"""8-qadam: xodimlar, ish haqi (maktab jurnalidan), xarajatlar va hisobotlar."""

import threading
from datetime import date
from decimal import Decimal
from unittest import mock

from django.contrib.auth import get_user_model
from django.db import connection
from django.test import TransactionTestCase
from django.utils import timezone

from apps.audit.models import AuditLog
from apps.crm.models import Expense, SalarySheet
from apps.organizations.models import Branch, Membership, Organization
from apps.organizations.roles import Role
from apps.school import staff
from apps.school.models import StaffProfile
from tests.school.test_journal import JB

User = get_user_model()
D = Decimal
PERIOD = {"from": "2026-10-01", "to": "2026-10-31"}


def patch_today(case, module, day):
    """`module.timezone.localdate()` ni qotiradi (qolgan timezone funksiyalari o'zgarmaydi)."""
    p = mock.patch(f"{module}.timezone", wraps=timezone)
    m = p.start()
    m.localdate.return_value = day
    case.addCleanup(p.stop)


class Month(JB):
    """Oktyabr darslari: t1 matematikani, t2 fizikani o'tadi.

    5-okt: matematika t2 ga almashtirilgan va o'tkazilgan (davomat bilan), fizika t2 o'tkazgan (davomat bilan).
    12-okt: matematika «o'tkazilgan» (davomatsiz), fizika bekor qilingan.
    """

    def setUp(self):
        super().setUp()
        r = self.client.post(self.url("school-lesson-generate"), {"from_date": "2026-10-12", "to_date": "2026-10-14"})
        self.assertEqual(r.status_code, 201, r.content)
        ls = self.rows("school-lesson-list", school_class=self.a["id"])
        self.m5, self.p5, self.m12, self.p12 = ls  # sana va dars tartibida
        patch_today(self, "apps.crm.salary", date(2026, 11, 10))

    def lesson_patch(self, lesson, expect=200, **data):
        r = self.client.patch(self.url("school-lesson-detail", lesson["id"]), data)
        self.assertEqual(r.status_code, expect, r.content)
        return r.json()

    def build_month(self):
        self.lesson_patch(self.m5, teacher=self.t2.pk)
        self.mark(self.m5, default_status="present")
        self.mark(self.p5, default_status="present")
        self.lesson_patch(self.m12, status="held")
        self.lesson_patch(self.p12, status="cancelled", cancel_reason="Kasal")


class PayrollTests(Month):
    def scheme(self, user, kind="per_lesson", amount="10000", expect=201, **extra):
        r = self.client.post(self.url("school-salary-scheme-list"), {
            "user": user.pk, "kind": kind, "amount": amount, "effective_from": "2026-09-01", **extra})
        self.assertEqual(r.status_code, expect, r.content)
        return r.json()

    def generate(self, month="2026-10", expect=200, **extra):
        r = self.client.post(self.url("school-salary-sheet-generate"), {"month": month, **extra})
        self.assertEqual(r.status_code, expect, r.content)
        return r.json()

    def sheet(self, user):
        return SalarySheet.objects.get(user=user)

    def test_per_lesson_counts_lessons_actually_taught(self):
        self.build_month()
        self.scheme(self.t1, amount="10000")
        self.scheme(self.t2, amount="5000")
        r = self.generate()
        self.assertEqual((len(r["created"]), r["skipped"]), (2, []))
        s1, s2 = self.sheet(self.t1), self.sheet(self.t2)
        # t1: faqat 12-okt (o'tkazilgan); 5-okt matematikasini t2 o'tkazgan
        self.assertEqual((s1.lessons_count, s1.calculated, s1.income_base), (1, D("10000.00"), 0))
        # t2: 5-okt fizika + 5-okt almashtirilgan matematika; 12-okt fizika bekor qilingan
        self.assertEqual((s2.lessons_count, s2.calculated), (2, D("10000.00")))

    def test_fixed_scheme_and_regenerate_updates_draft(self):
        self.build_month()
        self.scheme(self.t1, kind="fixed", amount="3000000")
        r = self.generate()
        self.assertEqual(self.sheet(self.t1).calculated, D("3000000.00"))
        self.assertEqual(self.sheet(self.t1).lessons_count, 1)
        r = self.generate()
        self.assertEqual((len(r["created"]), len(r["updated"])), (0, 1))

    def test_percent_scheme_is_not_available_for_schools(self):
        r = self.scheme(self.t1, kind="percent", percent="10", expect=400)
        self.assertIn("kind", r["error"]["details"] if "details" in r["error"] else str(r))

    def test_approve_pay_and_balances_flow(self):
        self.build_month()
        self.scheme(self.t1, amount="10000")
        self.generate()
        sheet = self.sheet(self.t1)
        r = self.client.patch(self.url("school-salary-sheet-detail", sheet.pk),
                              {"adjustment": "-2000", "adjustment_note": "Kechikish"})
        self.assertEqual(r.json()["total"], "8000.00")
        r = self.client.post(self.url("school-salary-sheet-approve", sheet.pk))
        self.assertEqual(r.json()["status"], "approved")
        # tasdiqlangan oy qotadi
        self.generate()
        self.assertEqual(self.sheet(self.t1).total, D("8000.00"))
        r = self.client.post(self.url("school-salary-payment-list"),
                             {"user": self.t1.pk, "amount": "5000", "method": "cash", "kind": "salary"})
        self.assertEqual(r.status_code, 201, r.content)
        # to'lov xarajat sifatida ham yoziladi
        self.assertEqual(Expense.objects.filter(organization=self.org, category="salary").count(), 1)
        bal = [b for b in self.client.get(self.url("school-salary-balances")).json() if b["user"] == self.t1.pk][0]
        self.assertEqual((bal["accrued"], bal["paid"], bal["owed"]), ("8000.00", "5000.00", "3000.00"))
        self.assertTrue(AuditLog.objects.filter(action="salary_sheet.approved", organization=self.org).exists())

    def test_teacher_sees_only_own_salary_and_admin_has_no_access(self):
        self.build_month()
        self.scheme(self.t1)
        self.generate()
        self.client.post(self.url("school-salary-sheet-approve", self.sheet(self.t1).pk))
        self.login(self.t1)
        me = self.client.get(self.url("school-salary-my")).json()
        self.assertEqual(len(me["sheets"]), 1)
        self.assertEqual(self.client.get(self.url("school-salary-balances")).status_code, 403)
        self.as_role("adm", Role.ADMIN)
        self.assertEqual(self.client.get(self.url("school-salary-sheet-list")).status_code, 403)
        self.as_role("acc", Role.ACCOUNTANT)
        self.assertEqual(self.client.get(self.url("school-salary-sheet-list")).status_code, 200)

    def test_same_view_available_on_both_paths_and_scheme_for_non_member_rejected(self):
        from django.urls import reverse

        self.scheme(self.t1)
        a = self.client.get(self.url("school-salary-scheme-list")).json()
        b = self.client.get(reverse("salary-scheme-list", args=[self.org.pk])).json()
        self.assertEqual(a, b)
        stranger = self.make_user("stranger")
        self.scheme(stranger, expect=400)

    def test_expenses_work_for_school(self):
        r = self.client.post(self.url("school-expense-list"), {
            "category": "rent", "amount": "300000", "spent_at": "2026-10-06", "description": "Ijara"})
        self.assertEqual(r.status_code, 201, r.content)
        e = r.json()
        r = self.client.post(self.url("school-expense-void", e["id"]), {"reason": "Xato"})
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(self.client.get(self.url("school-expense-list"), {"status": "valid"}).json()["count"], 0)

    def test_learning_center_calculation_is_unchanged(self):
        # CRM guruhlari bilan hisoblash tashkilot turiga qarab tanlanadi: markaz uchun maktab darslari sanalmaydi
        from apps.crm import salary

        self.build_month()
        Organization.objects.filter(pk=self.org.pk).update(type="learning_center")
        self.org.refresh_from_db()
        scheme = mock.Mock(kind="per_lesson", amount=D("10000"), percent=D("0"))
        lessons, income, calculated = salary.calculate(self.org, self.t1.pk, date(2026, 10, 1), scheme)
        self.assertEqual((lessons, calculated), (0, D("0.00")))


class StaffTests(Month):
    def row(self, user, **params):
        rows = self.client.get(self.url("school-staff-list"), params).json()
        found = [r for r in rows if r["user"] == user.pk]
        return found[0] if found else None

    def test_list_has_load_homeroom_and_salary_only_for_allowed_roles(self):
        self.client.patch(self.url("school-class-detail", self.a["id"]), {"homeroom_teacher": self.t1.pk})
        self.client.post(self.url("school-salary-scheme-list"), {
            "user": self.t1.pk, "kind": "fixed", "amount": "4000000", "effective_from": "2026-09-01"})
        r1 = self.row(self.t1)
        # t1: A va B sinflarda matematika, har birida haftasiga 3 soat
        self.assertEqual((r1["classes"], r1["subjects"], r1["hours_per_week"]), (2, 1, 6))
        self.assertEqual(r1["homeroom_classes"], ["5-sinf A"])
        self.assertEqual((r1["role"], r1["salary"]["kind"], r1["salary"]["amount"]), ("teacher", "fixed", "4000000.00"))
        self.assertEqual(self.row(self.t2)["hours_per_week"], 2)
        self.assertEqual(self.row(self.owner)["role"], "owner")
        for role in (Role.ADMIN, Role.TEACHER):
            self.as_role(f"x{role}", role)
            self.assertNotIn("salary", self.row(self.t1), role)
        self.as_role("acc", Role.ACCOUNTANT)
        self.assertIn("salary", self.row(self.t1))

    def test_filters_and_inactive_members(self):
        self.client.patch(self.url("school-staff-detail", self.t2.pk), {"position": "Fizika o'qituvchisi"})
        self.assertEqual([r["user"] for r in self.client.get(self.url("school-staff-list"), {"role": "teacher"}).json()
                          ], [self.t1.pk, self.t2.pk])
        self.assertEqual([r["user"] for r in self.client.get(self.url("school-staff-list"), {"q": "fizika"}).json()],
                         [self.t2.pk])
        Membership.objects.filter(user=self.t2, organization=self.org).update(is_active=False)
        self.assertIsNone(self.row(self.t2))
        self.assertFalse(self.row(self.t2, active="all")["is_active"])
        self.assertEqual([r["user"] for r in self.client.get(self.url("school-staff-list"), {"active": "0"}).json()],
                         [self.t2.pk])

    def test_profile_update_validation_audit_and_permissions(self):
        u = self.url("school-staff-detail", self.t1.pk)
        r = self.client.patch(u, {"position": "Katta o'qituvchi", "employment_type": "part_time",
                                  "hired_on": "2024-09-01", "qualification": "Oliy toifa", "note": "Izoh"})
        self.assertEqual(r.status_code, 200, r.content)
        d = r.json()
        self.assertEqual((d["position"], d["employment_type"], d["hired_on"], d["note"]),
                         ("Katta o'qituvchi", "part_time", "2024-09-01", "Izoh"))
        self.assertEqual(AuditLog.objects.filter(action="staff_profile.updated").count(), 1)
        # o'zgarmagan qiymat audit yozmaydi
        self.client.patch(u, {"position": "Katta o'qituvchi"})
        self.assertEqual(AuditLog.objects.filter(action="staff_profile.updated").count(), 1)
        for bad in ({"hired_on": "2999-01-01"}, {"employment_type": "zzz"}, {"position": "x" * 101}):
            self.assertEqual(self.client.patch(u, bad).status_code, 400, bad)
        self.assertEqual(StaffProfile.objects.count(), 1)
        self.login(self.t1)
        self.assertEqual(self.client.get(u).status_code, 200)
        self.assertEqual(self.client.patch(u, {"position": "Direktor"}).status_code, 403)
        self.as_role("adm", Role.ADMIN)
        self.assertEqual(self.client.patch(u, {"position": "Yangi"}).status_code, 200)

    def test_isolation_between_schools(self):
        other_owner = self.make_user("o2")
        other = self.make_school("Boshqa maktab", other_owner)
        self.login(other_owner)
        self.assertEqual(self.client.get(self.url("school-staff-detail", self.t1.pk, org=other)).status_code, 404)
        self.assertEqual(self.client.patch(self.url("school-staff-detail", self.t1.pk, org=other),
                                           {"position": "x"}).status_code, 404)
        self.assertEqual(self.client.get(self.url("school-staff-dependencies", self.t1.pk, org=other)).status_code, 404)
        self.assertEqual([r["user"] for r in self.client.get(self.url("school-staff-list", org=other)).json()],
                         [other_owner.pk])
        self.login(self.owner)
        self.assertEqual(self.client.get(self.url("school-staff-list"), {"year": 999999}).status_code, 404)

    def test_dependencies_before_deactivation(self):
        patch_today(self, "apps.school.staff", date(2026, 10, 1))
        self.client.patch(self.url("school-class-detail", self.a["id"]), {"homeroom_teacher": self.t1.pk})
        d = self.client.get(self.url("school-staff-dependencies", self.t1.pk)).json()
        self.assertEqual({a["class_name"] for a in d["assignments"]}, {"5-sinf A", "5-sinf B"})
        self.assertEqual((d["homeroom_classes"], d["timetable_entries"], d["upcoming_lessons"], d["clear"]),
                         (["5-sinf A"], 1, 2, False))  # 5- va 12-okt matematika darslari hali rejada
        free = self.teacher("free")
        d = self.client.get(self.url("school-staff-dependencies", free.pk)).json()
        self.assertEqual((d["assignments"], d["clear"]), ([], True))
        self.as_role("adm2", Role.ADMIN)
        self.assertEqual(self.client.get(self.url("school-staff-dependencies", free.pk)).status_code, 200)
        self.login(self.t2)
        self.assertEqual(self.client.get(self.url("school-staff-dependencies", free.pk)).status_code, 403)

    def test_only_for_private_schools(self):
        Organization.objects.filter(pk=self.org.pk).update(type="learning_center")
        r = self.client.get(self.url("school-staff-list"))
        self.assertEqual((r.status_code, self.error_code(r)), (403, "not_private_school"))


class ReportTests(Month):
    def get(self, name, expect=200, **params):
        r = self.client.get(self.url(name), {**PERIOD, **params})
        self.assertEqual(r.status_code, expect, r.content)
        return r.json()

    def test_overview_counts_attendance_and_role_gating(self):
        self.build_month()
        d = self.get("school-report-overview")
        self.assertEqual((d["period"], d["year"]["name"]), (PERIOD, "2026-2027"))
        self.assertEqual((d["students"]["total"], d["students"]["by_status"]["active"]), (3, 3))
        self.assertEqual((d["classes"]["count"], d["classes"]["enrolled"], d["classes"]["without_students"]), (2, 3, 0))
        self.assertEqual((d["lessons"]["held"], d["lessons"]["cancelled"], d["lessons"]["scheduled"]), (3, 1, 0))
        # 5-okt matematika va fizika darslari davomati: s1, s2 — hammasi keldi
        self.assertEqual((d["attendance"]["total"], d["attendance"]["rate"]), (4, 100.0))
        self.assertEqual(d["staff"], {"owner": 1, "teacher": 2})
        self.assertIn("finance", d)
        self.as_role("adm", Role.ADMIN)
        self.assertNotIn("finance", self.get("school-report-overview"))
        self.login(self.t1)
        self.get("school-report-overview", expect=403)

    def test_overview_unclosed_lessons_and_capacity_fill(self):
        self.client.patch(self.url("school-class-detail", self.a["id"]), {"capacity": 4})
        d = self.get("school-report-overview")
        self.assertEqual(d["classes"]["fill_percent"], 50.0)  # A sinf: 2 o'quvchi / 4 o'rin
        self.assertEqual(d["lessons"]["unclosed_past"], 4)  # hech biri yopilmagan va sanalari o'tgan

    def test_classes_report_attendance_and_grades(self):
        self.mark(self.m5, records=[(self.s1, "present"), (self.s2, "absent")])
        self.grade(self.s1, self.as_a_math, 5)
        self.grade(self.s2, self.as_a_math, 3)
        rows = {r["name"]: r for r in self.get("school-report-classes")["classes"]}
        a = rows["5-sinf A"]
        self.assertEqual((a["students"], a["lessons_held"], a["attendance_rate"]), (2, 1, 50.0))
        self.assertEqual((a["grades_count"], a["average_grade"]), (2, "4.00"))
        self.assertEqual((rows["5-sinf B"]["students"], rows["5-sinf B"]["average_grade"]), (1, None))
        self.assertEqual(self.get("school-report-classes", year=self.y["id"])["classes"][0]["name"], "5-sinf A")
        self.get("school-report-classes", expect=404, year=999999)

    def test_teachers_report_substitutions_and_missing_attendance(self):
        self.build_month()
        rows = {r["teacher"]: r for r in self.get("school-report-teachers")["teachers"]}
        t1, t2 = rows[self.t1.pk], rows[self.t2.pk]
        self.assertEqual((t1["held"], t1["replaced_by_others"], t1["held_without_attendance"]), (1, 1, 1))
        self.assertEqual((t2["held"], t2["cancelled"], t2["substituted_for_others"]), (2, 1, 1))
        self.assertEqual((t1["unclosed_past"], t2["held_without_attendance"]), (0, 0))

    def test_period_and_branch_validation(self):
        self.get("school-report-overview", expect=400, **{"from": "2026-10-10", "to": "2026-10-01"})
        self.get("school-report-overview", expect=400, **{"from": "2025-01-01", "to": "2026-12-31"})
        self.get("school-report-overview", expect=400, **{"from": "bad"})
        self.get("school-report-overview", expect=400, branch=999999)
        other_branch = Branch.objects.create(organization=self.org, name="Ikkinchi filial")
        first = Branch.objects.filter(organization=self.org).exclude(pk=other_branch.pk).first()
        adm = self.make_user("branch_adm")
        self.join(adm, self.org, Role.ADMIN, branch=first)
        self.login(adm)
        d = self.get("school-report-overview")
        self.assertEqual(d["branch"], first.pk)  # filialga biriktirilgan xodim faqat o'z filialini ko'radi
        r = self.get("school-report-overview", expect=403, branch=other_branch.pk)
        self.assertEqual(r["error"]["code"], "branch_forbidden")

    def test_finance_report(self):
        patch_today(self, "apps.school.tuition", date(2026, 10, 15))
        c = self.client.post(self.url("school-contract-list"), {
            "student": self.s1["id"], "year": self.y["id"], "monthly_amount": "1000000"}).json()
        pay = self.client.post(self.url("school-payment-list"), {
            "contract": c["id"], "amount": "500000", "paid_on": "2026-10-10"})
        self.assertEqual(pay.status_code, 201, pay.content)
        self.client.post(self.url("school-expense-list"), {"category": "rent", "amount": "300000",
                                                           "spent_at": "2026-10-06"})
        self.client.post(self.url("school-salary-payment-list"), {
            "user": self.t1.pk, "amount": "200000", "method": "cash", "kind": "salary", "paid_at": "2026-10-20"})
        d = self.get("school-report-finance")
        self.assertEqual((d["income"]["total"], d["income"]["by_method"]), ("500000.00", {"cash": "500000.00"}))
        self.assertEqual((d["expenses"]["total"], d["salaries_paid"], d["net"]), ("500000.00", "200000.00", "0.00"))
        self.assertEqual(d["expenses"]["by_category"], {"rent": "300000.00", "salary": "200000.00"})
        self.assertEqual(d["months"], [{"month": "2026-10", "income": "500000.00", "expenses": "500000.00",
                                        "net": "0.00"}])
        self.assertEqual((d["receivable"]["total"], d["receivable"]["debtors"]), ("1500000.00", 1))
        ov = self.get("school-report-overview")["finance"]
        self.assertEqual((ov["income"], ov["expenses"], ov["salaries"], ov["receivable"]),
                         ("500000.00", "500000.00", "200000.00", "1500000.00"))
        r = self.client.post(self.url("school-payment-void", pay.json()["id"]), {"reason": "Xato kiritilgan"})
        self.assertEqual(r.status_code, 200, r.content)
        d = self.get("school-report-finance")
        self.assertEqual((d["income"]["total"], d["income"]["voided_total"]), ("0.00", "500000.00"))
        self.assertEqual(d["receivable"]["total"], "2000000.00")

    def test_finance_report_roles(self):
        self.as_role("adm", Role.ADMIN)
        self.get("school-report-finance", expect=403)
        self.as_role("acc", Role.ACCOUNTANT)
        self.get("school-report-finance")
        self.login(self.t1)
        self.get("school-report-finance", expect=403)


class ConcurrencyTests(TransactionTestCase):
    def test_parallel_profile_updates_create_one_profile(self):
        user = User.objects.create_user("u", password="x")
        member = User.objects.create_user("m", password="x")
        org = Organization.objects.create(name="O", type=Organization.Type.PRIVATE_SCHOOL)
        Membership.objects.create(user=user, organization=org, role=Role.OWNER)
        Membership.objects.create(user=member, organization=org, role=Role.TEACHER)
        results = []

        def worker(i):
            try:
                staff.update_profile(organization=org, user_id=member.pk, actor=user, data={"position": f"P{i}"})
                results.append("ok")
            except Exception as e:  # noqa: BLE001
                results.append(type(e).__name__)
            finally:
                connection.close()

        threads = [threading.Thread(target=worker, args=(i,)) for i in range(6)]
        [t.start() for t in threads]
        [t.join() for t in threads]
        self.assertEqual(results.count("ok"), 6, results)
        self.assertEqual(StaffProfile.objects.filter(organization=org, user=member).count(), 1)
        