from datetime import datetime, timedelta, timezone as dt_timezone
from decimal import Decimal

from django.db import IntegrityError, transaction
from django.test import SimpleTestCase, TestCase
from django.utils import timezone

from apps.billing.models import Plan, Subscription
from apps.billing.services import add_months, period_end
from apps.organizations.models import Organization

Status = Subscription.Status


def utc(*args):
    return datetime(*args, tzinfo=dt_timezone.utc)


class AddMonthsTests(SimpleTestCase):
    def test_simple_month(self):
        self.assertEqual(add_months(utc(2026, 3, 15, 10, 30), 1), utc(2026, 4, 15, 10, 30))

    def test_end_of_month_is_clamped(self):
        self.assertEqual(add_months(utc(2026, 1, 31), 1), utc(2026, 2, 28))
        self.assertEqual(add_months(utc(2028, 1, 31), 1), utc(2028, 2, 29))  # kabisa yil
        self.assertEqual(add_months(utc(2026, 3, 31), 1), utc(2026, 4, 30))

    def test_year_rollover(self):
        self.assertEqual(add_months(utc(2026, 12, 31), 1), utc(2027, 1, 31))
        self.assertEqual(add_months(utc(2026, 11, 30), 3), utc(2027, 2, 28))

    def test_twelve_months_is_a_year_including_leap_day(self):
        self.assertEqual(add_months(utc(2026, 5, 20), 12), utc(2027, 5, 20))
        self.assertEqual(add_months(utc(2028, 2, 29), 12), utc(2029, 2, 28))

    def test_time_and_timezone_are_kept(self):
        result = add_months(utc(2026, 1, 31, 23, 59, 59), 1)

        self.assertEqual((result.hour, result.minute, result.second), (23, 59, 59))
        self.assertEqual(result.tzinfo, dt_timezone.utc)

    def test_period_end_by_interval(self):
        start = utc(2026, 1, 31)

        self.assertEqual(period_end(start, Subscription.Interval.MONTHLY), utc(2026, 2, 28))
        self.assertEqual(period_end(start, Subscription.Interval.YEARLY), utc(2027, 1, 31))


class PaidSubscriptionBase(TestCase):
    def setUp(self):
        self.plan = Plan.objects.create(
            code="start", name="Start", price_monthly=Decimal("100000"), price_yearly=Decimal("1000000")
        )
        self.org = Organization.objects.create(
            name="Markaz", type=Organization.Type.LEARNING_CENTER
        )

    def paid(self, organization=None, **fields):
        now = timezone.now()
        fields.setdefault("status", Status.ACTIVE)
        fields.setdefault("billing_interval", "monthly")
        fields.setdefault("price", Decimal("100000"))
        fields.setdefault("currency", "UZS")
        if fields["status"] == Status.ACTIVE:
            fields.setdefault("current_period_start", now)
            fields.setdefault("current_period_end", now + timedelta(days=30))
        return Subscription.objects.create(
            organization=organization or self.org, plan=self.plan, **fields
        )


class PaidConstraintTests(PaidSubscriptionBase):
    def test_only_one_pending_checkout_per_organization(self):
        self.paid(status=Status.PENDING)

        with self.assertRaises(IntegrityError), transaction.atomic():
            self.paid(status=Status.PENDING)

    def test_pending_does_not_block_an_open_subscription(self):
        self.paid(status=Status.PENDING)
        self.paid()

        self.assertEqual(Subscription.objects.count(), 2)

    def test_only_one_active_subscription_per_organization(self):
        self.paid()

        with self.assertRaises(IntegrityError), transaction.atomic():
            self.paid()

    def test_history_rows_do_not_conflict(self):
        self.paid(status=Status.EXPIRED)
        self.paid(status=Status.EXPIRED)
        self.paid()

        self.assertEqual(Subscription.objects.count(), 3)

    def test_row_must_be_trial_or_paid(self):
        now = timezone.now()
        with self.assertRaises(IntegrityError), transaction.atomic():
            # na sinov, na pullik
            Subscription.objects.create(organization=self.org, plan=self.plan, status=Status.PENDING)
        with self.assertRaises(IntegrityError), transaction.atomic():
            # ham sinov, ham pullik
            self.paid(trial_started_at=now, trial_ends_at=now + timedelta(days=14))

    def test_paid_row_needs_price_and_currency(self):
        for fields in ({"price": None}, {"currency": ""}, {"price": Decimal("-1")}):
            with self.assertRaises(IntegrityError, msg=fields), transaction.atomic():
                self.paid(status=Status.PENDING, **fields)

    def test_free_price_is_allowed(self):
        sub = self.paid(status=Status.PENDING, price=Decimal("0"))
        self.assertEqual(sub.price, 0)

    def test_period_must_be_consistent(self):
        now = timezone.now()
        for start, end in ((now, now), (now, now - timedelta(days=1)), (now, None), (None, now)):
            with self.assertRaises(IntegrityError, msg=(start, end)), transaction.atomic():
                self.paid(
                    status=Status.EXPIRED, current_period_start=start, current_period_end=end
                )

    def test_active_row_needs_a_period(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            self.paid(current_period_start=None, current_period_end=None)


class PaidStatusTests(PaidSubscriptionBase):
    def test_active_within_period(self):
        sub = self.paid()

        self.assertTrue(sub.is_paid)
        self.assertFalse(sub.is_trial)
        self.assertEqual(sub.effective_status(), Status.ACTIVE)
        self.assertTrue(sub.is_usable())
        self.assertEqual(sub.ends_at, sub.current_period_end)
        self.assertEqual(sub.days_left(), 30)

    def test_period_end_makes_it_expired_even_if_status_was_not_updated(self):
        now = timezone.now()
        sub = self.paid(
            current_period_start=now - timedelta(days=35),
            current_period_end=now - timedelta(days=4),  # imtiyozli muddat (3 kun) ham tugagan
        )

        self.assertEqual(sub.status, Status.ACTIVE)
        self.assertEqual(sub.effective_status(), Status.EXPIRED)
        self.assertFalse(sub.is_usable())
        self.assertEqual(sub.days_left(), 0)

    def test_pending_is_not_usable(self):
        sub = self.paid(status=Status.PENDING)

        self.assertEqual(sub.effective_status(), Status.PENDING)
        self.assertFalse(sub.is_usable())
        self.assertEqual(sub.days_left(), 0)
        self.assertIsNone(sub.ends_at)

    def test_converted_and_expired_are_not_usable(self):
        for status in (Status.CONVERTED, Status.EXPIRED):
            self.assertFalse(self.paid(organization=Organization.objects.create(
                name=f"O {status}", type=Organization.Type.LEARNING_CENTER
            ), status=status).is_usable())
            