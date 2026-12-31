import threading
from datetime import date, timedelta
from decimal import Decimal

from django.db import connection
from django.test import TransactionTestCase
from django.urls import reverse
from django.utils import timezone

from apps.audit.models import AuditLog
from apps.billing.models import Subscription
from apps.crm import finance
from apps.crm.models import Course, Enrollment, Expense, Group, Student, TuitionPayment
from apps.organizations.models import Branch, Organization
from apps.organizations.roles import Role
from tests.organizations.helpers import TenantTestCase

D = Decimal


def months_ago(n, day=1):
    today = timezone.localdate()
    y, m = today.year, today.month - n
    while m < 1:
        y, m = y - 1, m + 12
    return date(y, m, day)


class Base(TenantTestCase):
    def setUp(self):
        self.owner = self.make_user("owner")
        self.org = self.make_org("Nur Markaz", owner=self.owner)
        self.login(self.owner)
        self.course = Course.objects.create(organization=self.org, name="Ingliz", price_monthly=D("100000"))
        self.group = Group.objects.create(organization=self.org, course=self.course, name="G-1", status="active")
        self.ali = self.enroll("Ali", months=3)
        self.today = timezone.localdate()

    def enroll(self, name, months=3, group=None, price=None, left=None):
        s = Student.objects.create(organization=self.org, first_name=name)
        Enrollment.objects.create(group=group or self.group, student=s, joined_at=months_ago(months),
                                  price_monthly=price, left_at=left, status="left" if left else "active")
        return s

    def url(self, name, *args, org=None):
        return reverse(name, args=[(org or self.org).pk, *args])

    def pay(self, student=None, amount="100000", expect=201, **extra):
        data = {"student": (student or self.ali).pk, "group": self.group.pk, "amount": amount}
        data.update(extra)
        r = self.client.post(self.url("fin-payment-list"), data)
        self.assertEqual(r.status_code, expect, r.content)
        return r.json()

    def balance(self, student=None):
        r = self.client.get(self.url("student-balance", (student or self.ali).pk))
        self.assertEqual(r.status_code, 200, r.content)
        return r.json()

    def as_role(self, name, role):
        u = self.make_user(name)
        self.join(u, self.org, role)
        self.login(u)
        return u


