"""Maktab: shartnoma, to'lov, qarzdorlar, moliya, xodimlar va hisobotlarda filial izolyatsiyasi.

(10-bosqich, 2-qadam, 4-qism.) Qoida avvalgidek: filialga biriktirilgan va egasi/direktor bo'lmagan xodim
faqat o'z filiali ma'lumotini ko'radi va o'zgartiradi; boshqa filial obyekti `404`, unga yozish `403 branch_forbidden`.
"""

from apps.organizations.roles import Role
from tests.school.test_branch_isolation import BranchBase, ids, rows

START = {"start": "2026-09-01", "end": "2026-12-31"}


class FinanceBase(BranchBase):
    def setUp(self):
        super().setUp()
        self.acc = self.staff("acc_a", Role.ACCOUNTANT, self.ba)
        self.ca = self.contract(self.sa, "1000000")
        self.cb = self.contract(self.sb, "2000000")
        self.pa = self.pay(self.ca, "400000")
        self.pb = self.pay(self.cb, "700000")

    def contract(self, student, amount, expect=201):
        r = self.client.post(self.url("school-contract-list"), {
            "student": student["id"], "year": self.y["id"], "monthly_amount": amount})
        self.assertEqual(r.status_code, expect, r.content)
        return r.json()

    def csv(self, name, **params):
        r = self.get(name, **params)
        self.assertEqual(r.status_code, 200)
        return b"".join(r.streaming_content).decode("utf-8-sig")

    def pay(self, contract, amount, expect=201, **extra):
        r = self.client.post(self.url("school-payment-list"), {
            "contract": contract["id"], "amount": amount, "paid_on": "2026-10-10", **extra})
        self.assertEqual(r.status_code, expect, r.content)
        return r.json()


class TuitionIsolationTests(FinanceBase):
    def test_lists_show_only_own_branch(self):
        self.login(self.acc)
        self.assertEqual(ids(self.get("school-contract-list")), {self.ca["id"]})
        self.assertEqual(ids(self.get("school-payment-list")), {self.pa["id"]})
        self.assertEqual([r["student"] for r in rows(self.get("school-debtors"))], [self.sa["id"]])
        # begona obyekt ID'sini filtr sifatida yuborish natija bermaydi
        self.assertEqual(rows(self.get("school-contract-list", student=self.sb["id"])), [])
        self.assertEqual(rows(self.get("school-payment-list", contract=self.cb["id"])), [])
        self.assertEqual(rows(self.get("school-payment-list", student=self.sb["id"])), [])

    def test_finance_summary_and_exports_only_own_branch(self):
        self.login(self.acc)
        s = self.get("school-finance-summary", **START).json()
        self.assertEqual((s["total"], s["count"]), ("400000.00", 1))
        body = self.csv("school-payment-export")
        self.assertIn("A-filial", body)
        self.assertNotIn("B-filial", body)
        body = self.csv("school-debtors-export")
        self.assertIn("A-filial", body)
        self.assertNotIn("B-filial", body)

    def test_other_branch_objects_are_404(self):
        self.login(self.acc)
        for name, pk in (("school-contract-detail", self.cb["id"]), ("school-contract-statement", self.cb["id"]),
                         ("school-payment-detail", self.pb["id"])):
            self.assertEqual(self.get(name, pk).status_code, 404, name)
        for name, pk in (("school-contract-detail", self.ca["id"]), ("school-contract-statement", self.ca["id"]),
                         ("school-payment-detail", self.pa["id"])):
            self.assertEqual(self.get(name, pk).status_code, 200, name)

    def test_cannot_modify_other_branch(self):
        self.login(self.acc)
        r = self.client.patch(self.url("school-contract-detail", self.cb["id"]), {"payer_name": "Hacker"})
        self.assertEqual(r.status_code, 404)
        r = self.client.post(self.url("school-contract-terminate", self.cb["id"]), {"reason": "x"})
        self.assertEqual(r.status_code, 404)
        r = self.client.post(self.url("school-payment-void", self.pb["id"]), {"reason": "Xato kiritilgan"})
        self.assertEqual(r.status_code, 404)
        self.login(self.owner)
        self.assertEqual(self.get("school-payment-detail", self.pb["id"]).json()["status"], "valid")
        self.assertNotEqual(self.get("school-contract-detail", self.cb["id"]).json()["payer_name"], "Hacker")

    def test_own_branch_can_be_modified(self):
        self.login(self.acc)
        r = self.client.post(self.url("school-payment-void", self.pa["id"]), {"reason": "Xato kiritilgan"})
        self.assertEqual(r.status_code, 200, r.content)

    def test_cannot_create_for_other_branch(self):
        extra = self.student("Vali", "B-ikkinchi", self.bb)  # egasi yaratadi
        self.login(self.acc)
        r = self.client.post(self.url("school-contract-list"), {
            "student": extra["id"], "year": self.y["id"], "monthly_amount": "1000"})
        self.assertEqual(self.denied(r), (403, "branch_forbidden"))
        r = self.client.post(self.url("school-payment-list"), {
            "contract": self.cb["id"], "amount": "1000", "paid_on": "2026-10-11"})
        self.assertEqual(self.denied(r), (403, "branch_forbidden"))
        self.login(self.owner)
        self.assertEqual(len(rows(self.get("school-payment-list", contract=self.cb["id"]))), 1)
        self.login(self.acc)
        self.pay(self.ca, "1000", paid_on="2026-10-12")

    def test_unbranched_student_is_hidden_from_branch_staff(self):
        self.login(self.owner)
        free = self.student("Filialsiz", "O'quvchi")
        cf = self.contract(free, "500000")
        self.login(self.acc)
        self.assertNotIn(cf["id"], ids(self.get("school-contract-list")))
        self.assertEqual(self.get("school-contract-detail", cf["id"]).status_code, 404)

    def test_unbound_roles_see_everything(self):
        free_acc = self.staff("acc_all", Role.ACCOUNTANT, None)
        director = self.staff("dir_a", Role.DIRECTOR, self.ba)
        for user in (self.owner, free_acc, director):
            self.login(user)
            self.assertEqual(ids(self.get("school-contract-list")), {self.ca["id"], self.cb["id"]}, user.username)
            self.assertEqual(ids(self.get("school-payment-list")), {self.pa["id"], self.pb["id"]}, user.username)
            self.assertEqual(len(rows(self.get("school-debtors"))), 2, user.username)
            s = self.get("school-finance-summary", **START).json()
            self.assertEqual(s["total"], "1100000.00", user.username)


