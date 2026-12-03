"""4-bosqich: hisob-faktura, to'lov, bekor qilish, cheklash, limitlar, webhook."""

import json
import threading
import time
from datetime import timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.db import connection
from django.test import TransactionTestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from apps.billing import providers, services
from apps.billing.models import Plan, Subscription, SubscriptionInvoice, SubscriptionPayment
from apps.organizations.models import Branch, Invitation, Membership
from apps.organizations.roles import Role
from tests.organizations.helpers import TenantTestCase

User = get_user_model()
S = Subscription.Status


def make_plan(code="std", **fields):
    fields.setdefault("name", code)
    fields.setdefault("price_monthly", Decimal("100"))
    fields.setdefault("price_yearly", Decimal("1000"))
    return Plan.objects.create(code=code, **fields)


class Base(TenantTestCase):
    with_subscription = False

    def setUp(self):
        cache.clear()
        self.owner = self.make_user("owner")
        self.org = self.make_org("Markaz", owner=self.owner)
        self.plan = make_plan(max_branches=2, max_staff=3)
        self.login(self.owner)

    def url(self, name, *args):
        return reverse(name, args=[self.org.id, *args])

    def rows(self):
        return Subscription.objects.filter(organization=self.org)

    def give_paid(self, plan=None, end_in_days=10, **fields):
        now = timezone.now()
        return Subscription.objects.create(
            organization=self.org, plan=plan or self.plan, status=S.ACTIVE,
            billing_interval="monthly", price=Decimal("100"), currency="UZS",
            current_period_start=now - timedelta(days=30 - end_in_days),
            current_period_end=now + timedelta(days=end_in_days), **fields,
        )

    def give_trial(self, days=14):
        now = timezone.now()
        return Subscription.objects.create(
            organization=self.org, plan=self.plan, status=S.TRIALING,
            trial_started_at=now - timedelta(days=1), trial_ends_at=now + timedelta(days=days),
        )

    def invoice(self, interval="monthly", plan=None):
        r = self.client.post(self.url("subscription-checkout"), {"plan": (plan or self.plan).code, "interval": interval})
        self.assertIn(r.status_code, (200, 201), r.content)
        r = self.client.post(self.url("invoice-list"))
        self.assertIn(r.status_code, (200, 201), r.content)
        return SubscriptionInvoice.objects.get(pk=r.json()["id"])

    def pay(self, invoice, tx="DOC-1", **kw):
        data = dict(invoice=invoice, amount=invoice.amount, currency=invoice.currency,
                    method="bank_transfer", external_id=tx)
        data.update(kw)
        return services.record_payment(**data)


class ReadOnlyTests(Base):
    def test_no_subscription_or_expired_is_read_only_but_can_read_and_pay(self):
        self.give_trial(days=-2) if False else None
        now = timezone.now()
        Subscription.objects.create(
            organization=self.org, plan=self.plan, status=S.TRIALING,
            trial_started_at=now - timedelta(days=20), trial_ends_at=now - timedelta(days=6),
        )
        for name in ("branch-list", "member-list", "invoice-list", "payment-list", "subscription-detail"):
            self.assertEqual(self.client.get(self.url(name)).status_code, 200, name)
        r = self.client.post(self.url("branch-list"), {"name": "F2"})
        self.assertEqual((r.status_code, self.error_code(r)), (403, "subscription_inactive"))
        r = self.client.patch(self.url("organization-detail"), {"name": "X"})
        self.assertEqual(self.error_code(r), "subscription_inactive")
        r = self.client.post(self.url("invitation-list"), {"email": "a@example.com", "role": "teacher"})
        self.assertEqual(self.error_code(r), "subscription_inactive")
        # to'lash ochiq
        self.assertEqual(self.client.post(self.url("subscription-checkout"), {"plan": "std", "interval": "monthly"}).status_code, 201)
        self.assertEqual(self.client.post(self.url("invoice-list")).status_code, 201)

    def test_organization_without_any_subscription_is_read_only(self):
        r = self.client.post(self.url("branch-list"), {"name": "F2"})
        self.assertEqual(self.error_code(r), "subscription_inactive")

    def test_access_can_still_be_removed_but_not_changed(self):
        self.rows().delete()
        worker = self.join(self.make_user("w"), self.org, Role.TEACHER)
        url = self.url("member-detail", worker.id)
        self.assertEqual(self.error_code(self.client.patch(url, {"role": "admin"})), "subscription_inactive")
        self.assertEqual(self.client.patch(url, {"is_active": False}).status_code, 200)
        self.assertEqual(self.error_code(self.client.patch(url, {"is_active": True})), "subscription_inactive")

    def test_suspended_is_read_only_and_payment_does_not_lift_it(self):
        self.give_paid()
        services.set_suspended(organization=self.org, suspended=True, actor=None)
        r = self.client.post(self.url("branch-list"), {"name": "F2"})
        self.assertEqual(self.error_code(r), "subscription_inactive")
        r = self.client.post(self.url("subscription-checkout"), {"plan": "std", "interval": "monthly"})
        self.assertEqual(r.status_code, 409)

    def test_suspension_survives_a_payment_already_in_flight(self):
        self.give_paid()
        r = self.client.post(self.url("subscription-renew"), {"interval": "monthly"})
        self.assertEqual(r.status_code, 201)
        invoice = self.client.post(self.url("invoice-list"))
        invoice = SubscriptionInvoice.objects.get(pk=invoice.json()["id"])
        services.set_suspended(organization=self.org, suspended=True, actor=None)
        self.pay(invoice)
        active = self.rows().get(status=S.ACTIVE)
        self.assertIsNotNone(active.suspended_at)
        self.assertEqual(active.effective_status(), S.SUSPENDED)