class PaymentTests(Base):
    def test_create_audit_and_validation(self):
        d = self.pay(method="card", note="Oktyabr")
        self.assertEqual((d["amount"], d["method"], d["student_name"], d["status"]), ("100000.00", "card", "Ali", "valid"))
        self.assertEqual(d["paid_at"], str(self.today))
        self.assertTrue(AuditLog.objects.filter(action="tuition_payment.created").exists())
        for bad in ({"amount": "0"}, {"amount": "-5"}, {"amount": "abc"}, {"method": "bitcoin"},
                    {"paid_at": str(self.today + timedelta(days=1))}, {"paid_at": "bad"}):
            self.pay(expect=400, **bad)
        stranger = Student.objects.create(organization=self.org, first_name="Boshqa")
        self.pay(student=stranger, expect=400)  # guruhga qabul qilinmagan
        self.assertEqual(TuitionPayment.objects.count(), 1)

    def test_foreign_org_ids_rejected(self):
        other = self.make_org("Boshqa", owner=self.make_user("o2"))
        c = Course.objects.create(organization=other, name="C", price_monthly=1)
        g = Group.objects.create(organization=other, course=c, name="X", status="active")
        s = Student.objects.create(organization=other, first_name="X")
        Enrollment.objects.create(group=g, student=s, joined_at=months_ago(1))
        r = self.client.post(self.url("fin-payment-list"), {"student": s.pk, "group": g.pk, "amount": "5"})
        self.assertEqual(r.status_code, 400)
        r = self.client.post(self.url("fin-payment-list"), {"student": self.ali.pk, "group": g.pk, "amount": "5"})
        self.assertEqual(r.status_code, 400)

    def test_client_ref_idempotency(self):
        first = self.pay(client_ref="abc-1")
        r = self.client.post(self.url("fin-payment-list"), {"student": self.ali.pk, "group": self.group.pk,
                                                           "amount": "100000", "client_ref": "abc-1"})
        self.assertEqual((r.status_code, r.json()["id"]), (200, first["id"]))
        self.assertEqual(TuitionPayment.objects.count(), 1)
        r = self.client.post(self.url("fin-payment-list"), {"student": self.ali.pk, "group": self.group.pk,
                                                           "amount": "5", "client_ref": "abc-1"})
        self.assertEqual((r.status_code, self.error_code(r)), (409, "client_ref_mismatch"))
        self.pay(client_ref="abc-2")
        self.assertEqual(TuitionPayment.objects.count(), 2)

    def test_same_client_ref_in_other_org_is_independent(self):
        self.pay(client_ref="same")
        other_owner = self.make_user("o2")
        other = self.make_org("Boshqa", owner=other_owner)
        c = Course.objects.create(organization=other, name="C", price_monthly=1)
        g = Group.objects.create(organization=other, course=c, name="X", status="active")
        s = Student.objects.create(organization=other, first_name="X")
        Enrollment.objects.create(group=g, student=s, joined_at=months_ago(1))
        self.login(other_owner)
        r = self.client.post(self.url("fin-payment-list", org=other),
                             {"student": s.pk, "group": g.pk, "amount": "5", "client_ref": "same"})
        self.assertEqual(r.status_code, 201)

    def test_void_rules(self):
        p = self.pay()
        u = self.url("fin-payment-void", p["id"])
        self.assertEqual(self.client.post(u, {}).status_code, 400)
        self.assertEqual(self.client.post(u, {"reason": "  "}).status_code, 400)
        r = self.client.post(u, {"reason": "Xato kiritilgan"})
        self.assertEqual((r.status_code, r.json()["status"], r.json()["void_reason"]), (200, "voided", "Xato kiritilgan"))
        r = self.client.post(u, {"reason": "yana"})
        self.assertEqual((r.status_code, self.error_code(r)), (409, "already_voided"))
        self.assertTrue(AuditLog.objects.filter(action="tuition_payment.voided").exists())
        self.assertEqual(self.balance()["totals"]["paid"], "0.00")
        # ro'yxatda qoladi, status bo'yicha filtrlanadi
        self.assertEqual(self.client.get(self.url("fin-payment-list"), {"status": "voided"}).json()["count"], 1)
        self.assertEqual(self.client.get(self.url("fin-payment-list"), {"status": "valid"}).json()["count"], 0)

    def test_list_filters(self):
        vali = self.enroll("Vali")
        self.pay(method="card")
        self.pay(student=vali, method="cash", paid_at=str(self.today - timedelta(days=40)))
        g = lambda **p: self.client.get(self.url("fin-payment-list"), p).json()["count"]  # noqa: E731
        self.assertEqual((g(), g(student=vali.pk), g(method="card"), g(group=self.group.pk)), (2, 1, 1, 2))
        self.assertEqual(g(**{"from": str(self.today - timedelta(days=5))}), 1)
        self.assertEqual(g(**{"to": str(self.today - timedelta(days=5))}), 1)
        self.assertEqual(self.client.get(self.url("fin-payment-list"), {"from": "bad"}).status_code, 400)

    def test_roles(self):
        p = self.pay()
        self.as_role("adm", Role.ADMIN)
        self.pay(expect=201, confirm_duplicate=True)  # administrator to'lov qabul qiladi
        self.assertEqual(self.client.get(self.url("fin-debtors")).status_code, 200)
        self.assertEqual(self.client.post(self.url("fin-payment-void", p["id"]), {"reason": "x"}).status_code, 403)
        self.assertEqual(self.client.get(self.url("fin-expense-list")).status_code, 403)
        self.assertEqual(self.client.get(self.url("fin-summary")).status_code, 403)
        self.as_role("tch", Role.TEACHER)
        for name in ("fin-payment-list", "fin-debtors", "fin-summary", "fin-expense-list"):
            self.assertEqual(self.client.get(self.url(name)).status_code, 403, name)
        self.assertEqual(self.client.get(self.url("student-balance", self.ali.pk)).status_code, 403)
        self.as_role("acc", Role.ACCOUNTANT)
        self.assertEqual(self.client.post(self.url("fin-payment-void", p["id"]), {"reason": "x"}).status_code, 200)

    def test_isolation_subscription_and_private_school(self):
        p = self.pay()
        o2 = self.make_user("o2")
        other = self.make_org("Boshqa", owner=o2)
        self.login(o2)
        self.assertEqual(self.client.get(self.url("fin-payment-detail", p["id"], org=other)).status_code, 404)
        self.assertEqual(self.client.post(self.url("fin-payment-void", p["id"], org=other), {"reason": "x"}).status_code, 404)
        self.assertEqual(self.client.get(self.url("student-balance", self.ali.pk, org=other)).status_code, 404)
        self.assertEqual(self.client.get(self.url("fin-payment-list", org=other)).json()["count"], 0)
        self.login(self.owner)
        Subscription.objects.filter(organization=self.org).delete()
        self.assertEqual(self.client.get(self.url("fin-payment-list")).status_code, 200)
        r = self.client.post(self.url("fin-payment-list"), {"student": self.ali.pk, "group": self.group.pk, "amount": "5"})
        self.assertEqual((r.status_code, self.error_code(r)), (403, "subscription_inactive"))
        Organization.objects.filter(pk=self.org.pk).update(type="private_school")
        self.assertEqual(self.client.get(self.url("fin-payment-list")).status_code, 403)


