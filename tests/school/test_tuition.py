import threading
from datetime import date
from decimal import Decimal
from unittest import mock

from django.contrib.auth import get_user_model
from django.db import connection
from django.test import TransactionTestCase

from apps.audit.models import AuditLog
from apps.notifications.models import Notification
from apps.organizations.models import Membership, Organization
from apps.organizations.roles import Role
from apps.school import services, tuition
from apps.school.models import SchoolContract, SchoolPayment
from tests.school.test_curriculum import Helpers

User = get_user_model()
TODAY = date(2026, 10, 15)  # Sentyabr va oktyabr = 2 oy hisoblanadi


class TU(Helpers):
    def setUp(self):
        super().setUp()
        p = mock.patch("apps.school.tuition.today", return_value=TODAY)
        p.start()
        self.addCleanup(p.stop)
        self.y = self.year()
        self.l5 = self.level()
        self.a = self.klass(self.y, self.l5, "A")
        self.s1 = self.student("Ali", "Valiyev")
        self.s2 = self.student("Vali", "Karimov")
        self.enroll(self.s1, self.a)
        self.enroll(self.s2, self.a)

    def student(self, first, last):
        r = self.client.post(self.url("school-student-list"), {"first_name": first, "last_name": last,
                                                                "birth_date": "2018-03-10"})
        self.assertEqual(r.status_code, 201, r.content)
        return r.json()

    def enroll(self, student, klass):
        r = self.client.post(self.url("school-student-enroll", student["id"]), {"school_class": klass["id"]})
        self.assertEqual(r.status_code, 201, r.content)

    def fee(self, amount="1000000", expect=200):
        r = self.client.put(self.url("school-fee-list"), {"year": self.y["id"], "level": self.l5["id"],
                                                          "monthly_amount": amount})
        self.assertEqual(r.status_code, expect, r.content)
        return r.json()

    def contract(self, student=None, expect=201, **extra):
        data = {"student": (student or self.s1)["id"], "year": self.y["id"], "monthly_amount": "1000000", **extra}
        r = self.client.post(self.url("school-contract-list"), data)
        self.assertEqual(r.status_code, expect, r.content)
        return r.json()

    def pay(self, contract, amount="500000", expect=201, **extra):
        r = self.client.post(self.url("school-payment-list"),
                             {"contract": contract["id"], "amount": amount, **extra})
        self.assertEqual(r.status_code, expect, r.content)
        return r.json()

    def balance(self, contract):
        r = self.client.get(self.url("school-contract-detail", contract["id"]))
        self.assertEqual(r.status_code, 200, r.content)
        return r.json()

    def code(self, r):
        return (r.status_code, self.error_code(r))


class FeeTests(TU):
    def test_set_update_delete_and_validation(self):
        f = self.fee("900000")
        self.assertEqual(Decimal(f["monthly_amount"]), 900000)
        f2 = self.fee("950000")
        self.assertEqual(f["id"], f2["id"])
        self.assertEqual(len(self.client.get(self.url("school-fee-list")).json()), 1)
        self.fee("0", expect=400)
        r = self.client.delete(self.url("school-fee-detail", f["id"]))
        self.assertEqual(r.status_code, 204)
        self.assertEqual(self.client.get(self.url("school-fee-list")).json(), [])
        self.assertTrue(AuditLog.objects.filter(action="school_fee.updated").exists())

    def test_only_owner_and_director_set_fee(self):
        self.as_role("adm", Role.ADMIN)
        self.fee(expect=403)
        self.as_role("dir", Role.DIRECTOR)
        self.fee()