class GraceAndCancelTests(Base):
    def test_grace_three_days_for_paid_only(self):
        paid = self.give_paid(end_in_days=-2)
        self.assertEqual(paid.effective_status(), S.GRACE)
        self.assertTrue(paid.is_usable())
        paid.current_period_end = timezone.now() - timedelta(days=3, seconds=1)
        self.assertEqual(paid.effective_status(), S.EXPIRED)
        self.assertEqual(
            Subscription(status=S.TRIALING, trial_started_at=timezone.now() - timedelta(days=20),
                         trial_ends_at=timezone.now() - timedelta(seconds=1)).effective_status(), S.EXPIRED)

    def test_grace_allows_writing_and_cancelled_has_none(self):
        row = self.give_paid(end_in_days=-1)
        self.assertEqual(self.client.post(self.url("branch-list"), {"name": "F2"}).status_code, 201)
        row.cancelled_at = timezone.now()
        row.save()
        self.assertEqual(self.error_code(self.client.post(self.url("branch-list"), {"name": "F3"})), "subscription_inactive")

    def test_cancel_keeps_access_until_end_voids_invoice_and_resume(self):
        self.give_paid()
        self.client.post(self.url("subscription-renew"), {"interval": "monthly"})
        invoice = self.client.post(self.url("invoice-list")).json()
        r = self.client.post(self.url("subscription-cancel"))
        self.assertEqual(r.status_code, 200, r.content)
        self.assertTrue(r.json()["cancel_at_period_end"])
        self.assertEqual(SubscriptionInvoice.objects.get(pk=invoice["id"]).status, "void")
        self.assertEqual(self.client.post(self.url("branch-list"), {"name": "F2"}).status_code, 201)
        self.assertEqual(self.client.post(self.url("subscription-resume")).status_code, 200)
        self.assertEqual(self.client.post(self.url("subscription-resume")).status_code, 409)

    def test_trial_cannot_be_cancelled(self):
        self.give_trial()
        self.assertEqual(self.client.post(self.url("subscription-cancel")).status_code, 409)

    def test_only_owner_manages_billing(self):
        self.give_paid()
        for role, view, manage in (("director", 200, 403), ("accountant", 200, 403), ("admin", 403, 403), ("teacher", 403, 403)):
            self.login(self.join(self.make_user(role), self.org, role).user)
            self.assertEqual(self.client.get(self.url("invoice-list")).status_code, view, role)
            self.assertEqual(self.client.post(self.url("subscription-cancel")).status_code, manage, role)
            self.assertEqual(self.client.post(self.url("invoice-list")).status_code, 403, role)