class BalanceTests(Base):
    def test_charges_from_join_month_to_current_month(self):
        b = self.balance()
        self.assertEqual(b["totals"], {"charged": "400000.00", "paid": "0.00", "refunded": "0.00", "balance": "-400000.00",
                                    "debt": "400000.00"})
        self.pay(amount="150000")
        t = self.balance()["totals"]
        self.assertEqual((t["paid"], t["debt"], t["balance"]), ("150000.00", "250000.00", "-250000.00"))

    def test_overpayment_is_advance_not_debt(self):
        self.pay(amount="500000")
        t = self.balance()["totals"]
        self.assertEqual((t["debt"], t["balance"]), ("0.00", "100000.00"))

    def test_individual_price_and_left_student(self):
        vip = self.enroll("Vip", months=2, price=D("50000"))
        self.assertEqual(self.balance(vip)["totals"]["charged"], "150000.00")
        left = self.enroll("Ketgan", months=4, left=months_ago(2, day=15))
        self.assertEqual(self.balance(left)["totals"]["charged"], "300000.00")  # 4,3,2-oylar
        free = self.enroll("Bepul", months=1, price=D("0"))
        self.assertEqual(self.balance(free)["totals"]["charged"], "0.00")

    def test_future_join_not_charged_and_rejoin_same_month_counted_once(self):
        s = Student.objects.create(organization=self.org, first_name="Kelajak")
        Enrollment.objects.create(group=self.group, student=s, joined_at=self.today + timedelta(days=40), status="active")
        self.assertEqual(self.balance(s)["totals"]["charged"], "0.00")
        r = Student.objects.create(organization=self.org, first_name="Qaytgan")
        Enrollment.objects.create(group=self.group, student=r, joined_at=months_ago(2), left_at=months_ago(1, day=10), status="left")
        Enrollment.objects.create(group=self.group, student=r, joined_at=months_ago(1, day=20), status="active")
        self.assertEqual(self.balance(r)["totals"]["charged"], "300000.00")  # 2,1,0-oylar, 1-oy ikki marta emas

    def test_multiple_groups_and_per_group_payments(self):
        g2 = Group.objects.create(organization=self.org, course=self.course, name="G-2", status="active",
                                  price_monthly=D("200000"))
        Enrollment.objects.create(group=g2, student=self.ali, joined_at=months_ago(1))
        self.pay(amount="100000")
        b = self.balance()
        by = {g["group_name"]: g for g in b["groups"]}
        self.assertEqual((by["G-1"]["debt"], by["G-2"]["charged"], by["G-2"]["debt"]), ("300000.00", "400000.00", "400000.00"))
        self.assertEqual(b["totals"]["debt"], "700000.00")

    def test_debtors_list(self):
        vali = self.enroll("Vali", months=1)
        paid = self.enroll("Tolagan", months=1)
        self.pay(student=paid, amount="200000")
        r = self.client.get(self.url("fin-debtors")).json()
        self.assertEqual([(x["name"], x["debt"]) for x in r["results"]], [("Ali", "400000.00"), ("Vali", "200000.00")])
        self.assertEqual((r["count"], r["total_debt"]), (2, "600000.00"))
        g = lambda **p: self.client.get(self.url("fin-debtors"), p).json()  # noqa: E731
        self.assertEqual(g(min_debt="300000")["count"], 1)
        self.assertEqual(g(q="vali")["results"][0]["name"], "Vali")
        self.assertEqual(g(limit="1")["results"][0]["name"], "Ali")
        self.assertEqual(g(limit="1")["count"], 2)
        self.assertEqual(g(group=self.group.pk)["count"], 2)
        self.assertEqual(g(group=999999)["count"], 0)
        self.assertEqual(self.client.get(self.url("fin-debtors"), {"min_debt": "x"}).status_code, 400)
        del vali

    def test_debtors_isolated_between_organizations(self):
        other = self.make_org("Boshqa", owner=self.make_user("o2"))
        c = Course.objects.create(organization=other, name="C", price_monthly=D("999"))
        g = Group.objects.create(organization=other, course=c, name="X", status="active")
        s = Student.objects.create(organization=other, first_name="Yot")
        Enrollment.objects.create(group=g, student=s, joined_at=months_ago(1))
        names = [x["name"] for x in self.client.get(self.url("fin-debtors")).json()["results"]]
        self.assertEqual(names, ["Ali"])

    def test_balance_function_uses_given_today(self):
        rows = finance.balances(self.org, today=months_ago(3))
        self.assertEqual(rows[(self.ali.pk, self.group.pk)]["charged"], D("100000"))