class ContractTests(TU):
    def test_amount_from_fee_number_and_discount(self):
        self.fee("1000000")
        r = self.client.post(self.url("school-contract-list"),
                             {"student": self.s1["id"], "year": self.y["id"], "discount_percent": "10"})
        self.assertEqual(r.status_code, 201, r.content)
        c = r.json()
        self.assertEqual(Decimal(c["monthly_amount"]), 1000000)
        self.assertEqual(Decimal(c["effective_amount"]), 900000)
        self.assertEqual(c["number"], "SH-2026-0001")
        self.assertEqual((c["start_month"], c["end_month"]), ("2026-09-01", "2027-05-01"))
        c2 = self.contract(self.s2, number="X-1")
        self.assertEqual(c2["number"], "X-1")
        self.assertEqual(self.contract(self.student("A", "B"), expect=201)["number"], "SH-2026-0003")

    def test_requires_amount_or_fee(self):
        r = self.client.post(self.url("school-contract-list"), {"student": self.s1["id"], "year": self.y["id"]})
        self.assertEqual(r.status_code, 400)

    def test_validation(self):
        self.contract(discount_percent="101", expect=400)
        self.contract(monthly_amount="0", expect=400)
        self.contract(start_month="2026-10-01", end_month="2026-09-01", expect=400)

    def test_one_active_contract_then_terminate_and_new(self):
        c = self.contract()
        r = self.client.post(self.url("school-contract-list"),
                             {"student": self.s1["id"], "year": self.y["id"], "monthly_amount": "5"})
        self.assertEqual(self.code(r), (409, "active_contract_exists"))
        r = self.client.post(self.url("school-contract-terminate", c["id"]), {"reason": "Ko'chdi"})
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual((r.json()["status"], r.json()["terminated_on"]), ("terminated", "2026-10-15"))
        r = self.client.post(self.url("school-contract-terminate", c["id"]), {})
        self.assertEqual(self.code(r), (409, "contract_not_active"))
        self.contract(number="N2")

    def test_update_and_terminated_is_frozen(self):
        c = self.contract()
        r = self.client.patch(self.url("school-contract-detail", c["id"]), {"discount_percent": "20", "note": "x"})
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(Decimal(r.json()["effective_amount"]), 800000)
        self.assertEqual(self.client.patch(self.url("school-contract-detail", c["id"]),
                                           {"end_month": "2026-01-01"}).status_code, 400)
        self.client.post(self.url("school-contract-terminate", c["id"]), {})
        r = self.client.patch(self.url("school-contract-detail", c["id"]), {"note": "y"})
        self.assertEqual(self.code(r), (409, "contract_not_active"))

    def test_foreign_student_rejected_and_inactive_student(self):
        other_owner = self.make_user("o2")
        org2 = self.make_school("Boshqa", other_owner)
        self.login(other_owner)
        r = self.client.post(self.url("school-contract-list", org=org2),
                             {"student": self.s1["id"], "year": self.y["id"], "monthly_amount": "1"})
        self.assertEqual(r.status_code, 400)
        self.assertEqual(self.client.get(self.url("school-contract-detail", 1, org=org2)).status_code, 404)

    def test_roles_and_filters(self):
        c = self.contract()
        self.contract(self.s2)
        self.client.post(self.url("school-contract-terminate", c["id"]), {})
        self.assertEqual(len(self.client.get(self.url("school-contract-list"), {"status": "active"}).json()["results"]), 1)
        self.assertEqual(len(self.client.get(self.url("school-contract-list"), {"student": self.s1["id"]}
                                             ).json()["results"]), 1)
        self.as_role("t", Role.TEACHER)
        self.assertEqual(self.client.get(self.url("school-contract-list")).status_code, 403)
        self.as_role("adm", Role.ADMIN)
        self.assertEqual(self.client.get(self.url("school-contract-list")).status_code, 200)
        self.contract(self.student("Z", "Z"))


