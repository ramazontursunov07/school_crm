from datetime import timedelta
from decimal import Decimal
from unittest import mock

from django.db import IntegrityError
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient

from apps.audit.models import AuditLog
from apps.billing.models import Plan, Subscription
from apps.organizations.models import Organization
from apps.organizations.roles import Role
from tests.organizations.helpers import TenantTestCase

Status = Subscription.Status


class CheckoutTestCase(TenantTestCase):
    with_subscription = False  # obuna testning o'zida yaratiladi

    def setUp(self):
        self.owner = self.make_user("egasi")
        self.org = self.make_org("Markaz", owner=self.owner)
        self.plan = Plan.objects.create(
            code="standard",
            name="Standart",
            price_monthly=Decimal("249000"),
            price_yearly=Decimal("2490000"),
        )
        self.url = reverse("subscription-checkout", args=[self.org.id])
        self.state_url = reverse("subscription-detail", args=[self.org.id])
        self.trial_url = reverse("subscription-trial", args=[self.org.id])

    def checkout(self, plan="standard", interval="monthly", url=None):
        return self.client.post(url or self.url, {"plan": plan, "interval": interval})

    def member(self, username, role):
        user = self.make_user(username)
        self.join(user, self.org, role)
        return user

    def make_active(self, organization=None, **fields):
        now = timezone.now()
        values = dict(
            organization=organization or self.org,
            plan=self.plan,
            status=Status.ACTIVE,
            billing_interval="monthly",
            price=Decimal("249000"),
            currency="UZS",
            activated_at=now,
            current_period_start=now,
            current_period_end=now + timedelta(days=30),
        )
        values.update(fields)
        return Subscription.objects.create(**values)


