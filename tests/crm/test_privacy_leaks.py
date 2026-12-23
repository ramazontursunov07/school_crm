"""Ma'lumot sizib chiqishi: boshqa filial guruhi nomi va hamkasblar aloqa ma'lumoti."""

from apps.organizations.models import Branch
from apps.organizations.roles import Role
from tests.crm.test_schedule import Base


class ConflictMessageTests(Base):
    def test_other_branch_group_name_is_not_leaked(self):
        a = Branch.objects.get(organization=self.org)
        b = Branch.objects.create(organization=self.org, name="Chilonzor")
        g2 = self.make_group("Maxfiy-guruh", self.teacher)
        self.group.branch = a
        self.group.save()
        g2.branch = b
        g2.save()
        self.slot(group=g2, start="10:00", end="11:00", room=None)
        r = self.client.post(self.url("slot-list", self.group.pk),
                             {"weekday": 0, "start_time": "10:30", "end_time": "11:30"})
        self.assertEqual(r.status_code, 409, r.content)
        body = r.content.decode()
        self.assertNotIn("Maxfiy-guruh", body)
        self.assertIn("Chilonzor", body)

    def test_same_branch_conflict_still_names_the_group(self):
        g2 = self.make_group("Ochiq-guruh", self.teacher)
        self.slot(group=g2, start="10:00", end="11:00", room=None)
        r = self.client.post(self.url("slot-list", self.group.pk),
                             {"weekday": 0, "start_time": "10:30", "end_time": "11:30"})
        self.assertEqual(r.status_code, 409)
        self.assertIn("Ochiq-guruh", r.content.decode())


class MemberContactTests(Base):
    def test_teacher_does_not_see_colleague_contacts(self):
        self.owner.email, self.owner.phone = "owner@example.com", "+998901234567"
        self.owner.save()
        self.teacher.email = "t@example.com"
        self.teacher.save()
        rows = self.client.get(self.url("member-list")).json()
        rows = rows["results"] if isinstance(rows, dict) else rows
        self.assertTrue(any(x["user"]["email"] == "owner@example.com" for x in rows))
        self.login(self.teacher)
        rows = self.client.get(self.url("member-list")).json()
        rows = rows["results"] if isinstance(rows, dict) else rows
        by = {x["user"]["id"]: x["user"] for x in rows}
        self.assertEqual((by[self.owner.pk]["email"], by[self.owner.pk]["phone"]), ("", ""))
        self.assertEqual(by[self.teacher.pk]["email"], "t@example.com")
        self.assertIn("first_name", by[self.owner.pk])  # ism ko'rinadi

    def test_admin_sees_contacts(self):
        self.teacher.email = "t@example.com"
        self.teacher.save()
        adm = self.make_user("adm")
        self.join(adm, self.org, Role.ADMIN)
        self.login(adm)
        rows = self.client.get(self.url("member-list")).json()
        rows = rows["results"] if isinstance(rows, dict) else rows
        self.assertIn("t@example.com", [x["user"]["email"] for x in rows])
        