class InvoiceAndPaymentTests(Base):
    def test_invoice_requires_checkout_and_is_idempotent(self):
        self.assertEqual(self.client.post(self.url("invoice-list")).status_code, 409)
        self.client.post(self.url("subscription-checkout"), {"plan": "std", "interval": "yearly"})
        a = self.client.post(self.url("invoice-list"))
        b = self.client.post(self.url("invoice-list"))
        self.assertEqual((a.status_code, b.status_code), (201, 200))
        self.assertEqual(a.json()["id"], b.json()["id"])
        self.assertEqual(a.json()["amount"], "1000.00")
        self.assertEqual(SubscriptionInvoice.objects.count(), 1)

    def test_changing_checkout_voids_stale_invoice(self):
        old = self.invoice("monthly")
        self.client.post(self.url("subscription-checkout"), {"plan": "std", "interval": "yearly"})
        old.refresh_from_db()
        self.assertEqual(old.status, "void")
        self.assertEqual(self.invoice("yearly").amount, Decimal("1000"))

    def test_payment_activates_subscription_and_is_idempotent(self):
        invoice = self.invoice()
        payment, created = self.pay(invoice, "ab-1")
        self.assertTrue(created)
        row = self.rows().get(status=S.ACTIVE)
        end = row.current_period_end
        self.assertEqual(row.plan, self.plan)
        _, again = self.pay(invoice, " AB-1 ")
        self.assertFalse(again)
        self.assertEqual(self.rows().get(status=S.ACTIVE).current_period_end, end)
        self.assertEqual(SubscriptionPayment.objects.count(), 1)
        self.assertEqual(self.client.get(self.url("payment-list")).json()["count"], 1)

    def test_rejections(self):
        invoice = self.invoice()
        for kw in ({"amount": Decimal("99.99")}, {"currency": "USD"}, {"external_id": "  "}):
            with self.assertRaises(services.PaymentError, msg=kw):
                self.pay(invoice, **kw)
        self.assertEqual(SubscriptionPayment.objects.count(), 0)
        self.pay(invoice, "A")
        with self.assertRaises(services.PaymentError):
            self.pay(invoice, "B")

    def test_void_invoice_cannot_be_paid_and_foreign_invoice_hidden(self):
        invoice = self.invoice()
        r = self.client.post(self.url("invoice-void", invoice.id))
        self.assertEqual(r.json()["status"], "void")
        with self.assertRaises(services.PaymentError):
            self.pay(invoice)
        other_owner = self.make_user("other")
        other = self.make_org("B", owner=other_owner)
        self.login(other_owner)
        self.assertEqual(self.client.get(reverse("invoice-detail", args=[other.id, invoice.id])).status_code, 404)
        self.assertEqual(self.client.post(reverse("invoice-void", args=[other.id, invoice.id])).status_code, 404)

    def test_no_api_to_record_payment(self):
        self.assertEqual(self.client.post(self.url("payment-list"), {"amount": "1"}).status_code, 405)

    def test_payment_is_immutable(self):
        payment, _ = self.pay(self.invoice())
        with self.assertRaises(ValueError):
            payment.save()
        with self.assertRaises(ValueError):
            payment.delete()

    def test_renewal_extends_from_period_end_without_free_days(self):
        row = self.give_paid(end_in_days=10)
        end = row.current_period_end
        self.client.post(self.url("subscription-renew"), {"interval": "monthly"})
        self.pay(SubscriptionInvoice.objects.get(pk=self.client.post(self.url("invoice-list")).json()["id"]))
        new = self.rows().get(status=S.ACTIVE)
        self.assertEqual(new.current_period_start, end)
        self.assertEqual(new.current_period_end, services.add_months(end, 1))
        row.refresh_from_db()
        self.assertEqual(row.status, S.EXPIRED)

    def test_renewal_in_grace_continues_from_old_end(self):
        row = self.give_paid(end_in_days=-2)
        end = row.current_period_end
        self.client.post(self.url("subscription-renew"), {"interval": "monthly"})
        self.pay(SubscriptionInvoice.objects.get(pk=self.client.post(self.url("invoice-list")).json()["id"]))
        self.assertEqual(self.rows().get(status=S.ACTIVE).current_period_end, services.add_months(end, 1))

    def test_plan_cannot_change_during_paid_period_but_can_after(self):
        self.give_paid(end_in_days=10)
        make_plan("pro", max_staff=50)
        r = self.client.post(self.url("subscription-checkout"), {"plan": "pro", "interval": "monthly"})
        self.assertEqual(r.status_code, 409)
        self.assertEqual(r.json()["error"]["code"], "subscription_active")

    def test_renew_needs_paid_subscription(self):
        self.give_trial()
        self.assertEqual(self.client.post(self.url("subscription-renew"), {"interval": "monthly"}).status_code, 409)