class StaffIsolationTests(FinanceBase):
    def setUp(self):
        super().setUp()
        self.ta = self.staff("teach_a", Role.TEACHER, self.ba)
        self.tb = self.staff("teach_b", Role.TEACHER, self.bb)
        # ta ikkala filialdagi sinfda matematika o'tadi
        for assignment in (self.as_a_math, self.as_b_math):
            r = self.client.patch(self.url("school-assignment-detail", assignment["id"]), {"teacher": self.ta.pk})
            self.assertEqual(r.status_code, 200, r.content)

    def users(self, name="school-staff-list", **params):
        return {r["user"]: r for r in rows(self.get(name, **params))}

    def test_staff_list_only_own_branch(self):
        self.login(self.adm)
        got = self.users()
        self.assertIn(self.ta.pk, got)
        self.assertIn(self.adm.pk, got)
        self.assertNotIn(self.tb.pk, got)
        self.assertNotIn(self.owner.pk, got)  # biriktirilmagan xodimlar ham o'z filialidagilar emas
        self.login(self.owner)
        self.assertTrue({self.ta.pk, self.tb.pk, self.adm.pk, self.owner.pk} <= set(self.users(active="all")))

    def test_staff_load_counts_only_own_branch_classes(self):
        self.login(self.owner)
        row = self.users()[self.ta.pk]
        self.assertEqual((row["classes"], row["hours_per_week"]), (2, 6))
        self.login(self.adm)
        row = self.users()[self.ta.pk]
        self.assertEqual((row["classes"], row["hours_per_week"]), (1, 3))

    def test_other_branch_staff_are_404(self):
        self.login(self.adm)
        self.assertEqual(self.get("school-staff-detail", self.tb.pk).status_code, 404)
        self.assertEqual(self.get("school-staff-dependencies", self.tb.pk).status_code, 404)
        r = self.client.patch(self.url("school-staff-detail", self.tb.pk), {"position": "Hacker"})
        self.assertEqual(r.status_code, 404)
        self.assertEqual(self.get("school-staff-detail", self.ta.pk).status_code, 200)
        r = self.client.patch(self.url("school-staff-detail", self.ta.pk), {"position": "Katta o'qituvchi"})
        self.assertEqual(r.status_code, 200, r.content)
        self.login(self.owner)
        self.assertEqual(self.get("school-staff-detail", self.tb.pk).json()["position"], "")

    def test_dependencies_count_only_own_branch(self):
        self.login(self.adm)
        d = self.get("school-staff-dependencies", self.ta.pk).json()
        self.assertEqual({a["class_name"] for a in d["assignments"]}, {self.a["name"]})


class ReportIsolationTests(FinanceBase):
    def test_reports_only_own_branch(self):
        self.login(self.acc)
        d = self.get("school-report-overview", **{"from": "2026-09-01", "to": "2026-12-31"}).json()
        self.assertEqual((d["branch"], d["students"]["total"], d["classes"]["count"]), (self.ba.pk, 1, 1))
        self.assertEqual((d["finance"]["income"], d["finance"]["receivable"]), ("400000.00", d["finance"]["receivable"]))
        f = self.get("school-report-finance", **{"from": "2026-09-01", "to": "2026-12-31"}).json()
        self.assertEqual((f["income"]["total"], f["receivable"]["debtors"]), ("400000.00", 1))
        r = self.get("school-report-finance", branch=self.bb.pk, **{"from": "2026-09-01", "to": "2026-12-31"})
        self.assertEqual(self.denied(r), (403, "branch_forbidden"))
        self.login(self.owner)
        f = self.get("school-report-finance", **{"from": "2026-09-01", "to": "2026-12-31"}).json()
        self.assertEqual(f["income"]["total"], "1100000.00")