class CheckoutTests(CheckoutTestCase):
    def test_monthly_checkout_creates_pending_subscription(self):
        self.login(self.owner)

        response = self.checkout()

        self.assertEqual(response.status_code, 201)
        data = response.json()
        self.assertEqual(data["status"], "pending")
        self.assertEqual(data["billing_interval"], "monthly")
        self.assertEqual(data["price"], "249000.00")
        self.assertEqual(data["currency"], "UZS")
        self.assertIsNone(data["current_period_end"])
        self.assertEqual(data["days_left"], 0)
        sub = Subscription.objects.get()
        self.assertEqual((sub.organization, sub.plan, sub.status), (self.org, self.plan, Status.PENDING))

    def test_yearly_checkout_uses_yearly_price(self):
        self.login(self.owner)

        data = self.checkout(interval="yearly").json()

        self.assertEqual(data["billing_interval"], "yearly")
        self.assertEqual(data["price"], "2490000.00")

    def test_checkout_is_audited_in_the_organization_history(self):
        self.login(self.owner)
        self.checkout()

        entry = AuditLog.objects.get(action="billing.checkout_created")
        self.assertEqual(entry.organization, self.org)
        self.assertEqual(entry.actor, self.owner)
        self.assertEqual(entry.metadata["interval"], "monthly")
        self.assertEqual(entry.metadata["price"], "249000.00")

    def test_checkout_never_activates_a_paid_plan(self):
        self.login(self.owner)
        self.checkout()

        sub = Subscription.objects.get()
        self.assertEqual(sub.status, Status.PENDING)
        self.assertIsNone(sub.current_period_start)
        self.assertFalse(AuditLog.objects.filter(action="billing.subscription_activated").exists())

    def test_client_cannot_set_price_status_or_period(self):
        self.login(self.owner)

        response = self.client.post(
            self.url,
            {
                "plan": "standard",
                "interval": "monthly",
                "price": "1",
                "status": "active",
                "current_period_end": "2099-01-01T00:00:00Z",
            },
        )

        self.assertEqual(response.status_code, 201)
        sub = Subscription.objects.get()
        self.assertEqual(sub.price, Decimal("249000"))
        self.assertEqual(sub.status, Status.PENDING)
        self.assertIsNone(sub.current_period_end)

    def test_choosing_again_replaces_the_pending_checkout(self):
        Plan.objects.create(code="pro", name="Pro", price_monthly=Decimal("499000"))
        self.login(self.owner)
        first = self.checkout().json()

        second = self.checkout(plan="pro")

        self.assertEqual(second.status_code, 200)
        self.assertEqual(second.json()["id"], first["id"])
        self.assertEqual(Subscription.objects.count(), 1)
        sub = Subscription.objects.get()
        self.assertEqual(sub.plan.code, "pro")
        self.assertEqual(sub.price, Decimal("499000"))
        self.assertTrue(AuditLog.objects.filter(action="billing.checkout_updated").exists())

    def test_later_price_change_does_not_touch_the_agreed_price(self):
        self.login(self.owner)
        self.checkout()
        Plan.objects.filter(pk=self.plan.pk).update(price_monthly=Decimal("999000"))

        state = self.client.get(self.state_url).json()

        self.assertEqual(state["pending_checkout"]["price"], "249000.00")
        self.assertEqual(state["pending_checkout"]["plan"]["price_monthly"], "999000.00")

    def test_unavailable_interval_is_rejected(self):
        Plan.objects.create(code="monthly-only", name="M", price_monthly=Decimal("1"))
        Plan.objects.create(
            code="yearly-only", name="Y", price_monthly=None, price_yearly=Decimal("10")
        )
        self.login(self.owner)

        for plan, interval in (("monthly-only", "yearly"), ("yearly-only", "monthly")):
            response = self.checkout(plan, interval)
            self.assertEqual(response.status_code, 400, (plan, interval))
            self.assertIn("interval", response.json()["error"]["details"])
        self.assertFalse(Subscription.objects.exists())

    def test_bad_input_is_rejected(self):
        Plan.objects.create(code="old", name="Old", price_monthly=Decimal("1"), is_active=False)
        Plan.objects.create(code="deal", name="Deal", price_monthly=Decimal("1"), is_public=False)
        Plan.objects.create(
            code="school", name="School", price_monthly=Decimal("1"),
            audience=Plan.Audience.PRIVATE_SCHOOL,
        )
        self.login(self.owner)

        for plan in ("yoq", "old", "deal", "school"):
            response = self.checkout(plan)
            self.assertEqual(response.status_code, 400, plan)
            self.assertIn("plan", response.json()["error"]["details"], plan)
        for payload in ({}, {"plan": "standard"}, {"interval": "monthly"},
                        {"plan": "standard", "interval": "weekly"}):
            self.assertEqual(self.client.post(self.url, payload).status_code, 400, payload)
        self.assertFalse(Subscription.objects.exists())

    def test_zero_price_plan_is_activated_immediately(self):
        Plan.objects.create(code="free", name="Free", price_monthly=Decimal("0"))
        self.login(self.owner)

        response = self.checkout("free")

        self.assertEqual(response.status_code, 201)
        data = response.json()
        self.assertEqual(data["status"], "active")
        self.assertEqual(data["price"], "0.00")
        self.assertIsNotNone(data["current_period_end"])
        entry = AuditLog.objects.get(action="billing.subscription_activated")
        self.assertEqual(entry.actor, self.owner)

    def test_database_conflict_is_reported_as_conflict(self):
        self.login(self.owner)

        with mock.patch.object(Subscription, "save", side_effect=IntegrityError):
            response = self.checkout()

        self.assertEqual(response.status_code, 409)
        self.assertEqual(self.error_code(response), "checkout_conflict")
        self.assertFalse(Subscription.objects.exists())


