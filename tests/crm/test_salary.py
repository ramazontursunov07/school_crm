import threading
from datetime import date, timedelta
from decimal import Decimal

from django.db import connection
from django.test import TransactionTestCase
from django.urls import reverse
from django.utils import timezone

from apps.audit.models import AuditLog
from apps.billing.models import Subscription
from apps.crm import salary
from apps.crm.models import (
    Course,
    Enrollment,
    Expense,
    Group,
    Lesson,
    SalaryPayment,
    SalarySheet,
    Student,
    TuitionPayment,
)
from apps.organizations.models import Organization
from apps.organizations.roles import Role
from tests.organizations.helpers import TenantTestCase

D = Decimal


def months_ago(n, day=1):
    today = timezone.localdate()
    y, m = today.year, today.month - n
    while m < 1:
        y, m = y - 1, m + 12
    return date(y, m, day)


def ym(d):
    return d.strftime("%Y-%m")


class Base(TenantTestCase):
    def setUp(self):
        self.owner = self.make_user("owner")
        self.org = self.make_org("Nur Markaz", owner=self.owner)
        self.login(self.owner)
        self.teacher = self.make_user("teacher")
        self.join(self.teacher, self.org, Role.TEACHER)
        self.other_teacher = self.make_user("teacher2")
        self.join(self.other_teacher, self.org, Role.TEACHER)
        self.course = Course.objects.create(organization=self.org, name="Ingliz", price_monthly=D("100000"))
        self.group = Group.objects.create(organization=self.org, course=self.course, name="G-1",
                                          teacher=self.teacher, status="active")
        self.group2 = Group.objects.create(organization=self.org, course=self.course, name="G-2",
                                           teacher=self.other_teacher, status="active")
        self.today = timezone.localdate()
        self.past = months_ago(2)

    def url(self, name, *args, org=None):
        return reverse(name, args=[(org or self.org).pk, *args])

    def scheme(self, user=None, kind="fixed", expect=201, **extra):
        data = {"user": (user or self.teacher).pk, "kind": kind, "effective_from": str(months_ago(6))}
        if kind == "percent":
            data["percent"] = "20"
        else:
            data["amount"] = "1000000" if kind == "fixed" else "50000"
        data.update(extra)
        r = self.client.post(self.url("salary-scheme-list"), data)
        self.assertEqual(r.status_code, expect, r.content)
        return r.json()

    def lesson(self, group, day, status="held", hour=10):
        return Lesson.objects.create(group=group, date=day, start_time=f"{hour}:00", end_time=f"{hour}:45", status=status)

    def tuition(self, group, amount, day, status="valid"):
        s = Student.objects.create(organization=self.org, first_name="S")
        Enrollment.objects.create(group=group, student=s, joined_at=months_ago(6))
        return TuitionPayment.objects.create(
            organization=self.org, student=s, group=group, amount=D(amount), paid_at=day, status=status,
            voided_at=timezone.now() if status == "voided" else None)

    def generate(self, month=None, expect=200, **extra):
        data = {"month": ym(month or self.past)}
        data.update(extra)
        r = self.client.post(self.url("salary-sheet-generate"), data)
        self.assertEqual(r.status_code, expect, r.content)
        return r.json()

    def sheet(self, user=None, month=None):
        return SalarySheet.objects.get(organization=self.org, user=user or self.teacher, month=month or self.past)

    def as_role(self, name, role):
        u = self.make_user(name)
        self.join(u, self.org, role)
        self.login(u)
        return u