class ExpenseTests(Base):
    def expense(self, expect=201, **extra):
        data = {"category": "rent", "amount": "2000000", "spent_at": str(self.today), "description": "Ijara"}
        data.update(extra)
        r = self.client.post(self.url("fin-expense-list"), data)
        self.assertEqual(r.status_code, expect, r.content)
        return r.json()

    def test_crud_validation_and_void(self):
        e = self.expense()
        self.assertTrue(AuditLog.objects.filter(action="expense.created").exists())
        for bad in ({"amount": "0"}, {"amount": "-1"}, {"category": "zzz"},
                    {"spent_at": str(self.today + timedelta(days=1))}):
            self.expense(expect=400, **bad)
        u = self.url("fin-expense-detail", e["id"])
        self.assertEqual(self.client.patch(u, {"amount": "2500000", "category": "utilities"}).json()["amount"], "2500000.00")
        self.assertEqual(self.client.patch(u, {"spent_at": str(self.today + timedelta(days=2))}).status_code, 400)
        v = self.url("fin-expense-void", e["id"])
        self.assertEqual(self.client.post(v, {}).status_code, 400)
        self.assertEqual(self.client.post(v, {"reason": "Ikki marta kiritilgan"}).json()["status"], "voided")
        r = self.client.patch(u, {"amount": "1"})
        self.assertEqual((r.status_code, self.error_code(r)), (409, "already_voided"))
        self.assertEqual(self.client.post(v, {"reason": "yana"}).status_code, 409)

    def test_branch_must_belong_to_org(self):
        other = self.make_org("Boshqa", owner=self.make_user("o2"))
        foreign = Branch.objects.filter(organization=other).first()
        self.expense(expect=400, branch=foreign.pk)
        own = Branch.objects.filter(organization=self.org).first()
        self.assertEqual(self.expense(branch=own.pk)["branch"], own.pk)

    def test_filters_and_isolation(self):
        a = self.expense(category="rent")
        self.expense(category="marketing", spent_at=str(self.today - timedelta(days=60)))
        g = lambda **p: self.client.get(self.url("fin-expense-list"), p).json()["count"]  # noqa: E731
        self.assertEqual((g(), g(category="rent"), g(**{"from": str(self.today - timedelta(days=10))})), (2, 1, 1))
        other = self.make_org("Boshqa", owner=self.make_user("o2"))
        self.login(Organization.objects.get(pk=other.pk).memberships.first().user)
        self.assertEqual(self.client.get(self.url("fin-expense-detail", a["id"], org=other)).status_code, 404)

    def test_accountant_manages_expenses_admin_cannot(self):
        self.as_role("acc", Role.ACCOUNTANT)
        self.assertEqual(self.expense()["category"], "rent")
        self.as_role("adm", Role.ADMIN)
        self.expense(expect=403)


