from datetime import timedelta
from unittest import mock

from django.core.cache import cache
from django.urls import reverse
from django.utils import timezone

from apps.crm.models import Course, Enrollment, Group, Student
from apps.marketplace.models import Application, Listing
from apps.notifications import services
from apps.notifications.models import Notification
from apps.organizations.models import Organization
from apps.organizations.roles import Role
from tests.organizations.helpers import TenantTestCase


class Base(TenantTestCase):
    def setUp(self):
        cache.clear()
        self.owner = self.make_user("owner")
        self.org = self.make_org("Nur Markaz", owner=self.owner)
        self.login(self.owner)
        self.users = {}
        for name, role in (("director", Role.DIRECTOR), ("admin", Role.ADMIN),
                           ("accountant", Role.ACCOUNTANT), ("teacher", Role.TEACHER)):
            self.users[name] = self.make_user(name)
            self.join(self.users[name], self.org, role)

    def url(self, name, *args, org=None):
        return reverse(name, args=[(org or self.org).pk, *args])

    def notified(self, kind=None):
        qs = Notification.objects.filter(organization=self.org)
        if kind:
            qs = qs.filter(kind=kind)
        return sorted(qs.values_list("user__username", flat=True))


class HookTests(Base):
    def apply(self):
        listing = Listing.objects.create(organization=self.org, kind="center", title="Ingliz", description="T",
                                         region="tashkent_city", phone="+998900000000", status="published")
        client_user = self.make_user("mijoz")
        self.login(client_user)
        r = self.client.post(reverse("application-create", args=[listing.slug]),
                             {"name": "Aziz", "phone": "+998 90 123-45-67", "message": "Narxi?"})
        self.assertEqual(r.status_code, 201, r.content)
        return Application.objects.get()

    def test_application_notifies_owner_director_admin_only(self):
        app = self.apply()
        self.assertEqual(self.notified("application.received"), ["admin", "director", "owner"])
        n = Notification.objects.filter(user=self.owner).get()
        self.assertEqual((n.target_type, n.target_id, n.is_read), ("marketplace.application", app.pk, False))
        self.assertIn("Aziz", n.body)

    def test_notification_failure_does_not_break_application(self):
        with mock.patch("apps.notifications.services.notify_roles", side_effect=RuntimeError("boom")):
            self.apply()
        self.assertEqual(Application.objects.count(), 1)
        self.assertEqual(Notification.objects.count(), 0)

    def test_voided_tuition_payment_notifies_owner_and_director_except_actor(self):
        course = Course.objects.create(organization=self.org, name="C", price_monthly=1)
        group = Group.objects.create(organization=self.org, course=course, name="G", status="active")
        student = Student.objects.create(organization=self.org, first_name="S")
        Enrollment.objects.create(group=group, student=student, joined_at=timezone.localdate() - timedelta(days=5))
        p = self.client.post(self.url("fin-payment-list"), {"student": student.pk, "group": group.pk, "amount": "5000"}).json()
        self.login(self.owner)
        self.client.post(self.url("fin-payment-void", p["id"]), {"reason": "Xato"})
        self.assertEqual(self.notified("payment.voided"), ["director"])  # amalni bajargan egasi o'ziga yubormaydi
        n = Notification.objects.get(kind="payment.voided")
        self.assertIn("Xato", n.body)
        self.assertEqual(n.target_type, "crm.tuitionpayment")

    def test_salary_events_notify_the_employee_only(self):
        teacher = self.users["teacher"]
        self.client.post(self.url("salary-payment-list"), {"user": teacher.pk, "amount": "100000", "kind": "advance"})
        self.assertEqual(self.notified("salary.paid"), ["teacher"])
        today = timezone.localdate()
        past = (today.replace(day=1) - timedelta(days=40)).replace(day=1)
        self.client.post(self.url("salary-scheme-list"), {"user": teacher.pk, "kind": "fixed", "amount": "1000",
                                                         "effective_from": str(past - timedelta(days=60))})
        self.client.post(self.url("salary-sheet-generate"), {"month": past.strftime("%Y-%m")})
        from apps.crm.models import SalarySheet

        self.client.post(self.url("salary-sheet-approve", SalarySheet.objects.get().pk))
        self.assertEqual(self.notified("salary.approved"), ["teacher"])


