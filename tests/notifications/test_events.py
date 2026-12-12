from datetime import datetime, timedelta, timezone as dt_tz
from decimal import Decimal
from io import StringIO

from django.core.management import call_command
from django.utils import timezone

from apps.billing.models import Plan, Subscription
from apps.crm.models import Guardian
from apps.marketplace.models import AdPlacement, Listing, Promotion
from apps.notifications import events
from apps.notifications.models import Notification, OutboxMessage
from apps.organizations.models import Organization
from apps.organizations.roles import Role
from apps.school.models import SchoolStudent, SchoolStudentGuardian
from tests.organizations.helpers import TenantTestCase
from tests.school.test_journal import JB
from tests.school.test_tuition import TU


class SubscriptionReminderTests(TenantTestCase):
    def setUp(self):
        self.owner = self.make_user("own")
        self.org = self.make_org("Markaz", owner=self.owner)
        self.plan = Plan.objects.create(code="std", name="Std", price_monthly=Decimal("1"))
        self.now = timezone.now()

    def trial(self, hours_left, org=None):
        Subscription.objects.filter(organization=org or self.org).delete()
        return Subscription.objects.create(
            organization=org or self.org, plan=self.plan, status=Subscription.Status.TRIALING,
            trial_started_at=self.now - timedelta(days=10), trial_ends_at=self.now + timedelta(hours=hours_left))

    def emails(self):
        return OutboxMessage.objects.filter(channel="email")

    def test_trial_ending_soon_notifies_once_per_bucket(self):
        self.trial(48)
        self.assertEqual(events.subscription_expiry_reminders(self.now), 1)
        self.assertEqual(events.subscription_expiry_reminders(self.now), 0)  # takror yo'q
        self.assertEqual(Notification.objects.filter(kind="subscription.expiring").count(), 1)
        e = self.emails().get()
        self.assertEqual(e.recipient, "own@example.com")
        self.assertIn("sinov muddati", e.body)
        # 1 kun qolganda yangi (ikkinchi) eslatma
        self.assertEqual(events.subscription_expiry_reminders(self.now + timedelta(hours=30)), 1)
        self.assertEqual(self.emails().count(), 2)
        self.assertEqual(Notification.objects.filter(kind="subscription.expiring").count(), 2)

    def test_far_or_finished_trial_is_ignored(self):
        self.trial(24 * 10)
        self.assertEqual(events.subscription_expiry_reminders(self.now), 0)
        self.trial(-5)
        self.assertEqual(events.subscription_expiry_reminders(self.now), 0)
        self.assertEqual(OutboxMessage.objects.count(), 0)

    def test_unverified_email_gets_only_in_app(self):
        from django.contrib.auth import get_user_model

        get_user_model().objects.filter(pk=self.owner.pk).update(email_verified_at=None)
        self.trial(24)
        self.assertEqual(events.subscription_expiry_reminders(self.now), 0)
        self.assertEqual(Notification.objects.filter(kind="subscription.expiring").count(), 1)
        self.assertEqual(OutboxMessage.objects.count(), 0)

    def test_only_owner_and_director_are_told(self):
        other = self.make_user("adm")
        self.join(other, self.org, Role.ADMIN)
        self.trial(24)
        events.subscription_expiry_reminders(self.now)
        self.assertEqual(list(Notification.objects.values_list("user_id", flat=True)), [self.owner.pk])


class PromotionReminderTests(TenantTestCase):
    def test_active_promotion_ending_soon(self):
        owner = self.make_user("own")
        org = self.make_org("Markaz", owner=owner)
        listing = Listing.objects.create(organization=org, kind="center", title="Ingliz tili", description="T",
                                         region="tashkent_city", phone="+998900000000", status="published")
        place = AdPlacement.objects.create(code="top", name="Tepa", price_per_day=Decimal("10"))
        now = timezone.now()
        p = Promotion.objects.create(listing=listing, organization=org, placement=place, days=5, status="active",
                                     starts_at=now - timedelta(days=4), ends_at=now + timedelta(hours=20))
        self.assertEqual(events.promotion_expiry_reminders(now), 1)
        self.assertEqual(events.promotion_expiry_reminders(now), 0)
        self.assertIn("Ingliz tili", OutboxMessage.objects.get().body)
        Promotion.objects.filter(pk=p.pk).update(status="expired")
        OutboxMessage.objects.all().delete()
        self.assertEqual(events.promotion_expiry_reminders(now + timedelta(hours=1)), 0)