class BalanceTests(TU):
    def test_debt_prepaid_and_discount(self):
        c = self.contract(discount_percent="10")  # 900 000 × 2 oy
        b = self.balance(c)
        self.assertEqual((b["months"], Decimal(b["charged"]), Decimal(b["debt"])), (2, 1800000, 1800000))
        self.assertEqual(b["school_class_name"], "5-sinf-A")
        self.pay(c, "1000000")
        b = self.balance(c)
        self.assertEqual((Decimal(b["paid"]), Decimal(b["debt"]), Decimal(b["prepaid"])), (1000000, 800000, 0))
        self.pay(c, "1000000")
        b = self.balance(c)
        self.assertEqual((Decimal(b["debt"]), Decimal(b["prepaid"])), (0, 200000))

    def test_start_in_future_and_termination_stop_charging(self):
        later = self.contract(start_month="2026-12-01")
        self.assertEqual(self.balance(later)["months"], 0)
        c = self.contract(self.s2)
        self.client.post(self.url("school-contract-terminate", c["id"]), {"terminated_on": "2026-09-20"})
        self.assertEqual(self.balance(c)["months"], 1)

    def test_rounding(self):
        c = self.contract(monthly_amount="1000.00", discount_percent="33.33")
        self.assertEqual(Decimal(self.balance(c)["effective_amount"]), Decimal("666.70"))

    def test_statement_allocates_oldest_first(self):
        c = self.contract()
        self.pay(c, "1500000")
        r = self.client.get(self.url("school-contract-statement", c["id"]))
        self.assertEqual(r.status_code, 200, r.content)
        d = r.json()
        self.assertEqual([m["month"] for m in d["months"]], ["2026-09-01", "2026-10-01"])
        self.assertEqual([Decimal(m["debt"]) for m in d["months"]], [0, 500000])
        self.assertEqual(len(d["payments"]), 1)
        self.assertEqual(Decimal(d["prepaid_left"]), 0)


class PaymentTests(TU):
    def test_create_validation_and_audit(self):
        c = self.contract()
        p = self.pay(c, "250000", method="card", paid_on="2026-10-01", note="1-to'lov")
        self.assertEqual((p["method"], p["status"], p["student"]), ("card", "valid", self.s1["id"]))
        self.pay(c, "0", expect=400)
        self.pay(c, "-5", expect=400)
        self.pay(c, "5", paid_on="2026-10-16", expect=400)
        self.pay(c, "5", method="bitcoin", expect=400)
        self.assertTrue(AuditLog.objects.filter(action="school_payment.created").exists())

    def test_client_ref_idempotency(self):
        c = self.contract()
        c2 = self.contract(self.s2)
        a = self.pay(c, "100000", client_ref="r1")
        r = self.client.post(self.url("school-payment-list"), {"contract": c["id"], "amount": "100000",
                                                               "client_ref": "r1"})
        self.assertEqual((r.status_code, r.json()["id"]), (200, a["id"]))
        r = self.client.post(self.url("school-payment-list"), {"contract": c["id"], "amount": "999",
                                                               "client_ref": "r1"})
        self.assertEqual(self.code(r), (409, "client_ref_mismatch"))
        r = self.client.post(self.url("school-payment-list"), {"contract": c2["id"], "amount": "100000",
                                                               "client_ref": "r1"})
        self.assertEqual(self.code(r), (409, "client_ref_mismatch"))
        self.assertEqual(SchoolPayment.objects.count(), 1)

    def test_void_flow_and_notification(self):
        c = self.contract()
        p = self.pay(c, "1000000")
        adm = self.as_role("acc", Role.ACCOUNTANT)
        url = self.url("school-payment-void", p["id"])
        self.assertEqual(self.client.post(url, {}).status_code, 400)
        r = self.client.post(url, {"reason": "  "})
        self.assertEqual(r.status_code, 400)
        r = self.client.post(url, {"reason": "Xato kiritilgan"})
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.json()["status"], "voided")
        self.assertEqual(self.code(self.client.post(url, {"reason": "yana"})), (409, "already_voided"))
        self.assertEqual(Decimal(self.balance(c)["paid"]), 0)
        self.assertTrue(Notification.objects.filter(user=self.owner, kind="payment.voided").exists())
        self.assertFalse(Notification.objects.filter(user=adm, kind="payment.voided").exists())
        self.assertTrue(AuditLog.objects.filter(action="school_payment.voided").exists())
        r = self.client.get(self.url("school-payment-list"), {"status": "voided"})
        self.assertEqual(len(r.json()["results"]), 1)

    def test_admin_cannot_void_and_roles(self):
        c = self.contract()
        p = self.pay(c)
        self.as_role("adm", Role.ADMIN)
        self.assertEqual(self.client.post(self.url("school-payment-void", p["id"]), {"reason": "x"}).status_code, 403)
        self.pay(c, "1000")
        self.as_role("t", Role.TEACHER)
        self.assertEqual(self.client.get(self.url("school-payment-list")).status_code, 403)

    def test_filters_and_detail(self):
        c = self.contract()
        c2 = self.contract(self.s2)
        a = self.pay(c, "1000", method="cash", paid_on="2026-10-01")
        self.pay(c2, "2000", method="card", paid_on="2026-10-10")
        res = lambda **q: self.client.get(self.url("school-payment-list"), q).json()["results"]  # noqa: E731
        self.assertEqual(len(res(contract=c["id"])), 1)
        self.assertEqual(len(res(method="card")), 1)
        self.assertEqual(len(res(start="2026-10-05")), 1)
        self.assertEqual(self.client.get(self.url("school-payment-detail", a["id"])).json()["amount"], "1000.00")