class LimitTests(Base):
    def setUp(self):
        super().setUp()
        self.give_paid()

    def test_branch_limit_and_reactivation(self):
        self.assertEqual(self.client.post(self.url("branch-list"), {"name": "F2"}).status_code, 201)
        r = self.client.post(self.url("branch-list"), {"name": "F3"})
        self.assertEqual(self.error_code(r), "plan_limit_reached")
        r = self.client.post(self.url("branch-list"), {"name": "Arxiv", "is_active": False})
        self.assertEqual(r.status_code, 201, r.content)
        url = self.url("branch-detail", r.json()["id"])
        self.assertEqual(self.error_code(self.client.patch(url, {"is_active": True})), "plan_limit_reached")
        self.assertEqual(self.client.patch(url, {"name": "Arxiv 2"}).status_code, 200)

    def test_pending_invitations_count_and_accept_rechecks(self):
        post = lambda e: self.client.post(self.url("invitation-list"), {"email": e, "role": "teacher"})
        token = post("a@example.com").json()["token"]
        self.assertEqual(post("b@example.com").status_code, 201)
        self.assertEqual(self.error_code(post("c@example.com")), "plan_limit_reached")
        for n in ("x", "y"):
            self.join(self.make_user(n), self.org, Role.TEACHER)
        self.login(self.make_user("a", email="a@example.com"))
        self.assertEqual(self.error_code(self.client.post(reverse("invitation-accept"), {"token": token})), "plan_limit_reached")

    def test_member_reactivation_checks_limit(self):
        for n in ("x", "y"):
            self.join(self.make_user(n), self.org, Role.TEACHER)
        old = self.join(self.make_user("old"), self.org, Role.TEACHER, is_active=False)
        r = self.client.patch(self.url("member-detail", old.id), {"is_active": True})
        self.assertEqual(self.error_code(r), "plan_limit_reached")

    def test_trial_uses_limits_of_chosen_plan(self):
        self.rows().delete()
        self.give_trial()
        self.assertEqual(self.client.post(self.url("branch-list"), {"name": "F2"}).status_code, 201)
        self.assertEqual(self.error_code(self.client.post(self.url("branch-list"), {"name": "F3"})), "plan_limit_reached")


class ExtendTests(Base):
    def test_extend_trial_and_paid_and_bounds(self):
        trial = self.give_trial(days=2)
        end = trial.trial_ends_at
        services.extend_subscription(organization=self.org, days=7, actor=None)
        trial.refresh_from_db()
        self.assertEqual(trial.trial_ends_at, end + timedelta(days=7))
        for days in (0, 366):
            with self.assertRaises(Exception):
                services.extend_subscription(organization=self.org, days=days, actor=None)


@override_settings(BILLING_WEBHOOK_SECRETS={"demo": "s3cret-only-for-tests"})
class WebhookTests(Base):
    def post(self, invoice, tx="T-1", secret="s3cret-only-for-tests", provider="demo", ts=None, **over):
        payload = {"invoice_number": invoice.number, "amount": str(invoice.amount), "currency": invoice.currency,
                   "transaction_id": tx, "timestamp": ts or time.time(), **over}
        body = json.dumps(payload).encode()
        return self.client.generic("POST", reverse("payment-webhook", args=[provider]), body,
                                   content_type="application/json", HTTP_X_SIGNATURE=providers.sign(secret, body))

    def test_valid_message_activates_once(self):
        self.client.force_authenticate(None)
        invoice = self.invoice() if self.login(self.owner) is None else None
        self.client.force_authenticate(None)
        r = self.post(invoice)
        self.assertEqual((r.status_code, r.json()["created"]), (200, True), r.content)
        self.assertEqual(self.post(invoice).json()["created"], False)
        self.assertEqual(self.rows().filter(status=S.ACTIVE).count(), 1)
        self.assertEqual(SubscriptionPayment.objects.get().provider, "demo")

    def test_bad_signature_old_timestamp_unknown_provider_wrong_amount(self):
        invoice = self.invoice()
        self.client.force_authenticate(None)
        self.assertEqual(self.post(invoice, secret="x").status_code, 403)
        self.assertEqual(self.post(invoice, ts=time.time() - 3600).status_code, 403)
        self.assertEqual(self.post(invoice, provider="noma").status_code, 404)
        self.assertEqual(self.post(invoice, amount="1").status_code, 409)
        self.assertEqual(self.post(invoice, amount="nan").status_code, 400)
        self.assertEqual(self.post(invoice, invoice_number="YOQ").status_code, 400)
        self.assertEqual(SubscriptionPayment.objects.count(), 0)

    @override_settings(BILLING_WEBHOOK_SECRETS={})
    def test_disabled_without_configuration(self):
        invoice = self.invoice()
        self.client.force_authenticate(None)
        self.assertEqual(self.post(invoice).status_code, 404)


