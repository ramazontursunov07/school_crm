"""Filial va tashkilot izolyatsiyasi (CRM): filialga biriktirilgan xodim faqat o'z filialini ko'radi."""

from datetime import date, time

from django.urls import get_resolver, reverse

from apps.crm.models import Expense, Group, Lead, Lesson, Room, Student
from apps.organizations.models import Branch, Membership
from apps.organizations.permissions import OrganizationScopedMixin
from apps.organizations.roles import Role
from tests.crm.test_groups import GroupBase


def results(r):
    assert r.status_code == 200, r.content
    body = r.json()
    return body["results"] if isinstance(body, dict) and "results" in body else body


class BranchBase(GroupBase):
    """Ikki filial: A (asosiy) va B. Egasi har ikkisida ma'lumot yaratadi."""

    def setUp(self):
        super().setUp()
        self.a = Branch.objects.get(organization=self.org)
        self.b = Branch.objects.create(organization=self.org, name="B filial")
        self.course_ = self.course()
        self.sa = self.new_student("A-talaba", "+998901110001", self.a)
        self.sb = self.new_student("B-talaba", "+998901110002", self.b)
        self.ga = self.group(self.course_, name="A-guruh", branch=self.a.pk)
        self.gb = self.group(self.course_, name="B-guruh", branch=self.b.pk)
        for g, s in ((self.ga, self.sa), (self.gb, self.sb)):
            r = self.enroll(g, s)
            self.assertEqual(r.status_code, 201, r.content)
            r = self.client.post(self.url("fin-payment-list"), {"student": s["id"], "group": g["id"], "amount": "1000"})
            self.assertEqual(r.status_code, 201, r.content)
        self.lead_a = Lead.objects.create(organization=self.org, name="A-mijoz", phone="+998901112001", branch=self.a)
        self.lead_b = Lead.objects.create(organization=self.org, name="B-mijoz", phone="+998901112002", branch=self.b)
        self.room_a = Room.objects.create(organization=self.org, name="A-xona", branch=self.a)
        self.room_b = Room.objects.create(organization=self.org, name="B-xona", branch=self.b)
        self.exp_a = Expense.objects.create(organization=self.org, branch=self.a, amount=100, spent_at=date.today())
        self.exp_b = Expense.objects.create(organization=self.org, branch=self.b, amount=200, spent_at=date.today())
        self.les_a = Lesson.objects.create(group_id=self.ga["id"], date=date.today(), start_time=time(9), end_time=time(10))
        self.les_b = Lesson.objects.create(group_id=self.gb["id"], date=date.today(), start_time=time(9), end_time=time(10))
        self.adm = self.staff("adm_a", Role.ADMIN, self.a)
        self.acc = self.staff("acc_a", Role.ACCOUNTANT, self.a)

    def new_student(self, name, phone, branch):
        r = self.client.post(self.url("student-list"), {"first_name": name, "phone": phone, "branch": branch.pk})
        self.assertEqual(r.status_code, 201, r.content)
        return r.json()

    def staff(self, name, role, branch):
        u = self.make_user(name)
        self.join(u, self.org, role, branch=branch)
        return u

    def as_(self, user):
        self.login(user)