class SummaryTests(Base):
    def test_totals_methods_categories_months(self):
        self.pay(amount="300000", method="cash")
        self.pay(amount="200000", method="card")
        voided = self.pay(amount="999999")
        self.client.post(self.url("fin-payment-void", voided["id"]), {"reason": "xato"})
        Expense.objects.create(organization=self.org, category="rent", amount=D("100000"), spent_at=self.today)
        Expense.objects.create(organization=self.org, category="other", amount=D("50000"), spent_at=self.today,
                               status="voided", voided_at=timezone.now())
        d = self.client.get(self.url("fin-summary"), {"from": str(self.today.replace(day=1)), "to": str(self.today)}).json()
        self.assertEqual((d["income"], d["income_count"], d["expense"], d["net"]), ("500000.00", 2, "100000.00", "400000.00"))
        self.assertEqual(d["income_by_method"], {"cash": "300000.00", "card": "200000.00"})
        self.assertEqual(d["expense_by_category"], {"rent": "100000.00"})
        self.assertEqual(d["by_month"], [{"month": self.today.strftime("%Y-%m"), "income": "500000.00", "refunded": "0.00",
                                          "expense": "100000.00", "net": "400000.00"}])

    def test_range_defaults_and_validation(self):
        d = self.client.get(self.url("fin-summary")).json()
        self.assertEqual(d["period"], {"from": str(self.today.replace(day=1)), "to": str(self.today)})
        self.assertEqual((d["income"], d["net"], d["by_month"]), ("0.00", "0.00", []))
        g = lambda **p: self.client.get(self.url("fin-summary"), p).status_code  # noqa: E731
        self.assertEqual(g(**{"from": "2026-05-02", "to": "2026-05-01"}), 400)
        self.assertEqual(g(**{"from": "2024-01-01", "to": "2026-01-01"}), 400)
        self.assertEqual(g(**{"from": "bad"}), 400)

    def test_old_payments_outside_range_excluded(self):
        self.pay(amount="100000", paid_at=str(self.today - timedelta(days=100)))
        d = self.client.get(self.url("fin-summary")).json()
        self.assertEqual(d["income"], "0.00")
        d = self.client.get(self.url("fin-summary"), {"from": str(self.today - timedelta(days=120))}).json()
        self.assertEqual(d["income"], "100000.00")


class ConcurrentPaymentTests(TransactionTestCase):
    def test_parallel_requests_with_same_client_ref_create_one_payment(self):
        from django.contrib.auth import get_user_model

        user = get_user_model().objects.create_user("u", password="x")
        org = Organization.objects.create(name="O", type=Organization.Type.LEARNING_CENTER)
        course = Course.objects.create(organization=org, name="C", price_monthly=1)
        group = Group.objects.create(organization=org, course=course, name="G", status="active")
        student = Student.objects.create(organization=org, first_name="S")
        Enrollment.objects.create(group=group, student=student, joined_at=months_ago(1))
        results = []

        def worker():
            try:
                _, created = finance.create_payment(organization=org, user=user, data={
                    "student": student, "group": group, "amount": D("10"), "method": "cash", "client_ref": "r-1"})
                results.append(created)
            except Exception as e:  # noqa: BLE001
                results.append(type(e).__name__)
            finally:
                connection.close()

        threads = [threading.Thread(target=worker) for _ in range(6)]
        [t.start() for t in threads]
        [t.join() for t in threads]
        self.assertEqual(results.count(True), 1, results)
        self.assertEqual(results.count(False), 5, results)
        self.assertEqual(TuitionPayment.objects.count(), 1)
        