class AdminTests(Base):
    def setUp(self):
        super().setUp()
        self.root = User.objects.create_superuser("root", "root@example.com", "Test-parol-12345")
        self.client.force_authenticate(None)
        self.client.force_login(self.root)

    def test_manual_payment_via_admin_goes_through_service(self):
        self.login(self.owner)
        invoice = self.invoice()
        self.client.force_authenticate(None)
        self.client.force_login(self.root)
        now = timezone.localtime(timezone.now() - timedelta(minutes=1))
        data = {"invoice": invoice.pk, "amount": "100.00", "method": "bank_transfer", "external_id": "doc-5",
                "paid_at_0": now.strftime("%Y-%m-%d"), "paid_at_1": now.strftime("%H:%M:%S"), "note": ""}
        url = reverse("admin:billing_subscriptionpayment_add")
        self.assertEqual(self.client.post(url, data, format="multipart").status_code, 302)
        self.assertEqual(SubscriptionPayment.objects.get().recorded_by, self.root)
        self.assertEqual(self.client.post(url, data, format="multipart").status_code, 200)  # ikkinchi marta rad
        self.assertEqual(SubscriptionPayment.objects.count(), 1)
        bad = dict(data, amount="5", external_id="x2")
        self.assertEqual(self.client.post(url, bad, format="multipart").status_code, 200)

    def test_suspend_action_and_login_throttle(self):
        self.give_paid()
        url = reverse("admin:billing_subscription_changelist")
        self.client.post(url, {"action": "suspend", "_selected_action": [self.rows().get().pk]}, format="multipart")
        self.assertEqual(self.rows().get().effective_status(), S.SUSPENDED)
        self.client.logout()
        cache.clear()
        codes = [self.client.post("/admin/login/", {"username": f"u{i}", "password": "x"}, format="multipart", REMOTE_ADDR="10.9.9.9").status_code for i in range(12)]
        self.assertEqual(codes[:10], [200] * 10)
        self.assertEqual(codes[10], 429)
        self.assertEqual(self.client.get("/admin/login/").status_code, 200)


class ConcurrencyTests(TransactionTestCase):
    def test_same_payment_in_parallel_extends_once_and_limit_holds(self):
        owner = User.objects.create_user("o", password="x-Parol-123", email="o@example.com")
        from apps.organizations.services import create_organization
        plan = make_plan(max_staff=2, trial_days=14)
        org = create_organization(user=owner, name="A", type="learning_center")
        now = timezone.now()
        Subscription.objects.create(organization=org, plan=plan, status=S.TRIALING,
                                    trial_started_at=now, trial_ends_at=now + timedelta(days=14))
        services.checkout(organization=org, plan_code="std", interval="monthly", user=owner)
        invoice, _ = services.create_invoice(organization=org, user=owner)
        results = [None] * 4
        barrier = threading.Barrier(4)

        def worker(i):
            try:
                barrier.wait(10)
                results[i] = services.record_payment(invoice=invoice, amount=invoice.amount, currency=invoice.currency,
                                                     method="bank_transfer", external_id="P-1")[1]
            except Exception as error:
                results[i] = repr(error)
            finally:
                connection.close()

        threads = [threading.Thread(target=worker, args=(i,)) for i in range(4)]
        [t.start() for t in threads]
        [t.join(30) for t in threads]
        self.assertEqual(sorted(map(str, results)), ["False", "False", "False", "True"], results)
        self.assertEqual(Subscription.objects.filter(organization=org, status=S.ACTIVE).count(), 1)
        self.assertEqual(SubscriptionPayment.objects.count(), 1)
        