class SchemeTests(Base):
    def test_create_validation_and_audit(self):
        d = self.scheme()
        self.assertEqual((d["kind"], d["amount"], d["percent"], d["user_name"]), ("fixed", "1000000.00", "0.00", "teacher"))
        self.scheme(kind="percent", effective_from=str(months_ago(1)))
        self.assertTrue(AuditLog.objects.filter(action="salary_scheme.created").exists())
        for bad in ({"amount": "0"}, {"amount": "-5"}, {"kind": "zzz"}, {"effective_from": "bad"}):
            self.scheme(expect=400, **{**{"amount": "1", "effective_from": str(months_ago(9))}, **bad})
        self.scheme(kind="percent", expect=400, percent="0", effective_from=str(months_ago(8)))
        self.scheme(kind="percent", expect=400, percent="101", effective_from=str(months_ago(8)))

    def test_percent_scheme_ignores_amount_and_fixed_ignores_percent(self):
        d = self.scheme(kind="percent", amount="999", effective_from=str(months_ago(5)))
        self.assertEqual((d["amount"], d["percent"]), ("0.00", "20.00"))
        d = self.scheme(kind="fixed", percent="50", effective_from=str(months_ago(4)))
        self.assertEqual((d["amount"], d["percent"]), ("1000000.00", "0.00"))

    def test_duplicate_date_and_non_member(self):
        self.scheme()
        r = self.client.post(self.url("salary-scheme-list"), {"user": self.teacher.pk, "kind": "fixed", "amount": "5",
                                                             "effective_from": str(months_ago(6))})
        self.assertEqual((r.status_code, self.error_code(r)), (409, "scheme_exists"))
        stranger = self.make_user("stranger")
        self.scheme(user=stranger, expect=400)

    def test_scheme_history_picks_latest_effective_at_month_end(self):
        self.scheme(amount="1000000", effective_from=str(months_ago(6)))
        self.scheme(amount="2000000", effective_from=str(months_ago(2, day=15)))  # oy o'rtasidan
        self.generate(months_ago(3))
        self.generate(months_ago(2))
        self.assertEqual(self.sheet(month=months_ago(3)).calculated, D("1000000"))
        self.assertEqual(self.sheet(month=months_ago(2)).calculated, D("2000000"))  # butun oyga

    def test_delete_list_and_roles(self):
        d = self.scheme()
        self.assertEqual(self.client.get(self.url("salary-scheme-list")).json()["count"], 1)
        self.assertEqual(self.client.get(self.url("salary-scheme-list"), {"user": self.other_teacher.pk}).json()["count"], 0)
        self.as_role("adm", Role.ADMIN)
        self.assertEqual(self.client.get(self.url("salary-scheme-list")).status_code, 403)
        self.as_role("tch", Role.TEACHER)
        self.assertEqual(self.client.get(self.url("salary-scheme-list")).status_code, 403)
        self.as_role("acc", Role.ACCOUNTANT)
        self.assertEqual(self.client.get(self.url("salary-scheme-list")).status_code, 200)
        self.assertEqual(self.client.delete(self.url("salary-scheme-detail", d["id"])).status_code, 204)
        self.assertTrue(AuditLog.objects.filter(action="salary_scheme.deleted").exists())


class CalculationTests(Base):
    def test_fixed(self):
        self.scheme()
        r = self.generate()
        self.assertEqual((len(r["created"]), r["updated"], r["skipped"]), (1, [], []))
        s = self.sheet()
        self.assertEqual((s.calculated, s.total, s.status, s.kind), (D("1000000"), D("1000000"), "draft", "fixed"))

    def test_per_lesson_counts_only_held_own_lessons_in_month(self):
        self.scheme(kind="per_lesson")
        for i in range(3):
            self.lesson(self.group, self.past.replace(day=5 + i))
        self.lesson(self.group, self.past.replace(day=20), status="scheduled")
        self.lesson(self.group, self.past.replace(day=21), status="cancelled", hour=11)
        self.lesson(self.group2, self.past.replace(day=5))  # boshqa o'qituvchi
        self.lesson(self.group, months_ago(3, day=10))  # boshqa oy
        self.generate()
        s = self.sheet()
        self.assertEqual((s.lessons_count, s.calculated), (3, D("150000")))

    def test_percent_of_valid_payments_in_own_groups(self):
        self.scheme(kind="percent")
        self.tuition(self.group, "1000000", self.past.replace(day=3))
        self.tuition(self.group, "500000", self.past.replace(day=28))
        self.tuition(self.group, "999999", self.past.replace(day=4), status="voided")
        self.tuition(self.group2, "700000", self.past.replace(day=3))
        self.tuition(self.group, "300000", months_ago(3, day=3))
        self.generate()
        s = self.sheet()
        self.assertEqual((s.income_base, s.calculated, s.percent), (D("1500000"), D("300000"), D("20")))

    def test_percent_rounding(self):
        self.scheme(kind="percent", percent="10.05")
        self.tuition(self.group, "15.00", self.past)
        self.generate()
        self.assertEqual(self.sheet().calculated, D("1.51"))  # 1.5075 -> 1.51

    def test_regenerate_updates_draft_and_keeps_adjustment(self):
        self.scheme(kind="per_lesson")
        self.lesson(self.group, self.past.replace(day=5))
        self.generate()
        sid = self.sheet().pk
        self.client.patch(self.url("salary-sheet-detail", sid), {"adjustment": "-10000", "adjustment_note": "Kechikish"})
        self.lesson(self.group, self.past.replace(day=6), hour=12)
        r = self.generate()
        self.assertEqual((r["created"], r["updated"]), ([], [sid]))
        s = self.sheet()
        self.assertEqual((s.pk, s.calculated, s.adjustment, s.total), (sid, D("100000"), D("-10000"), D("90000")))
        self.assertEqual(SalarySheet.objects.count(), 1)

    def test_skips_and_validation(self):
        r = self.generate()  # sxema yo'q: hech kim
        self.assertEqual((r["created"], r["skipped"]), ([], []))
        r = self.generate(user=self.teacher.pk)
        self.assertEqual(r["skipped"], [{"user": self.teacher.pk, "reason": "no_scheme"}])
        self.generate(expect=400, user=self.make_user("stranger").pk)
        self.generate(self.today + timedelta(days=40), expect=400)  # kelajak oyi
        for bad in ("2026-13", "bad", "2026-1", ""):
            self.assertEqual(self.client.post(self.url("salary-sheet-generate"), {"month": bad}).status_code, 400, bad)
        self.scheme(effective_from=str(self.today.replace(day=1)))
        self.generate(months_ago(1))  # sxema hali kuchga kirmagan
        self.assertEqual(SalarySheet.objects.count(), 0)

    def test_current_month_draft_allowed(self):
        self.scheme()
        self.generate(self.today)
        self.assertEqual(SalarySheet.objects.count(), 1)

    def test_one_sheet_per_user_month_with_multiple_teachers(self):
        self.scheme()
        self.scheme(user=self.other_teacher, kind="per_lesson")
        r = self.generate()
        self.assertEqual(len(r["created"]), 2)
        self.generate()
        self.assertEqual(SalarySheet.objects.count(), 2)