class ReportTests(TU):
    def setUp(self):
        super().setUp()
        self.b = self.klass(self.y, self.l5, "B")
        self.s3 = self.student("Sami", "Rahimov")
        self.enroll(self.s3, self.b)
        self.c1 = self.contract(self.s1)  # 2 000 000
        self.c2 = self.contract(self.s2, monthly_amount="2000000")  # 4 000 000
        self.c3 = self.contract(self.s3)
        self.pay(self.c1, "2000000", method="cash", paid_on="2026-09-05")  # to'liq
        self.pay(self.c2, "1000000", method="card", paid_on="2026-10-05")
        self.pay(self.c3, "500000", method="cash", paid_on="2026-10-06")

    def debtors(self, **q):
        r = self.client.get(self.url("school-debtors"), q)
        self.assertEqual(r.status_code, 200, r.content)
        return r.json()

    def test_debtors_sorted_and_filtered(self):
        rows = self.debtors()
        self.assertEqual([r["student"] for r in rows], [self.s2["id"], self.s3["id"]])
        self.assertEqual([Decimal(r["debt"]) for r in rows], [3000000, 1500000])
        self.assertEqual([r["student"] for r in self.debtors(school_class=self.b["id"])], [self.s3["id"]])
        self.assertEqual([r["student"] for r in self.debtors(min_debt="2000000")], [self.s2["id"]])
        self.assertEqual(len(self.debtors(limit=1)), 1)
        self.assertEqual([r["student"] for r in self.debtors(q="rahim")], [self.s3["id"]])
        self.assertEqual(self.client.get(self.url("school-debtors"), {"min_debt": "abc"}).status_code, 400)

    def test_void_returns_to_debt_and_terminated_stops(self):
        p = self.client.get(self.url("school-payment-list"), {"contract": self.c1["id"]}).json()["results"][0]
        self.client.post(self.url("school-payment-void", p["id"]), {"reason": "xato"})
        self.assertIn(self.s1["id"], [r["student"] for r in self.debtors()])
        self.client.post(self.url("school-contract-terminate", self.c2["id"]), {"terminated_on": "2026-09-30"})
        row = [r for r in self.debtors() if r["student"] == self.s2["id"]][0]
        self.assertEqual(Decimal(row["debt"]), 1000000)

    def test_summary(self):
        r = self.client.get(self.url("school-finance-summary"), {"start": "2026-09-01", "end": "2026-10-31"})
        self.assertEqual(r.status_code, 200, r.content)
        d = r.json()
        self.assertEqual((Decimal(d["total"]), d["count"]), (3500000, 3))
        self.assertEqual({k: Decimal(v) for k, v in d["by_method"].items()}, {"cash": 2500000, "card": 1000000})
        self.assertEqual({k: Decimal(v) for k, v in d["by_month"].items()}, {"2026-09": 2000000, "2026-10": 1500000})
        self.assertEqual({k: Decimal(v) for k, v in d["by_class"].items()}, {"5-sinf-A": 3000000, "5-sinf-B": 500000})
        p = self.client.get(self.url("school-payment-list"), {"contract": self.c3["id"]}).json()["results"][0]
        self.client.post(self.url("school-payment-void", p["id"]), {"reason": "xato"})
        d = self.client.get(self.url("school-finance-summary"), {"start": "2026-09-01", "end": "2026-10-31"}).json()
        self.assertEqual((Decimal(d["total"]), Decimal(d["voided_total"]), d["voided_count"]), (3000000, 500000, 1))

    def test_summary_validation_and_roles(self):
        u = self.url("school-finance-summary")
        self.assertEqual(self.client.get(u).status_code, 400)
        self.assertEqual(self.client.get(u, {"start": "2026-10-02", "end": "2026-10-01"}).status_code, 400)
        self.as_role("adm", Role.ADMIN)
        self.assertEqual(self.client.get(u, {"start": "2026-09-01", "end": "2026-10-01"}).status_code, 403)
        self.as_role("acc", Role.ACCOUNTANT)
        self.assertEqual(self.client.get(u, {"start": "2026-09-01", "end": "2026-10-01"}).status_code, 200)
        self.assertEqual(self.client.get(self.url("school-debtors")).status_code, 200)