class BranchRestrictedReadTests(BranchBase):
    def test_lists_show_only_own_branch(self):
        self.as_(self.adm)
        self.assertEqual([s["first_name"] for s in results(self.client.get(self.url("student-list")))], ["A-talaba"])
        self.assertEqual([g["name"] for g in results(self.client.get(self.url("group-list")))], ["A-guruh"])
        self.assertEqual([x["name"] for x in results(self.client.get(self.url("lead-list")))], ["A-mijoz"])
        self.assertEqual([x["name"] for x in results(self.client.get(self.url("room-list")))], ["A-xona"])
        self.assertEqual(len(results(self.client.get(self.url("lesson-list")))), 1)
        # boshqa filialni so'rov parametri bilan ham ochib bo'lmaydi
        self.assertEqual(results(self.client.get(self.url("student-list"), {"branch": self.b.pk})), [])

    def test_other_branch_objects_are_404(self):
        self.as_(self.adm)
        for name, pk in (("student-detail", self.sb["id"]), ("group-detail", self.gb["id"]),
                         ("lead-detail", self.lead_b.pk), ("room-detail", self.room_b.pk),
                         ("lesson-detail", self.les_b.pk), ("student-balance", self.sb["id"]),
                         ("student-enrollments", self.sb["id"]), ("group-enrollments", self.gb["id"]),
                         ("student-attendance-summary", self.sb["id"]), ("group-attendance-summary", self.gb["id"]),
                         ("lesson-attendance", self.les_b.pk), ("group-gradebook", self.gb["id"]),
                         ("student-grades", self.sb["id"]), ("slot-list", self.gb["id"])):
            self.assertEqual(self.client.get(self.url(name, pk)).status_code, 404, name)
        own = self.client.get(self.url("student-detail", self.sa["id"]))
        self.assertEqual(own.status_code, 200)

    def test_other_branch_cannot_be_modified(self):
        self.as_(self.adm)
        self.assertEqual(self.client.patch(self.url("student-detail", self.sb["id"]), {"note": "x"}).status_code, 404)
        self.assertEqual(self.client.patch(self.url("group-detail", self.gb["id"]), {"name": "x"}).status_code, 404)
        self.assertEqual(self.client.patch(self.url("lead-detail", self.lead_b.pk), {"note": "x"}).status_code, 404)
        self.assertEqual(self.client.patch(self.url("room-detail", self.room_b.pk), {"name": "x"}).status_code, 404)
        self.assertEqual(self.client.post(self.url("lead-convert", self.lead_b.pk), {}).status_code, 404)
        self.assertEqual(self.client.post(self.url("lesson-cancel", self.les_b.pk), {"reason": "x"}).status_code, 404)
        self.assertEqual(Student.objects.get(pk=self.sb["id"]).note, "")
        self.assertEqual(Group.objects.get(pk=self.gb["id"]).name, "B-guruh")

    def test_enrollment_across_branches_is_blocked(self):
        self.as_(self.adm)
        # o'z guruhiga boshqa filial o'quvchisini yozib bo'lmaydi
        self.assertEqual(self.enroll(self.ga, self.sb).status_code, 404)
        # boshqa filial guruhiga o'z o'quvchisini ham
        self.assertEqual(self.enroll(self.gb, self.sa).status_code, 404)

    def test_guardians_of_other_branch_hidden(self):
        owner_client = self.client
        r = owner_client.post(self.url("guardian-list"), {"full_name": "B ota", "phone": "+998901119999"})
        self.assertEqual(r.status_code, 201, r.content)
        gid = r.json()["id"]
        self.assertEqual(owner_client.post(self.url("student-guardian-link", self.sb["id"]),
                                           {"guardian": gid, "relation": "father"}).status_code, 201)
        self.as_(self.adm)
        self.assertEqual(self.client.get(self.url("guardian-detail", gid)).status_code, 404)
        self.assertEqual(results(self.client.get(self.url("guardian-list"))), [])
        # o'z filiali o'quvchisiga ulashga urinish ham, boshqasiga ulash ham
        self.assertEqual(self.client.post(self.url("student-guardian-link", self.sb["id"]),
                                          {"guardian": gid, "relation": "mother"}).status_code, 404)


class BranchRestrictedWriteTests(BranchBase):
    def test_create_defaults_to_own_branch_and_blocks_other(self):
        self.as_(self.adm)
        r = self.client.post(self.url("student-list"), {"first_name": "Yangi", "phone": "+998901110010"})
        self.assertEqual(r.status_code, 201, r.content)
        self.assertEqual(Student.objects.get(pk=r.json()["id"]).branch_id, self.a.pk)
        r = self.client.post(self.url("student-list"), {"first_name": "Begona", "phone": "+998901110011",
                                                        "branch": self.b.pk})
        self.assertEqual(r.status_code, 403)
        self.assertEqual(self.error_code(r), "branch_forbidden")
        self.assertFalse(Student.objects.filter(first_name="Begona").exists())
        r = self.client.post(self.url("lead-list"), {"name": "Mijoz", "phone": "+998901110012", "branch": self.b.pk})
        self.assertEqual(r.status_code, 403)
        r = self.client.post(self.url("room-list"), {"name": "Yangi xona", "branch": self.b.pk})
        self.assertEqual(r.status_code, 403)
        r = self.client.post(self.url("room-list"), {"name": "Yangi xona"})
        self.assertEqual(Room.objects.get(pk=r.json()["id"]).branch_id, self.a.pk)
        r = self.client.post(self.url("group-list"), {"name": "Begona guruh", "course": self.course_["id"],
                                                     "teacher": self.teacher.pk, "branch": self.b.pk})
        self.assertEqual(r.status_code, 403, r.content)

    def test_cannot_move_record_to_other_branch(self):
        self.as_(self.adm)
        self.assertEqual(self.client.patch(self.url("student-detail", self.sa["id"]),
                                           {"branch": self.b.pk}).status_code, 403)
        self.assertEqual(self.client.patch(self.url("group-detail", self.ga["id"]),
                                           {"branch": self.b.pk}).status_code, 403)
        self.assertEqual(Student.objects.get(pk=self.sa["id"]).branch_id, self.a.pk)

    def test_convert_lead_in_own_branch_only(self):
        self.as_(self.adm)
        r = self.client.post(self.url("lead-convert", self.lead_a.pk), {"branch": self.b.pk}, format="json")
        self.assertEqual(r.status_code, 403, r.content)
        r = self.client.post(self.url("lead-convert", self.lead_a.pk), {}, format="json")
        self.assertEqual(r.status_code, 201, r.content)
        self.assertEqual(Student.objects.get(pk=r.json()["id"]).branch_id, self.a.pk)