class AbsenceTests(JB):
    def setUp(self):
        super().setUp()
        r = self.client.post(self.url("school-lesson-list"), {
            "assignment": self.as_a_math["id"], "date": "2026-10-15", "period": self.periods[2]["id"]})
        self.assertEqual(r.status_code, 201, r.content)
        self.today_lesson = r.json()
        g = Guardian.objects.create(organization=self.org, full_name="Ota", phone="+998 90 111 22 33")
        SchoolStudentGuardian.objects.create(student=SchoolStudent.objects.get(pk=self.s1["id"]), guardian=g,
                                             is_primary=True)

    def settings(self, **kw):
        r = self.client.patch(self.url("school-settings"), kw)
        self.assertEqual(r.status_code, 200, r.content)

    def sms(self):
        return OutboxMessage.objects.filter(channel="sms")

    def test_off_by_default(self):
        self.mark(self.today_lesson, [(self.s1, "absent")])
        self.assertEqual(self.sms().count(), 0)

    def test_absent_sends_one_sms_even_if_marked_again(self):
        self.settings(notify_absence=True)
        self.mark(self.today_lesson, [(self.s1, "absent"), (self.s2, "absent")])
        m = self.sms().get()  # s2 ning ota-onasi yo'q
        self.assertEqual(m.recipient, "998901112233")
        self.assertIn("Ali Valiyev", m.body)
        self.assertIn("15.10.2026", m.body)
        self.assertIn("Matematika", m.body)
        self.mark(self.today_lesson, [(self.s1, "absent")])
        self.mark(self.today_lesson, [(self.s1, "present")])
        self.mark(self.today_lesson, [(self.s1, "absent")])
        self.assertEqual(self.sms().count(), 1)

    def test_present_excused_and_default_status(self):
        self.settings(notify_absence=True)
        self.mark(self.today_lesson, [(self.s1, "excused")])
        self.mark(self.today_lesson, [(self.s2, "late")])
        self.assertEqual(self.sms().count(), 0)
        l2 = self.l_phys  # eski dars (5-oktabr): xabar ketmaydi
        self.mark(l2, [(self.s1, "absent")])
        self.assertEqual(self.sms().count(), 0)

    def test_default_absent_marks_everyone_not_listed(self):
        self.settings(notify_absence=True)
        self.mark(self.today_lesson, [(self.s2, "present")], default_status="absent")
        self.assertEqual(self.sms().count(), 1)  # faqat s1

    def test_bad_phone_does_not_break_marking(self):
        self.settings(notify_absence=True)
        Guardian.objects.update(phone="abc")
        self.mark(self.today_lesson, [(self.s1, "absent")])
        self.assertEqual(self.sms().count(), 0)

    def test_settings_roles(self):
        self.as_role("t", Role.TEACHER)
        r = self.client.patch(self.url("school-settings"), {"notify_absence": True})
        self.assertEqual(r.status_code, 403)


class SchoolDebtReminderTests(TU):
    NOW = datetime(2026, 10, 15, 9, 0, tzinfo=dt_tz.utc)

    def sms(self):
        return OutboxMessage.objects.filter(channel="sms")

    def test_off_by_default_then_on(self):
        self.contract(self.s1, payer_phone="+998 91 000 00 01")
        self.assertEqual(events.school_debt_reminders(self.NOW), 0)
        self.client.patch(self.url("school-settings"), {"notify_debt": True})
        self.assertEqual(events.school_debt_reminders(self.NOW), 1)
        m = self.sms().get()
        self.assertEqual(m.recipient, "998910000001")
        self.assertIn("2 000 000", m.body)
        self.assertIn("Valiyev Ali", m.body)
        self.assertEqual(events.school_debt_reminders(self.NOW), 0)  # shu oyda takror yo'q
        nxt = datetime(2026, 11, 3, 9, 0, tzinfo=dt_tz.utc)
        self.assertEqual(events.school_debt_reminders(nxt), 1)  # yangi oy — yana

    def test_paid_terminated_and_no_phone_are_skipped(self):
        self.client.patch(self.url("school-settings"), {"notify_debt": True})
        c1 = self.contract(self.s1, payer_phone="+998 91 000 00 01")
        self.pay(c1, "2000000")
        c2 = self.contract(self.s2, payer_phone="+998 91 000 00 02")
        self.client.post(self.url("school-contract-terminate", c2["id"]), {})
        self.assertEqual(events.school_debt_reminders(self.NOW), 0)

    def test_falls_back_to_guardian_phone(self):
        self.client.patch(self.url("school-settings"), {"notify_debt": True})
        self.contract(self.s1)
        g = Guardian.objects.create(organization=self.org, full_name="Ota", phone="+998 90 555 66 77")
        SchoolStudentGuardian.objects.create(student=SchoolStudent.objects.get(pk=self.s1["id"]), guardian=g,
                                             is_primary=True)
        self.assertEqual(events.school_debt_reminders(self.NOW), 1)
        self.assertEqual(self.sms().get().recipient, "998905556677")

    def test_other_school_is_not_affected(self):
        o2 = self.make_user("o2")
        org2 = self.make_school("Boshqa", o2)
        self.contract(self.s1, payer_phone="+998 91 000 00 01")
        self.client.patch(self.url("school-settings"), {"notify_debt": True})
        self.assertEqual(events.school_debt_reminders(self.NOW), 1)
        self.assertEqual(Organization.objects.get(pk=org2.pk).pk, org2.pk)
        self.assertEqual(self.sms().get().organization_id, self.org.pk)


class CommandTests(TenantTestCase):
    def test_runs_and_reports(self):
        out = StringIO()
        call_command("send_event_messages", stdout=out)
        self.assertIn("subscription: 0", out.getvalue())
        self.assertIn("school_debt: 0", out.getvalue())
