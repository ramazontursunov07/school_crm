from decimal import Decimal

from apps.audit.models import AuditLog
from apps.organizations.roles import Role
from tests.school.test_tuition import TU


def rows(r):
    assert r.status_code == 200, r.content
    text = b"".join(r.streaming_content).decode("utf-8").lstrip("﻿")
    return [line.split(";") for line in text.strip().split("\r\n")]


class SchoolExportTests(TU):
    def setUp(self):
        super().setUp()
        self.c1 = self.contract(self.s1, payer_name="=Ota", payer_phone="+998 91 000 00 01")
        self.c2 = self.contract(self.s2)
        self.pay(self.c1, "500000", method="card", paid_on="2026-10-01")
        self.pay(self.c2, "100000", paid_on="2026-10-05")

    def test_payments_export(self):
        data = rows(self.client.get(self.url("school-payment-export")))
        self.assertEqual(data[0][:4], ["Sana", "O'quvchi", "Shartnoma", "Summa"])
        self.assertEqual([x[0] for x in data[1:]], ["2026-10-01", "2026-10-05"])
        self.assertEqual(Decimal(data[1][3]), 500000)
        self.assertEqual(len(rows(self.client.get(self.url("school-payment-export"), {"method": "card"}))), 2)
        self.assertEqual(len(rows(self.client.get(self.url("school-payment-export"), {"start": "2026-10-03"}))), 2)
        self.assertTrue(AuditLog.objects.filter(action="export.school_payments", metadata__rows=2).exists())

    def test_voided_payment_is_marked(self):
        p = self.client.get(self.url("school-payment-list"), {"contract": self.c1["id"]}).json()["results"][0]
        self.client.post(self.url("school-payment-void", p["id"]), {"reason": "=xato"})
        data = rows(self.client.get(self.url("school-payment-export"), {"status": "voided"}))
        self.assertEqual((len(data), data[1][5], data[1][7]), (2, "Bekor qilingan", "'=xato"))

    def test_debtors_export_and_formula_in_payer(self):
        data = rows(self.client.get(self.url("school-debtors-export")))
        self.assertEqual(data[0][0], "O'quvchi")
        self.assertEqual(len(data), 3)
        by = {r[2]: r for r in data[1:]}
        self.assertEqual(by[self.c1["number"]][3], "'=Ota")
        self.assertEqual(Decimal(by[self.c1["number"]][8]), 1500000)
        self.assertEqual(len(rows(self.client.get(self.url("school-debtors-export"), {"min_debt": "1800000"}))), 2)
        self.assertEqual(self.client.get(self.url("school-debtors-export"), {"min_debt": "x"}).status_code, 400)

    def test_permissions_and_other_school(self):
        self.as_role("t", Role.TEACHER)
        self.assertEqual(self.client.get(self.url("school-payment-export")).status_code, 403)
        self.as_role("adm", Role.ADMIN)
        self.assertEqual(self.client.get(self.url("school-debtors-export")).status_code, 200)
        o2 = self.make_user("o2")
        org2 = self.make_school("Boshqa", o2)
        self.login(o2)
        data = rows(self.client.get(self.url("school-payment-export", org=org2)))
        self.assertEqual(len(data), 1)  # faqat sarlavha: boshqa maktab ma'lumoti ko'rinmaydi