class BranchRestrictedFinanceTests(BranchBase):
    def test_payments_and_expenses_scoped(self):
        self.as_(self.acc)
        pays = results(self.client.get(self.url("fin-payment-list")))
        self.assertEqual([p["student"] for p in pays], [self.sa["id"]])
        self.assertEqual([e["id"] for e in results(self.client.get(self.url("fin-expense-list")))], [self.exp_a.pk])
        self.assertEqual(self.client.get(self.url("fin-expense-detail", self.exp_b.pk)).status_code, 404)
        self.assertEqual(self.client.post(self.url("fin-expense-void", self.exp_b.pk), {"reason": "x"}).status_code, 404)
        self.assertEqual(self.client.patch(self.url("fin-expense-detail", self.exp_b.pk), {"description": "x"}).status_code, 404)

    def test_other_branch_payment_detail_void_and_create_blocked(self):
        from apps.crm.models import TuitionPayment

        pay_b = TuitionPayment.objects.get(student_id=self.sb["id"])
        self.as_(self.acc)
        self.assertEqual(self.client.get(self.url("fin-payment-detail", pay_b.pk)).status_code, 404)
        self.assertEqual(self.client.post(self.url("fin-payment-void", pay_b.pk), {"reason": "x"}).status_code, 404)
        r = self.client.post(self.url("fin-payment-list"), {"student": self.sb["id"], "group": self.gb["id"],
                                                           "amount": "5"})
        self.assertEqual(r.status_code, 400)
        r = self.client.post(self.url("fin-payment-list"), {"student": self.sa["id"], "group": self.gb["id"],
                                                           "amount": "5"})
        self.assertEqual(r.status_code, 400)
        self.assertEqual(TuitionPayment.objects.count(), 2)

    def test_expense_create_branch_rules(self):
        self.as_(self.acc)
        r = self.client.post(self.url("fin-expense-list"), {"amount": "50", "spent_at": str(date.today()),
                                                           "category": "other", "branch": self.b.pk})
        self.assertEqual(r.status_code, 403)
        r = self.client.post(self.url("fin-expense-list"), {"amount": "50", "spent_at": str(date.today()),
                                                           "category": "other"})
        self.assertEqual(r.status_code, 201, r.content)
        self.assertEqual(Expense.objects.get(pk=r.json()["id"]).branch_id, self.a.pk)

    def test_debtors_summary_balance_and_exports_scoped(self):
        self.as_(self.acc)
        d = self.client.get(self.url("fin-debtors")).json()
        self.assertNotIn(self.sb["id"], {x["student"] for x in d["results"]})
        s = self.client.get(self.url("fin-summary")).json()
        self.assertEqual(str(s["income"]), "1000.00")
        self.assertEqual(str(s["expense"]), "100.00")
        self.assertEqual(self.client.get(self.url("student-balance", self.sb["id"])).status_code, 404)
        csv = b"".join(self.client.get(self.url("fin-payment-export")).streaming_content).decode("utf-8")
        self.assertIn("A-talaba", csv)
        self.assertNotIn("B-talaba", csv)
        csv = b"".join(self.client.get(self.url("fin-debtors-export")).streaming_content).decode("utf-8")
        self.assertNotIn("B-talaba", csv)

    def test_salary_limited_to_branch_staff(self):
        ta = self.staff("t_a", Role.TEACHER, self.a)
        tb = self.staff("t_b", Role.TEACHER, self.b)
        self.client.force_authenticate(self.owner)
        for u in (ta, tb):
            r = self.client.post(self.url("salary-scheme-list"), {"user": u.pk, "kind": "fixed", "amount": "100",
                                                                 "effective_from": "2026-01-01"})
            self.assertEqual(r.status_code, 201, r.content)
        self.assertEqual(len(results(self.client.get(self.url("salary-scheme-list")))), 2)
        self.as_(self.acc)
        self.assertEqual({x["user"] for x in results(self.client.get(self.url("salary-scheme-list")))}, {ta.pk})
        r = self.client.post(self.url("salary-scheme-list"), {"user": tb.pk, "kind": "fixed", "amount": "5",
                                                             "effective_from": "2026-01-01"})
        self.assertEqual(r.status_code, 400)
        r = self.client.post(self.url("salary-sheet-generate"), {"month": "2026-11", "user": tb.pk})
        self.assertEqual(r.status_code, 400)
        r = self.client.post(self.url("salary-sheet-generate"), {"month": "2026-11"})
        self.assertEqual(r.status_code, 200, r.content)
        users = {x["user"] for x in results(self.client.get(self.url("salary-sheet-list")))}
        self.assertEqual(users, {ta.pk})
        r = self.client.post(self.url("salary-payment-list"), {"user": tb.pk, "amount": "10", "kind": "salary",
                                                              "method": "cash"})
        self.assertEqual(r.status_code, 400)
        self.assertEqual({x["user"] for x in self.client.get(self.url("salary-balances")).json()}, {ta.pk})