class TuitionConcurrencyTests(TransactionTestCase):
    def setUp(self):
        self.user = User.objects.create_user("u", password="x")
        self.org = Organization.objects.create(name="O", type=Organization.Type.PRIVATE_SCHOOL)
        Membership.objects.create(user=self.user, organization=self.org, role=Role.OWNER)
        self.year = services.create_year(organization=self.org, user=self.user, data={
            "name": "Y", "start_date": date(2026, 9, 1), "end_date": date(2027, 5, 31)})
        from apps.school.models import SchoolStudent

        self.student = SchoolStudent.objects.create(organization=self.org, first_name="A", last_name="B",
                                                    birth_date=date(2018, 1, 1),
                                                    joined_on=date(2026, 9, 1))
        p = mock.patch("apps.school.tuition.today", return_value=TODAY)
        p.start()
        self.addCleanup(p.stop)

    def run_parallel(self, fn, n=6):
        results = []

        def worker(i):
            try:
                fn(i)
                results.append("ok")
            except Exception as e:  # noqa: BLE001
                results.append(type(e).__name__)
            finally:
                connection.close()

        threads = [threading.Thread(target=worker, args=(i,)) for i in range(n)]
        [t.start() for t in threads]
        [t.join() for t in threads]
        return results

    def contract(self):
        return tuition.create_contract(organization=self.org, user=self.user, data={
            "student": self.student, "year": self.year, "monthly_amount": Decimal(1000)})

    def test_one_active_contract_in_parallel(self):
        res = self.run_parallel(lambda i: self.contract())
        self.assertEqual(res.count("ok"), 1, res)
        self.assertEqual(SchoolContract.objects.count(), 1)

    def test_same_client_ref_in_parallel_makes_one_payment(self):
        c = self.contract()
        res = self.run_parallel(lambda i: tuition.create_payment(
            organization=self.org, user=self.user, contract=c, amount=Decimal(500), client_ref="same"))
        self.assertEqual(res.count("ok"), 6, res)
        self.assertEqual(SchoolPayment.objects.count(), 1)

    def test_void_in_parallel_voids_once(self):
        c = self.contract()
        p, _ = tuition.create_payment(organization=self.org, user=self.user, contract=c, amount=Decimal(500))
        res = self.run_parallel(lambda i: tuition.void_payment(payment=p, user=self.user, reason="xato"))
        self.assertEqual(res.count("ok"), 1, res)
        self.assertEqual(res.count("SchoolConflict"), 5, res)
