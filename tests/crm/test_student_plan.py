"""4-bosqich: o'quvchi limiti va obuna muddati (tugagan, imtiyozli, to'xtatilgan, cheksiz tarif)."""

from datetime import timedelta

from django.utils import timezone

from apps.billing.models import Plan, Subscription

from .test_people import CrmBase

S = Subscription.Status


class StudentPlanTests(CrmBase):
    def sub(self):
        return Subscription.objects.filter(organization=self.org)

    def post_student(self, name="Yangi"):
        return self.client.post(self.url("student-list"), {"first_name": name})

    def test_expired_trial_blocks_new_students_but_allows_reading(self):
        a = self.student()
        now = timezone.now()
        self.sub().update(trial_started_at=now - timedelta(days=10), trial_ends_at=now - timedelta(days=1))
        r = self.post_student()
        self.assertEqual(r.status_code, 403)
        self.assertEqual(self.error_code(r), "subscription_inactive")
        self.assertEqual(self.client.get(self.url("student-list")).status_code, 200)
        r = self.client.patch(self.url("student-detail", a["id"]), {"note": "x"})
        self.assertEqual(r.status_code, 403)

    def test_suspended_subscription_blocks_writes(self):
        self.sub().update(suspended_at=timezone.now())
        r = self.post_student()
        self.assertEqual(r.status_code, 403)
        self.assertEqual(self.error_code(r), "subscription_inactive")

    def paid_row(self, period_end):
        now = timezone.now()
        self.sub().update(
            trial_started_at=None, trial_ends_at=None, status=S.ACTIVE,
            billing_interval=Subscription.Interval.MONTHLY, price=1000, currency="UZS",
            activated_at=now - timedelta(days=40),
            current_period_start=period_end - timedelta(days=30), current_period_end=period_end,
        )

    def test_grace_period_allows_writes_then_expires(self):
        self.paid_row(timezone.now() - timedelta(days=1))  # imtiyozli muddat ichida
        self.assertEqual(self.post_student().status_code, 201)
        self.paid_row(timezone.now() - timedelta(days=10))  # imtiyozli muddat ham tugagan
        r = self.post_student("B")
        self.assertEqual(r.status_code, 403)
        self.assertEqual(self.error_code(r), "subscription_inactive")

    def test_cancelled_paid_subscription_works_until_period_end_only(self):
        self.paid_row(timezone.now() + timedelta(days=5))
        self.sub().update(cancelled_at=timezone.now())
        self.assertEqual(self.post_student().status_code, 201)
        self.paid_row(timezone.now() - timedelta(minutes=1))
        self.sub().update(cancelled_at=timezone.now() - timedelta(days=2))
        self.assertEqual(self.post_student("B").status_code, 403)  # bekor qilinganda imtiyozli muddat yo'q

    def test_unlimited_plan_has_no_student_cap(self):
        self.set_limit(None)
        for i in range(5):
            self.assertEqual(self.post_student(f"S{i}").status_code, 201)

    def test_lowered_limit_keeps_existing_students_but_blocks_new(self):
        for i in range(3):
            self.student(first_name=f"S{i}")
        self.set_limit(2)  # tarif pasaytirildi: mavjudlari o'chmaydi
        self.assertEqual(self.client.get(self.url("student-list")).json()["count"], 3)
        r = self.post_student()
        self.assertEqual(r.status_code, 403)
        self.assertEqual(self.error_code(r), "plan_limit_reached")

    def test_paused_students_count_towards_limit(self):
        self.set_limit(1)
        a = self.student()
        self.client.patch(self.url("student-detail", a["id"]), {"status": "paused"})
        self.assertEqual(self.post_student().status_code, 403)

    def test_limit_is_per_organization(self):
        self.set_limit(1)
        self.student()
        other_owner = self.make_user("other")
        other = self.make_org("Boshqa", owner=other_owner)
        self.login(other_owner)
        r = self.client.post(self.url("student-list", org=other), {"first_name": "Z"})
        self.assertEqual(r.status_code, 201, r.content)