class SheetFlowTests(Base):
    def setUp(self):
        super().setUp()
        self.scheme()
        self.generate()
        self.sid = self.sheet().pk

    def test_adjustment_rules(self):
        u = self.url("salary-sheet-detail", self.sid)
        r = self.client.patch(u, {"adjustment": "250000", "adjustment_note": "Mukofot"})
        self.assertEqual((r.json()["total"], r.json()["adjustment_note"]), ("1250000.00", "Mukofot"))
        self.assertEqual(self.client.patch(u, {"adjustment": "-1000001"}).status_code, 400)
        self.assertEqual(self.client.patch(u, {"adjustment": "x"}).status_code, 400)
        self.assertEqual(self.client.patch(u, {"adjustment": "-1000000"}).json()["total"], "0.00")

    def test_approve_rules_and_freeze(self):
        r = self.client.post(self.url("salary-sheet-approve", self.sid))
        self.assertEqual((r.status_code, r.json()["status"]), (200, "approved"))
        r = self.client.post(self.url("salary-sheet-approve", self.sid))
        self.assertEqual((r.status_code, self.error_code(r)), (409, "sheet_approved"))
        r = self.client.patch(self.url("salary-sheet-detail", self.sid), {"adjustment": "1"})
        self.assertEqual((r.status_code, self.error_code(r)), (409, "sheet_approved"))
        r = self.generate()
        self.assertEqual(r["skipped"], [{"user": self.teacher.pk, "reason": "approved"}])
        self.assertTrue(AuditLog.objects.filter(action="salary_sheet.approved").exists())

    def test_cannot_approve_current_month(self):
        self.generate(self.today)
        s = self.sheet(month=self.today.replace(day=1))
        r = self.client.post(self.url("salary-sheet-approve", s.pk))
        self.assertEqual((r.status_code, self.error_code(r)), (409, "month_not_finished"))

    def test_approve_recalculates_before_freezing(self):
        self.scheme(user=self.other_teacher, kind="percent")
        self.generate()
        sid = self.sheet(self.other_teacher).pk
        self.assertEqual(self.sheet(self.other_teacher).calculated, D("0"))
        self.tuition(self.group2, "1000000", self.past.replace(day=10))  # qoralamadan keyin tushum
        self.client.post(self.url("salary-sheet-approve", sid))
        self.assertEqual(self.sheet(self.other_teacher).total, D("200000"))

    def test_list_filters_and_serialization(self):
        self.generate(months_ago(1))
        g = lambda **p: self.client.get(self.url("salary-sheet-list"), p).json()  # noqa: E731
        self.assertEqual(g()["count"], 2)
        self.assertEqual(g(month=ym(self.past))["count"], 1)
        self.assertEqual(g(month=ym(self.past))["results"][0]["month"], ym(self.past))
        self.assertEqual(g(status="approved")["count"], 0)
        self.assertEqual(g(user=self.other_teacher.pk)["count"], 0)
        self.assertEqual(self.client.get(self.url("salary-sheet-list"), {"month": "bad"}).status_code, 400)


