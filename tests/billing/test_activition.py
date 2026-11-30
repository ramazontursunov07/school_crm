from datetime import datetime, timedelta, timezone as dt_timezone
from decimal import Decimal

from django.test import TestCase
from django.utils import timezone

from apps.audit.models import AuditLog
from apps.billing.models import Plan, Subscription
from apps.billing.services import activate_subscription
from apps.organizations.models import Organization

Status = Subscription.Status


class ActivationTests(TestCase):
    def setUp(self):
        self.plan = Plan.objects.create(
            code="standard",
            name="Standart",
            price_monthly=Decimal("249000"),
            price_yearly=Decimal("2490000"),
        )
        self.org = Organization.objects.create(
            name="Markaz", type=Organization.Type.LEARNING_CENTER
        )

    def pending(self, interval="monthly", price="249000"):
        return Subscription.objects.create(
            organization=self.org,
            plan=self.plan,
            status=Status.PENDING,
            billing_interval=interval,
            price=Decimal(price),
            currency="UZS",
        )

    def running_trial(self):
        now = timezone.now()
        return Subscription.objects.create(
            organization=self.org,
            plan=self.plan,
            trial_started_at=now - timedelta(days=3),
            trial_ends_at=now + timedelta(days=11),
        )

    def test_monthly_activation_starts_a_calendar_month(self):
        now = datetime(2026, 1, 31, 12, 0, tzinfo=dt_timezone.utc)

        sub = activate_subscription(self.pending(), now=now)

        self.assertEqual(sub.status, Status.ACTIVE)
        self.assertEqual(sub.activated_at, now)
        self.assertEqual(sub.current_period_start, now)
        self.assertEqual(sub.current_period_end, datetime(2026, 2, 28, 12, 0, tzinfo=dt_timezone.utc))

    def test_yearly_activation_starts_a_calendar_year(self):
        now = datetime(2028, 2, 29, tzinfo=dt_timezone.utc)

        sub = activate_subscription(self.pending("yearly", "2490000"), now=now)

        self.assertEqual(sub.current_period_end, datetime(2029, 2, 28, tzinfo=dt_timezone.utc))

    def test_agreed_price_is_kept(self):
        pending = self.pending()
        Plan.objects.filter(pk=self.plan.pk).update(price_monthly=Decimal("999000"))

        sub = activate_subscription(pending)

        self.assertEqual(sub.price, Decimal("249000"))

    def test_activation_is_saved_and_audited(self):
        sub = activate_subscription(self.pending())

        sub.refresh_from_db()
        self.assertEqual(sub.status, Status.ACTIVE)
        entry = AuditLog.objects.get(action="billing.subscription_activated")
        self.assertEqual(entry.organization, self.org)
        self.assertIsNone(entry.actor)  # to'lov tizimi amalga oshirgan
        self.assertEqual(entry.metadata["plan"], "standard")
        self.assertEqual(entry.metadata["interval"], "monthly")
        self.assertEqual(entry.metadata["price"], "249000.00")

    def test_running_trial_becomes_converted(self):
        trial = self.running_trial()

        activate_subscription(self.pending())

        trial.refresh_from_db()
        self.assertEqual(trial.status, Status.CONVERTED)
        entry = AuditLog.objects.get(action="billing.subscription_activated")
        self.assertEqual(entry.metadata["closed_subscriptions"], [trial.pk])

    def test_ended_active_row_becomes_expired(self):
        now = timezone.now()
        old = Subscription.objects.create(
            organization=self.org, plan=self.plan, status=Status.ACTIVE,
            billing_interval="monthly", price=Decimal("1"), currency="UZS",
            current_period_start=now - timedelta(days=40),
            current_period_end=now - timedelta(days=10),
        )

        activate_subscription(self.pending())

        old.refresh_from_db()
        self.assertEqual(old.status, Status.EXPIRED)

    def test_paid_time_is_never_silently_discarded(self):
        now = timezone.now()
        Subscription.objects.create(
            organization=self.org, plan=self.plan, status=Status.ACTIVE,
            billing_interval="monthly", price=Decimal("1"), currency="UZS",
            current_period_start=now, current_period_end=now + timedelta(days=20),
        )
        pending = self.pending()

        with self.assertRaises(ValueError):
            activate_subscription(pending)

        pending.refresh_from_db()
        self.assertEqual(pending.status, Status.PENDING)

    def test_repeated_activation_changes_nothing(self):
        first_time = datetime(2026, 3, 1, tzinfo=dt_timezone.utc)
        pending = self.pending()
        activate_subscription(pending, now=first_time)

        again = activate_subscription(pending, now=first_time + timedelta(days=5))

        self.assertEqual(again.current_period_start, first_time)
        self.assertEqual(
            AuditLog.objects.filter(action="billing.subscription_activated").count(), 1
        )
        self.assertEqual(Subscription.objects.filter(status=Status.ACTIVE).count(), 1)

    def test_only_pending_subscriptions_can_be_activated(self):
        for status in (Status.EXPIRED, Status.CONVERTED):
            sub = Subscription.objects.create(
                organization=Organization.objects.create(
                    name=f"O-{status}", type=Organization.Type.LEARNING_CENTER
                ),
                plan=self.plan, status=status, billing_interval="monthly",
                price=Decimal("1"), currency="UZS",
            )
            with self.assertRaises(ValueError, msg=status):
                activate_subscription(sub)

    def test_activation_does_not_touch_other_organizations(self):
        other = Organization.objects.create(name="Boshqa", type=Organization.Type.LEARNING_CENTER)
        now = timezone.now()
        other_trial = Subscription.objects.create(
            organization=other, plan=self.plan,
            trial_started_at=now, trial_ends_at=now + timedelta(days=14),
        )

        activate_subscription(self.pending())

        other_trial.refresh_from_db()
        self.assertEqual(other_trial.status, Status.TRIALING)