class BranchUnrestrictedTests(BranchBase):
    def test_unassigned_admin_sees_everything(self):
        u = self.staff("adm_all", Role.ADMIN, None)
        self.as_(u)
        self.assertEqual(len(results(self.client.get(self.url("student-list")))), 2)
        self.assertEqual(len(results(self.client.get(self.url("group-list")))), 2)
        self.assertEqual(self.client.get(self.url("student-detail", self.sb["id"])).status_code, 200)

    def test_director_and_owner_see_everything_even_with_branch(self):
        d = self.staff("dir_a", Role.DIRECTOR, self.a)
        self.as_(d)
        self.assertEqual(len(results(self.client.get(self.url("student-list")))), 2)
        self.assertEqual(self.client.get(self.url("group-detail", self.gb["id"])).status_code, 200)
        Membership.objects.filter(user=self.owner).update(branch=self.a)
        self.as_(self.owner)
        self.assertEqual(len(results(self.client.get(self.url("student-list")))), 2)


class CrossOrganizationSweepTests(BranchBase):
    """Boshqa tashkilot a'zosi bu tashkilotning HECH BIR endpointiga kira olmaydi (barcha usullar)."""

    def _org_routes(self):
        def walk(patterns, prefix=""):
            for p in patterns:
                s = prefix + str(p.pattern)
                if hasattr(p, "url_patterns"):
                    yield from walk(p.url_patterns, s)
                else:
                    yield p, s

        for p, route in walk(get_resolver().url_patterns):
            if "org_id" in route:
                yield p, route

    def test_every_org_route_rejects_foreign_users(self):
        outsider = self.make_user("outsider")
        other = self.make_org("Boshqa markaz", owner=outsider)
        self.login(outsider)
        checked = 0
        for pattern, route in self._org_routes():
            cls = getattr(pattern.callback, "cls", None) or getattr(pattern.callback, "view_class", None)
            self.assertTrue(issubclass(cls, OrganizationScopedMixin), route)
            url = "/" + route
            url = url.replace("<int:org_id>", str(self.org.pk))
            for conv in ("<int:pk>", "<int:slot_id>", "<int:enrollment_id>", "<int:guardian_id>", "<int:level_id>"):
                url = url.replace(conv, "1")
            import re

            url = re.sub(r"<[^>]+>", "1", url).replace("^", "").replace("$", "")
            for method in ("get", "post", "patch", "put", "delete"):
                r = getattr(self.client, method)(url, {}, format="json")
                self.assertIn(r.status_code, (404, 405), f"{method.upper()} {url} -> {r.status_code}")
                checked += 1
        self.assertGreater(checked, 500)
        # boshqa tashkilotning o'z yo'li ishlaydi (nazorat)
        self.assertEqual(self.client.get(reverse("student-list", args=[other.pk])).status_code, 200)

    def test_anonymous_gets_401_or_403(self):
        self.client.force_authenticate(None)
        for name in ("student-list", "group-list", "fin-payment-list", "salary-scheme-list"):
            self.assertIn(self.client.get(self.url(name)).status_code, (401, 403))

    def test_foreign_org_object_ids_are_not_reachable(self):
        """O'z tashkilotining URL'iga boshqa tashkilot obyektining ID'sini yuborib bo'lmaydi."""
        outsider = self.make_user("outsider2")
        other = self.make_org("Boshqa markaz 2", owner=outsider)
        self.login(outsider)
        for name, pk in (("student-detail", self.sa["id"]), ("group-detail", self.ga["id"]),
                         ("lead-detail", self.lead_a.pk), ("room-detail", self.room_a.pk),
                         ("fin-expense-detail", self.exp_a.pk), ("lesson-detail", self.les_a.pk)):
            self.assertEqual(self.client.get(reverse(name, args=[other.pk, pk])).status_code, 404, name)
        r = self.client.post(reverse("fin-payment-list", args=[other.pk]),
                             {"student": self.sa["id"], "group": self.ga["id"], "amount": "5"})
        self.assertEqual(r.status_code, 400)
        r = self.client.post(reverse("group-enrollments", args=[other.pk, self.ga["id"]]), {"student": self.sa["id"]})
        self.assertEqual(r.status_code, 404)