class PaymentTests(Base):
    def pay(self, user=None, amount="300000", kind="advance", expect=201, **extra):
        data = {"user": (user or self.teacher).pk, "amount": amount, "kind": kind}
        data.update(extra)
        r = self.client.post(self.url("salary-payment-list"), data)
        self.assertEqual(r.status_code, expect, r.content)
        return r.json()

    def test_creates_linked_salary_expense(self):
        d = self.pay(method="card")
        self.assertEqual((d["kind"], d["amount"], d["status"], d["user_name"]), ("advance", "300000.00", "valid", "teacher"))
        e = Expense.objects.get()
        self.assertEqual((e.category, e.amount, e.method, e.spent_at), ("salary", D("300000"), "card", self.today))
        self.assertIn("Avans", e.description)
        self.assertTrue(AuditLog.objects.filter(action="salary_payment.created").exists())
        self.pay(kind="salary")
        self.assertIn("Ish haqi", Expense.objects.order_by("-id").first().description)

    def test_validation(self):
        for bad in ({"amount": "0"}, {"amount": "-1"}, {"kind": "zzz"}, {"method": "zzz"},
                    {"paid_at": str(self.today + timedelta(days=1))}):
            self.pay(expect=400, **bad)
        self.pay(user=self.make_user("stranger"), expect=400)
        self.assertEqual((SalaryPayment.objects.count(), Expense.objects.count()), (0, 0))

    def test_client_ref_idempotent(self):
        first = self.pay(client_ref="r1")
        r = self.client.post(self.url("salary-payment-list"),
                             {"user": self.teacher.pk, "amount": "300000", "kind": "advance", "client_ref": "r1"})
        self.assertEqual((r.status_code, r.json()["id"]), (200, first["id"]))
        self.assertEqual((SalaryPayment.objects.count(), Expense.objects.count()), (1, 1))
        r = self.client.post(self.url("salary-payment-list"),
                             {"user": self.teacher.pk, "amount": "1", "kind": "advance", "client_ref": "r1"})
        self.assertEqual((r.status_code, self.error_code(r)), (409, "client_ref_mismatch"))

    def test_void_voids_expense_and_finance_summary(self):
        p = self.pay()
        self.pay(amount="100000", kind="salary")
        d = self.client.get(self.url("fin-summary")).json()
        self.assertEqual((d["expense"], d["expense_by_category"]), ("400000.00", {"salary": "400000.00"}))
        u = self.url("salary-payment-void", p["id"])
        self.assertEqual(self.client.post(u, {}).status_code, 400)
        r = self.client.post(u, {"reason": "Xato"})
        self.assertEqual((r.status_code, r.json()["status"]), (200, "voided"))
        self.assertEqual(Expense.objects.get(salary_payment__pk=p["id"]).status, "voided")
        d = self.client.get(self.url("fin-summary")).json()
        self.assertEqual(d["expense"], "100000.00")
        r = self.client.post(u, {"reason": "yana"})
        self.assertEqual((r.status_code, self.error_code(r)), (409, "already_voided"))

    def test_expense_api_cannot_touch_salary_expense(self):
        self.pay()
        eid = Expense.objects.get().pk
        r = self.client.patch(self.url("fin-expense-detail", eid), {"amount": "1"})
        self.assertEqual((r.status_code, self.error_code(r)), (409, "managed_by_salary"))
        r = self.client.post(self.url("fin-expense-void", eid), {"reason": "x"})
        self.assertEqual((r.status_code, self.error_code(r)), (409, "managed_by_salary"))

    def test_balances_use_approved_sheets_only(self):
        self.scheme()
        self.generate()
        b = self.client.get(self.url("salary-balances")).json()
        self.assertEqual([(x["accrued"], x["draft"], x["owed"]) for x in b], [("0.00", "1000000.00", "0.00")])
        self.client.post(self.url("salary-sheet-approve", self.sheet().pk))
        self.pay(amount="300000")
        self.pay(amount="200000", kind="salary")
        voided = self.pay(amount="999")
        self.client.post(self.url("salary-payment-void", voided["id"]), {"reason": "xato"})
        b = self.client.get(self.url("salary-balances")).json()[0]
        self.assertEqual((b["accrued"], b["paid"], b["advances"], b["owed"], b["draft"]),
                         ("1000000.00", "500000.00", "300000.00", "500000.00", "0.00"))
        self.pay(amount="700000", kind="salary")  # ortiqcha to'lov: qoldiq manfiy
        self.assertEqual(self.client.get(self.url("salary-balances")).json()[0]["owed"], "-200000.00")

    def test_list_filters(self):
        self.pay()
        self.pay(user=self.other_teacher, kind="salary", paid_at=str(self.today - timedelta(days=40)))
        g = lambda **p: self.client.get(self.url("salary-payment-list"), p).json()["count"]  # noqa: E731
        self.assertEqual((g(), g(user=self.teacher.pk), g(kind="salary"), g(status="voided")), (2, 1, 1, 0))
        self.assertEqual(g(**{"from": str(self.today - timedelta(days=5))}), 1)

    def test_roles_isolation_and_subscription(self):
        p = self.pay()
        o2 = self.make_user("o2")
        other = self.make_org("Boshqa", owner=o2)
        self.login(o2)
        self.assertEqual(self.client.post(self.url("salary-payment-void", p["id"], org=other), {"reason": "x"}).status_code, 404)
        self.assertEqual(self.client.get(self.url("salary-payment-list", org=other)).json()["count"], 0)
        self.assertEqual(self.client.get(self.url("salary-balances", org=other)).json(), [])
        self.as_role("adm", Role.ADMIN)
        for name in ("salary-payment-list", "salary-balances", "salary-sheet-list"):
            self.assertEqual(self.client.get(self.url(name)).status_code, 403, name)
        self.as_role("acc", Role.ACCOUNTANT)
        self.pay()
        self.login(self.owner)
        Subscription.objects.filter(organization=self.org).delete()
        self.assertEqual(self.client.get(self.url("salary-payment-list")).status_code, 200)
        r = self.client.post(self.url("salary-payment-list"), {"user": self.teacher.pk, "amount": "5"})
        self.assertEqual((r.status_code, self.error_code(r)), (403, "subscription_inactive"))
        # Ish haqi endi maktab uchun ham ochiq (8-qadam): tashkilot turi to'sqinlik qilmaydi
        Organization.objects.filter(pk=self.org.pk).update(type="private_school")
        self.assertEqual(self.client.get(self.url("salary-payment-list")).status_code, 200)