class CheckoutWithOtherStatesTests(CheckoutTestCase):
    def test_active_subscription_blocks_a_new_checkout(self):
        self.make_active()
        self.login(self.owner)

        response = self.checkout()

        self.assertEqual(response.status_code, 409)
        self.assertEqual(self.error_code(response), "subscription_active")
        self.assertEqual(Subscription.objects.count(), 1)

    def test_ended_paid_period_allows_a_new_checkout(self):
        now = timezone.now()
        self.make_active(
            current_period_start=now - timedelta(days=35),
            current_period_end=now - timedelta(days=4),
        )
        self.login(self.owner)

        self.assertEqual(self.checkout().status_code, 201)

    def test_running_trial_does_not_block_checkout_and_keeps_running(self):
        self.login(self.owner)
        self.assertEqual(
            self.client.post(self.trial_url, {"plan": "standard"}).status_code, 201
        )

        self.assertEqual(self.checkout().status_code, 201)

        state = self.client.get(self.state_url).json()
        self.assertEqual(state["subscription"]["status"], "trialing")
        self.assertEqual(state["pending_checkout"]["status"], "pending")

    def test_pending_checkout_does_not_use_up_the_trial(self):
        self.login(self.owner)
        self.checkout()

        state = self.client.get(self.state_url).json()
        self.assertTrue(state["trial_available"])
        self.assertIsNone(state["subscription"])
        self.assertEqual(
            self.client.post(self.trial_url, {"plan": "standard"}).status_code, 201
        )

    def test_trial_is_closed_to_organizations_that_already_pay(self):
        self.make_active()
        self.login(self.owner)

        response = self.client.post(self.trial_url, {"plan": "standard"})

        self.assertEqual(response.status_code, 409)
        self.assertEqual(self.error_code(response), "subscription_active")
        self.assertFalse(self.client.get(self.state_url).json()["trial_available"])

    def test_trial_is_closed_to_organizations_whose_paid_period_ended(self):
        now = timezone.now()
        self.make_active(
            current_period_start=now - timedelta(days=35),
            current_period_end=now - timedelta(days=4),
        )
        self.login(self.owner)

        response = self.client.post(self.trial_url, {"plan": "standard"})

        self.assertEqual(response.status_code, 409)
        self.assertEqual(self.error_code(response), "trial_not_available")

    def test_state_shows_active_subscription_over_history(self):
        now = timezone.now()
        Subscription.objects.create(
            organization=self.org, plan=self.plan, status=Status.CONVERTED,
            trial_started_at=now - timedelta(days=20), trial_ends_at=now - timedelta(days=6),
        )
        self.make_active()
        self.login(self.owner)

        data = self.client.get(self.state_url).json()["subscription"]

        self.assertEqual(data["status"], "active")
        self.assertFalse(data["is_trial"])
        self.assertEqual(data["billing_interval"], "monthly")
        self.assertEqual(data["days_left"], 30)
        self.assertEqual(data["ends_at"], data["current_period_end"])

    def test_trial_row_has_no_interval_or_price(self):
        self.login(self.owner)
        data = self.client.post(self.trial_url, {"plan": "standard"}).json()

        self.assertIsNone(data["billing_interval"])
        self.assertIsNone(data["price"])
        self.assertIsNone(data["currency"])
        self.assertEqual(data["ends_at"], data["trial_ends_at"])


class CheckoutAccessTests(CheckoutTestCase):
    def test_only_owner_can_choose_a_plan(self):
        for role in (Role.DIRECTOR, Role.ADMIN, Role.ACCOUNTANT, Role.TEACHER):
            self.login(self.member(f"u-{role}", role))
            self.assertEqual(self.checkout().status_code, 403, role)
        self.assertFalse(Subscription.objects.exists())

    def test_non_member_and_anonymous_are_rejected(self):
        self.login(self.make_user("begona"))
        self.assertEqual(self.checkout().status_code, 404)

        self.assertEqual(APIClient().post(self.url, {"plan": "standard", "interval": "monthly"}).status_code, 403)
        self.assertFalse(Subscription.objects.exists())

    def test_inactive_organization_cannot_checkout(self):
        Organization.objects.filter(pk=self.org.pk).update(is_active=False)
        self.login(self.owner)

        self.assertEqual(self.checkout().status_code, 403)

    def test_pending_checkout_visible_only_to_billing_viewers(self):
        self.login(self.owner)
        self.checkout()

        self.login(self.member("hisobchi", Role.ACCOUNTANT))
        self.assertEqual(self.client.get(self.state_url).json()["pending_checkout"]["status"], "pending")
        self.login(self.member("oqituvchi", Role.TEACHER))
        self.assertEqual(self.client.get(self.state_url).status_code, 403)

    def test_organizations_are_isolated(self):
        other_owner = self.make_user("boshqa")
        other_org = self.make_org("Boshqa markaz", owner=other_owner)
        self.login(self.owner)
        self.checkout()

        self.login(other_owner)
        state = self.client.get(reverse("subscription-detail", args=[other_org.id])).json()
        self.assertIsNone(state["pending_checkout"])
        self.assertEqual(self.client.get(self.state_url).status_code, 404)
        self.assertEqual(Subscription.objects.filter(organization=other_org).count(), 0)
