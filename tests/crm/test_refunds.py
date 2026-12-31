"""To'lovni qaytarish, takroriy to'lovdan himoya, qaytarishning hisobotlarga ta'siri."""

from decimal import Decimal as D

from apps.audit.models import AuditLog
from apps.crm.models import TuitionRefund
from apps.organizations.roles import Role
from tests.crm.test_finance import Base as FinBase


class RefundTests(FinBase):
    def refund(self, payment, amount="30000", expect=201, **extra):
        data = {"amount": amount, "reason": "Darsga qatnashmadi"}
        data.update(extra)
        r = self.client.post(self.url("fin-payment-refund", payment["id"]), data)
        self.assertEqual(r.status_code, expect, r.content)
        return r.json()

    def test_partial_refund_reduces_balance_and_keeps_payment(self):
        p = self.pay(amount="100000")
        before = self.balance()["totals"]["paid"]
        self.refund(p, "30000")
        t = self.balance()["totals"]
        self.assertEqual((D(before) - D(t["paid"]), t["refunded"]), (D("30000"), "30000.00"))
        self.assertEqual(self.client.get(self.url("fin-payment-detail", p["id"])).json()["amount"], "100000.00")
        self.assertTrue(AuditLog.objects.filter(action="tuition_refund.created").exists())

    def test_cannot_refund_more_than_paid_or_voided_payment(self):
        p = self.pay(amount="100000")
        self.refund(p, "60000")
        r = self.refund(p, "50000", expect=409)
        self.assertEqual(r["error"]["code"], "refund_exceeds_payment")
        self.refund(p, "40000")
        q = self.pay(amount="5000", confirm_duplicate=True)
        self.client.post(self.url("fin-payment-void", q["id"]), {"reason": "xato"})
        self.assertEqual(self.refund(q, "1000", expect=409)["error"]["code"], "payment_voided")

    def test_reason_required_and_validation(self):
        p = self.pay()
        self.refund(p, expect=400, reason="")
        self.refund(p, "0", expect=400)
        self.refund(p, expect=400, refunded_at="2999-01-01")
        self.refund(p, expect=400, refunded_at="2000-01-01")

    def test_client_ref_is_idempotent(self):
        p = self.pay(amount="100000")
        a = self.refund(p, "10000", client_ref="r-1")
        r = self.client.post(self.url("fin-payment-refund", p["id"]),
                             {"amount": "10000", "reason": "x", "client_ref": "r-1"})
        self.assertEqual((r.status_code, r.json()["id"]), (200, a["id"]))
        self.assertEqual(TuitionRefund.objects.count(), 1)
        self.refund(p, "99", expect=409, client_ref="r-1")

    def test_void_refund_restores_balance(self):
        p = self.pay(amount="100000")
        a = self.refund(p, "30000")
        before = self.balance()["totals"]["paid"]
        r = self.client.post(self.url("fin-refund-void", a["id"]), {"reason": "xato kiritilgan"})
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(D(self.balance()["totals"]["paid"]) - D(before), D("30000"))
        self.refund(p, "100000")  # bekor qilinganidan keyin to'liq qaytarish mumkin
        self.assertEqual(len(self.client.get(self.url("fin-refund-list")).json()["results"]), 2)

    def test_summary_and_reports_subtract_refunds(self):
        p = self.pay(amount="100000")
        self.refund(p, "25000")
        d = self.client.get(self.url("fin-summary")).json()
        self.assertEqual((d["income"], d["refunded"], d["net"]), ("100000.00", "25000.00", "75000.00"))
        self.assertEqual(d["by_month"][0]["refunded"], "25000.00")
        branches = self.client.get(self.url("report-branches")).json()
        row = [r for r in branches["branches"] if r["income"] != "0.00"][0]
        self.assertEqual((row["refunded"], row["net"]), ("25000.00", "75000.00"))

    def test_roles(self):
        p = self.pay()
        self.as_role("adm", Role.ADMIN)
        self.assertEqual(self.client.post(self.url("fin-payment-refund", p["id"]),
                                          {"amount": "1", "reason": "x"}).status_code, 403)
        self.as_role("acc", Role.ACCOUNTANT)
        self.refund(p, "1000")


class DuplicateGuardTests(FinBase):
    def test_same_payment_twice_needs_confirmation(self):
        self.pay(amount="50000")
        r = self.client.post(self.url("fin-payment-list"),
                             {"student": self.ali.pk, "group": self.group.pk, "amount": "50000"})
        self.assertEqual((r.status_code, r.json()["error"]["code"]), (409, "possible_duplicate"))
        self.pay(amount="50000", confirm_duplicate=True)
        self.pay(amount="50001")  # boshqa summa — to'siq yo'q

    def test_client_ref_bypasses_guard_but_stays_idempotent(self):
        a = self.pay(amount="50000", client_ref="x-1")
        b = self.client.post(self.url("fin-payment-list"), {"student": self.ali.pk, "group": self.group.pk,
                                                            "amount": "50000", "client_ref": "x-1"})
        self.assertEqual((b.status_code, b.json()["id"]), (200, a["id"]))
        