class MySalaryTests(Base):
    def test_teacher_sees_only_own_approved_data(self):
        self.scheme()
        self.scheme(user=self.other_teacher)
        self.generate()
        self.client.post(self.url("salary-sheet-approve", self.sheet().pk))
        self.client.post(self.url("salary-payment-list"), {"user": self.teacher.pk, "amount": "400000", "kind": "advance"})
        self.client.post(self.url("salary-payment-list"), {"user": self.other_teacher.pk, "amount": "1", "kind": "advance"})
        self.login(self.teacher)
        d = self.client.get(self.url("salary-my")).json()
        self.assertEqual([s["user"] for s in d["sheets"]], [self.teacher.pk])
        self.assertEqual([p["user"] for p in d["payments"]], [self.teacher.pk])
        self.assertEqual((d["balance"]["accrued"], d["balance"]["owed"]), ("1000000.00", "600000.00"))

    def test_draft_is_hidden_and_empty_state(self):
        self.scheme()
        self.generate()  # qoralama
        self.login(self.teacher)
        d = self.client.get(self.url("salary-my")).json()
        self.assertEqual((d["sheets"], d["payments"], d["balance"]), ([], [], None))

    def test_private_school_allowed(self):
        # 8-qadam: ish haqi maktab uchun ham ishlaydi (to'liq sinov: tests/school/test_staff_payroll.py)
        Organization.objects.filter(pk=self.org.pk).update(type="private_school")
        self.login(self.teacher)
        self.assertEqual(self.client.get(self.url("salary-my")).status_code, 200)


class ConcurrentSalaryTests(TransactionTestCase):
    def test_parallel_same_client_ref_creates_one_payment(self):
        from django.contrib.auth import get_user_model

        User = get_user_model()
        actor = User.objects.create_user("actor", password="x")
        emp = User.objects.create_user("emp", password="x")
        org = Organization.objects.create(name="O", type=Organization.Type.LEARNING_CENTER)
        from apps.organizations.models import Membership

        Membership.objects.create(user=emp, organization=org, role=Role.TEACHER)
        results = []

        def worker():
            try:
                _, created = salary.create_payment(organization=org, user=actor, data={
                    "user": emp, "amount": D("10"), "method": "cash", "kind": "advance", "client_ref": "r-1"})
                results.append(created)
            except Exception as e:  # noqa: BLE001
                results.append(type(e).__name__)
            finally:
                connection.close()

        threads = [threading.Thread(target=worker) for _ in range(6)]
        [t.start() for t in threads]
        [t.join() for t in threads]
        self.assertEqual((results.count(True), results.count(False)), (1, 5), results)
        self.assertEqual((SalaryPayment.objects.count(), Expense.objects.count()), (1, 1))