class ServiceTests(Base):
    def test_notify_skips_non_members_and_inactive(self):
        stranger = self.make_user("stranger")
        from apps.organizations.models import Membership

        Membership.objects.filter(user=self.users["teacher"], organization=self.org).update(is_active=False)
        n = services.notify(organization=self.org, users=[stranger, self.users["teacher"], self.users["admin"]],
                            kind="x", title="Salom")
        self.assertEqual(n, 1)
        self.assertEqual(self.notified("x"), ["admin"])

    def test_notify_truncates_long_text_and_handles_empty(self):
        self.assertEqual(services.notify(organization=self.org, users=[], kind="x", title="t"), 0)
        services.notify(organization=self.org, users=[self.owner], kind="x", title="t" * 500, body="b" * 900)
        n = Notification.objects.get()
        self.assertEqual((len(n.title), len(n.body)), (200, 500))


class ApiTests(Base):
    def setUp(self):
        super().setUp()
        for i in range(3):
            services.notify(organization=self.org, users=[self.owner], kind="a" if i < 2 else "b", title=f"N{i}")
        services.notify(organization=self.org, users=[self.users["admin"]], kind="a", title="Admin uchun")

    def test_list_is_personal_and_filterable(self):
        r = self.client.get(self.url("notification-list")).json()
        self.assertEqual((r["count"], [x["title"] for x in r["results"]]), (3, ["N2", "N1", "N0"]))
        self.assertEqual(self.client.get(self.url("notification-list"), {"kind": "b"}).json()["count"], 1)
        self.login(self.users["admin"])
        self.assertEqual([x["title"] for x in self.client.get(self.url("notification-list")).json()["results"]],
                         ["Admin uchun"])

    def test_unread_count_mark_read_and_filter(self):
        self.assertEqual(self.client.get(self.url("notification-unread-count")).json(), {"count": 3})
        first = Notification.objects.filter(user=self.owner).last()
        r = self.client.post(self.url("notification-read", first.pk))
        self.assertEqual((r.status_code, r.json()["is_read"]), (200, True))
        stamp = Notification.objects.get(pk=first.pk).read_at
        self.assertIsNotNone(stamp)
        self.client.post(self.url("notification-read", first.pk))  # takroriy: o'zgarmaydi
        self.assertEqual(Notification.objects.get(pk=first.pk).read_at, stamp)
        self.assertEqual(self.client.get(self.url("notification-unread-count")).json(), {"count": 2})
        self.assertEqual(self.client.get(self.url("notification-list"), {"unread": "1"}).json()["count"], 2)

    def test_cannot_touch_other_users_notification(self):
        theirs = Notification.objects.filter(user=self.users["admin"]).get()
        self.assertEqual(self.client.post(self.url("notification-read", theirs.pk)).status_code, 404)
        self.assertFalse(Notification.objects.get(pk=theirs.pk).is_read)

    def test_read_all_only_mine(self):
        r = self.client.post(self.url("notification-read-all"))
        self.assertEqual(r.json(), {"updated": 3})
        self.assertEqual(self.client.post(self.url("notification-read-all")).json(), {"updated": 0})
        self.assertFalse(Notification.objects.get(user=self.users["admin"]).is_read)

    def test_organization_isolation(self):
        other_owner = self.make_user("o2")
        other = self.make_org("Boshqa", owner=other_owner)
        services.notify(organization=other, users=[other_owner], kind="a", title="Boshqa tashkilot")
        self.login(other_owner)
        r = self.client.get(self.url("notification-list", org=other)).json()
        self.assertEqual([x["title"] for x in r["results"]], ["Boshqa tashkilot"])
        mine = Notification.objects.filter(user=self.owner).first()
        self.assertEqual(self.client.post(self.url("notification-read", mine.pk, org=other)).status_code, 404)
        self.assertEqual(self.client.get(self.url("notification-list")).status_code, 404)  # a'zo emas

    def test_works_for_every_role_and_without_subscription_and_private_school(self):
        from apps.billing.models import Subscription

        for name in ("director", "admin", "accountant", "teacher"):
            self.login(self.users[name])
            self.assertEqual(self.client.get(self.url("notification-list")).status_code, 200, name)
        Subscription.objects.filter(organization=self.org).delete()
        self.login(self.owner)
        self.assertEqual(self.client.post(self.url("notification-read-all")).status_code, 200)
        Organization.objects.filter(pk=self.org.pk).update(type="private_school")
        self.assertEqual(self.client.get(self.url("notification-list")).status_code, 200)

    def test_requires_login(self):
        from rest_framework.test import APIClient

        self.assertIn(APIClient().get(self.url("notification-list")).status_code, (401, 403))
