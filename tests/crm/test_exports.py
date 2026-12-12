from decimal import Decimal

from apps.audit.models import AuditLog
from apps.crm.models import Group, Student
from apps.organizations.roles import Role
from tests.crm.test_finance import Base


def rows(r):
    assert r.status_code == 200, r.content
    text = b"".join(r.streaming_content).decode("utf-8").lstrip("﻿")
    return [line.split(";") for line in text.strip().split("\r\n")]


class CrmExportTests(Base):
    def test_payments_export_with_filters_and_audit(self):
        self.pay(amount="40000", method="card", note="=HYPERLINK(1)")
        self.pay(amount="60000")
        r = self.client.get(self.url("fin-payment-export"))
        self.assertEqual(r["Content-Type"].split(";")[0], "text/csv")
        data = rows(r)
        self.assertEqual(data[0][:5], ["Sana", "O'quvchi", "Guruh", "Summa", "Usul"])
        self.assertEqual(len(data), 3)
        self.assertEqual(sorted(Decimal(x[3]) for x in data[1:]), [40000, 60000])
        self.assertTrue(any(x[6] == "'=HYPERLINK(1)" for x in data[1:]))
        self.assertEqual(len(rows(self.client.get(self.url("fin-payment-export"), {"method": "card"}))), 2)
        self.assertTrue(AuditLog.objects.filter(action="export.crm_payments", metadata__rows=2).exists())

    def test_debtors_export_and_formula_name(self):
        evil = self.enroll("=cmd|calc", months=2)
        data = rows(self.client.get(self.url("fin-debtors-export")))
        self.assertEqual(data[0], ["O'quvchi", "Telefon", "Qarz", "Guruhlar"])
        self.assertEqual(len(data), 3)
        self.assertTrue(any(r[0].startswith("'=cmd") for r in data[1:]))
        self.assertEqual(Student.objects.get(pk=evil.pk).first_name, "=cmd|calc")  # bazada o'zgarmagan
        self.assertEqual(self.client.get(self.url("fin-debtors-export"), {"min_debt": "x"}).status_code, 400)
        self.assertEqual(len(rows(self.client.get(self.url("fin-debtors-export"), {"q": "Ali"}))), 2)

    def test_permissions_and_other_org(self):
        self.as_role("t", Role.TEACHER)
        self.assertEqual(self.client.get(self.url("fin-payment-export")).status_code, 403)
        self.assertEqual(self.client.get(self.url("fin-debtors-export")).status_code, 403)
        self.as_role("acc", Role.ACCOUNTANT)
        self.assertEqual(self.client.get(self.url("fin-payment-export")).status_code, 200)
        stranger = self.make_user("s")
        self.login(stranger)
        self.assertEqual(self.client.get(self.url("fin-debtors-export")).status_code, 404)
        self.assertEqual(Group.objects.count(), 1)
        