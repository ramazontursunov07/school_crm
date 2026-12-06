import json
import threading
import time
from datetime import timedelta
from decimal import Decimal

from django.db import connection
from django.test import TransactionTestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient

from apps.billing.models import SubscriptionInvoice
from apps.billing.providers import sign
from apps.marketplace import promotions
from apps.marketplace.models import (
    AdPlacement,
    Listing,
    Promotion,
    PromotionInvoice,
    PromotionPayment,
    PromotionStatus,
)
from apps.organizations.models import Organization
from apps.organizations.roles import Role
from tests.organizations.helpers import TenantTestCase


class PromoBase(TenantTestCase):
    def setUp(self):
        from django.core.cache import cache

        cache.clear()
        self.owner = self.make_user("owner")
        self.org = self.make_org("Nur Markaz", owner=self.owner)
        self.placement = AdPlacement.objects.create(
            code="home-top", name="Bosh sahifa", max_slots=2, price_per_day=Decimal("10000"), max_days=30
        )
        self.listing = self.make_listing(self.org, "Ingliz tili")
        self.anon = APIClient()

    def make_listing(self, org, title, status="published"):
        return Listing.objects.create(
            organization=org, kind="center", title=title, description="x",
            region="tashkent_city", phone="+998900000000", status=status,
        )

    def create(self, listing=None, days=7, placement="home-top", user=None, org=None):
        self.login(user or self.owner)
        org = org or self.org
        return self.client.post(
            reverse("promotion-list", args=[org.pk]),
            {"listing": (listing or self.listing).pk, "placement": placement, "days": days},
        )

    def pay(self, promotion, ext="BANK-1", **extra):
        invoice = promotion.invoice
        kwargs = dict(invoice=invoice, amount=invoice.amount, currency=invoice.currency,
                      method="bank_transfer", external_id=ext)
        kwargs.update(extra)
        return promotions.record_payment(**kwargs)

    def make_paid(self, listing, ext, org=None):
        r = self.create(listing=listing, org=org, user=self.owner if org is None else None)
        promotion = Promotion.objects.get(pk=r.json()["id"])
        self.pay(promotion, ext)
        promotion.refresh_from_db()
        return promotion


class CreateTests(PromoBase):
    def test_create_makes_pending_with_invoice(self):
        r = self.create(days=7)
        self.assertEqual(r.status_code, 201, r.content)
        d = r.json()
        self.assertEqual(d["status"], "pending")
        self.assertEqual(Decimal(d["invoice"]["amount"]), Decimal("70000.00"))
        self.assertTrue(d["invoice"]["number"].startswith("ADS-"))
        self.assertIsNone(d["ends_at"])

    def test_validation(self):
        self.assertEqual(self.create(days=31).status_code, 400)
        self.assertEqual(self.create(days=0).status_code, 400)
        self.assertEqual(self.create(placement="yoq").status_code, 404)
        draft = self.make_listing(self.org, "Qoralama", status="draft")
        self.assertEqual(self.create(listing=draft).status_code, 400)
        other_org = self.make_org("Boshqa", owner=self.make_user("o2"))
        foreign = self.make_listing(other_org, "Begona")
        self.assertEqual(self.create(listing=foreign).status_code, 400)
        self.placement.is_active = False
        self.placement.save()
        self.assertEqual(self.create().status_code, 404)

    def test_duplicate_blocked(self):
        self.assertEqual(self.create().status_code, 201)
        r = self.create()
        self.assertEqual(r.status_code, 409)
        self.assertEqual(self.error_code(r), "promotion_exists")

    def test_roles(self):
        admin = self.make_user("adm")
        self.join(admin, self.org, Role.ADMIN)
        acc = self.make_user("acc")
        self.join(acc, self.org, Role.ACCOUNTANT)
        teacher = self.make_user("teacher")
        self.join(teacher, self.org, Role.TEACHER)
        director = self.make_user("dir")
        self.join(director, self.org, Role.DIRECTOR)
        self.assertEqual(self.create(user=admin).status_code, 403)
        self.assertEqual(self.create(user=teacher).status_code, 403)
        url = reverse("promotion-list", args=[self.org.pk])
        for u, code in ((admin, 200), (acc, 200), (teacher, 403)):
            self.login(u)
            self.assertEqual(self.client.get(url).status_code, code, u)
        self.assertEqual(self.create(user=director).status_code, 201)

    def test_isolation(self):
        r = self.create()
        other_owner = self.make_user("o2")
        other = self.make_org("Boshqa", owner=other_owner)
        self.login(other_owner)
        self.assertEqual(self.client.get(reverse("promotion-list", args=[other.pk])).json()["count"], 0)
        self.assertEqual(
            self.client.get(reverse("promotion-detail", args=[other.pk, r.json()["id"]])).status_code, 404)
        self.assertEqual(
            self.client.post(reverse("promotion-cancel", args=[other.pk, r.json()["id"]])).status_code, 404)
        self.assertEqual(self.client.get(reverse("promotion-list", args=[self.org.pk])).status_code, 404)

    def test_works_without_crm_subscription(self):
        from apps.billing.models import Subscription

        Subscription.objects.filter(organization=self.org).delete()
        self.assertEqual(self.create().status_code, 201)

    def test_slots_limit(self):
        self.assertEqual(self.create().status_code, 201)
        self.assertEqual(self.create(listing=self.make_listing(self.org, "Ikki")).status_code, 201)
        r = self.create(listing=self.make_listing(self.org, "Uch"))
        self.assertEqual(r.status_code, 409)
        self.assertEqual(self.error_code(r), "placement_full")

    def test_cancel_pending_frees_slot_and_voids_invoice(self):
        r = self.create()
        pid = r.json()["id"]
        self.assertEqual(self.client.post(reverse("promotion-cancel", args=[self.org.pk, pid])).json()["status"], "cancelled")
        invoice = PromotionInvoice.objects.get()
        self.assertEqual(invoice.status, "void")
        self.assertEqual(promotions.free_slots(self.placement), 2)
        with self.assertRaises(Exception):
            self.pay(Promotion.objects.get(pk=pid))
        self.assertEqual(self.create().status_code, 201)  # qayta buyurtma mumkin

    def test_stale_reservation_frees_slot(self):
        self.create()
        self.create(listing=self.make_listing(self.org, "Ikki"))
        Promotion.objects.update(reserved_until=timezone.now() - timedelta(minutes=1))
        self.assertEqual(promotions.free_slots(self.placement), 2)
        self.assertEqual(self.create(listing=self.make_listing(self.org, "Uch")).status_code, 201)
        # Eskirgan buyurtma uchun qayta buyurtma: eskisi yopiladi.
        self.assertEqual(self.create().status_code, 201)


class PaymentTests(PromoBase):
    def test_payment_activates_and_listing_is_promoted(self):
        p = self.make_paid(self.listing, "BANK-1")
        self.assertEqual(p.status, PromotionStatus.ACTIVE)
        self.assertEqual(p.ends_at - p.starts_at, timedelta(days=7))
        self.assertEqual(p.invoice.status, "paid")
        d = self.anon.get(reverse("catalog-detail", args=[self.listing.slug])).json()
        self.assertTrue(d["is_promoted"])
        other = self.make_listing(self.org, "Oddiy")
        self.assertFalse(self.anon.get(reverse("catalog-detail", args=[other.slug])).json()["is_promoted"])

    def test_promoted_ordering_and_placement_endpoint(self):
        plain = self.make_listing(self.org, "Oddiy")
        Listing.objects.filter(pk=plain.pk).update(published_at=timezone.now())
        self.make_paid(self.listing, "BANK-1")
        r = self.anon.get(reverse("catalog-list"), {"ordering": "promoted"}).json()
        self.assertEqual(r["results"][0]["slug"], self.listing.slug)
        r = self.anon.get(reverse("placement-listings", args=["home-top"])).json()
        self.assertEqual([x["slug"] for x in r], [self.listing.slug])
        self.assertEqual(self.anon.get(reverse("placement-listings", args=["yoq"])).status_code, 404)

    def test_pending_is_not_promoted(self):
        self.create()
        d = self.anon.get(reverse("catalog-detail", args=[self.listing.slug])).json()
        self.assertFalse(d["is_promoted"])
        self.assertEqual(self.anon.get(reverse("placement-listings", args=["home-top"])).json(), [])

    def test_expiry_is_derived_and_frees_slot(self):
        p = self.make_paid(self.listing, "BANK-1")
        Promotion.objects.filter(pk=p.pk).update(ends_at=timezone.now() - timedelta(seconds=1))
        d = self.anon.get(reverse("catalog-detail", args=[self.listing.slug])).json()
        self.assertFalse(d["is_promoted"])
        self.assertEqual(promotions.free_slots(self.placement), 2)
        self.assertEqual(self.create().status_code, 201)  # qayta reklama mumkin
        p.refresh_from_db()
        self.assertEqual(p.status, "expired")

    def test_unpublished_or_blocked_listing_not_shown(self):
        self.make_paid(self.listing, "BANK-1")
        Listing.objects.filter(pk=self.listing.pk).update(status="blocked")
        self.assertEqual(self.anon.get(reverse("placement-listings", args=["home-top"])).json(), [])

    def test_payment_rules(self):
        r = self.create()
        p = Promotion.objects.get(pk=r.json()["id"])
        inv = p.invoice
        with self.assertRaises(promotions.PromotionPaymentError):
            self.pay(p, "X1", amount=inv.amount - 1)
        with self.assertRaises(promotions.PromotionPaymentError):
            self.pay(p, "X2", currency="USD")
        with self.assertRaises(promotions.PromotionPaymentError):
            self.pay(p, "  ")
        payment, created = self.pay(p, "bank-9")
        self.assertTrue(created)
        again, created = self.pay(p, "BANK-9")  # takror: zararsiz
        self.assertFalse(created)
        self.assertEqual(again.pk, payment.pk)
        with self.assertRaises(promotions.PromotionPaymentError):
            self.pay(p, "BANK-10")  # allaqachon to'langan
        self.assertEqual(PromotionPayment.objects.count(), 1)
        with self.assertRaises(ValueError):
            payment.save()
        with self.assertRaises(ValueError):
            payment.delete()

    def test_same_transaction_id_cannot_pay_two_invoices(self):
        p1 = Promotion.objects.get(pk=self.create().json()["id"])
        p2 = Promotion.objects.get(pk=self.create(listing=self.make_listing(self.org, "Ikki")).json()["id"])
        self.pay(p1, "SAME")
        with self.assertRaises(promotions.PromotionPaymentError):
            self.pay(p2, "SAME")

    def test_late_payment_when_slots_taken_needs_refund(self):
        p = Promotion.objects.get(pk=self.create().json()["id"])
        Promotion.objects.filter(pk=p.pk).update(reserved_until=timezone.now() - timedelta(hours=1))
        self.make_paid(self.make_listing(self.org, "B"), "B1")
        self.make_paid(self.make_listing(self.org, "C"), "C1")
        self.pay(p, "LATE")
        p.refresh_from_db()
        self.assertEqual(p.status, PromotionStatus.REFUND_REQUIRED)
        self.assertEqual(p.invoice.status, "paid")
        self.assertIsNone(p.ends_at)

    def test_late_payment_with_free_slot_activates(self):
        p = Promotion.objects.get(pk=self.create().json()["id"])
        Promotion.objects.filter(pk=p.pk).update(reserved_until=timezone.now() - timedelta(hours=1))
        self.pay(p, "LATE")
        p.refresh_from_db()
        self.assertEqual(p.status, PromotionStatus.ACTIVE)

    def test_active_cannot_be_cancelled_by_organization(self):
        p = self.make_paid(self.listing, "BANK-1")
        self.login(self.owner)
        r = self.client.post(reverse("promotion-cancel", args=[self.org.pk, p.pk]))
        self.assertEqual(r.status_code, 409)
        self.assertEqual(self.error_code(r), "cannot_cancel")

    def test_organization_api_cannot_record_payment(self):
        p = Promotion.objects.get(pk=self.create().json()["id"])
        for method in ("post", "patch", "put"):
            r = getattr(self.client, method)(
                reverse("promotion-detail", args=[self.org.pk, p.pk]),
                {"status": "active"}, format="json")
            self.assertEqual(r.status_code, 405)
        p.refresh_from_db()
        self.assertEqual(p.status, "pending")

    def test_separate_from_crm_billing(self):
        from apps.billing.models import Subscription

        before = Subscription.objects.get(organization=self.org)
        self.make_paid(self.listing, "BANK-1")
        after = Subscription.objects.get(organization=self.org)
        self.assertEqual((before.status, before.trial_ends_at, before.current_period_end),
                         (after.status, after.trial_ends_at, after.current_period_end))
        self.assertEqual(SubscriptionInvoice.objects.count(), 0)


@override_settings(ADS_WEBHOOK_SECRETS={"testpay": "ads-secret"},
                   BILLING_WEBHOOK_SECRETS={"crmpay": "crm-secret"})
class WebhookTests(PromoBase):
    def setUp(self):
        super().setUp()
        self.promotion = Promotion.objects.get(pk=self.create().json()["id"])

    def send(self, provider="testpay", secret="ads-secret", payload=None, signature=None):
        invoice = self.promotion.invoice
        payload = payload or {
            "invoice_number": invoice.number, "amount": str(invoice.amount),
            "currency": invoice.currency, "transaction_id": "TX-1", "timestamp": time.time(),
        }
        body = json.dumps(payload).encode()
        sig = signature if signature is not None else sign(secret, body)
        return APIClient().post(reverse("ads-webhook", args=[provider]), data=body,
                                content_type="application/json", HTTP_X_SIGNATURE=sig)

    def test_valid_activates_and_is_idempotent(self):
        r = self.send()
        self.assertEqual(r.status_code, 200, r.content)
        self.assertTrue(r.json()["created"])
        self.promotion.refresh_from_db()
        self.assertEqual(self.promotion.status, "active")
        r = self.send()
        self.assertEqual(r.status_code, 200)
        self.assertFalse(r.json()["created"])
        self.assertEqual(PromotionPayment.objects.count(), 1)

    def test_bad_signature_and_old_timestamp(self):
        self.assertEqual(self.send(signature="x" * 64).status_code, 403)
        invoice = self.promotion.invoice
        old = {"invoice_number": invoice.number, "amount": str(invoice.amount),
               "currency": invoice.currency, "transaction_id": "TX-2", "timestamp": time.time() - 3600}
        self.assertEqual(self.send(payload=old).status_code, 403)
        self.promotion.refresh_from_db()
        self.assertEqual(self.promotion.status, "pending")

    def test_unknown_provider_and_crm_keys_do_not_work(self):
        self.assertEqual(self.send(provider="yoq").status_code, 404)
        # CRM obunasi xizmati kaliti reklama manzilida ishlamaydi.
        self.assertEqual(self.send(provider="crmpay", secret="crm-secret").status_code, 404)

    def test_wrong_amount_rejected(self):
        invoice = self.promotion.invoice
        bad = {"invoice_number": invoice.number, "amount": "1",
               "currency": invoice.currency, "transaction_id": "TX-3", "timestamp": time.time()}
        self.assertEqual(self.send(payload=bad).status_code, 409)
        self.promotion.refresh_from_db()
        self.assertEqual(self.promotion.status, "pending")

    def test_unknown_invoice(self):
        bad = {"invoice_number": "ADS-YOQ", "amount": "1", "currency": "UZS",
               "transaction_id": "TX-4", "timestamp": time.time()}
        self.assertEqual(self.send(payload=bad).status_code, 400)


class PlacementApiTests(PromoBase):
    def test_public_list_shows_free_slots_and_hides_inactive(self):
        AdPlacement.objects.create(code="hidden", name="X", price_per_day=1, is_active=False)
        self.make_paid(self.listing, "BANK-1")
        r = self.anon.get(reverse("placement-list")).json()
        self.assertEqual([x["code"] for x in r], ["home-top"])
        self.assertEqual(r[0]["free_slots"], 1)
        self.assertNotIn("id", r[0])


class AdminPaymentTests(PromoBase):
    def test_admin_manual_payment_activates(self):
        from apps.accounts.models import User

        staff = User.objects.create_superuser("boss", "boss@example.com", "Boss-parol-12345")
        p = Promotion.objects.get(pk=self.create().json()["id"])
        c = APIClient()
        c.force_login(staff)
        r = c.post("/admin/marketplace/promotionpayment/add/", {
            "invoice": p.invoice.pk, "amount": str(p.invoice.amount), "method": "bank_transfer",
            "external_id": "bank-77", "paid_at_0": timezone.now().strftime("%Y-%m-%d"),
            "paid_at_1": "00:00:00", "note": "",
        }, format="multipart")
        self.assertEqual(r.status_code, 302, getattr(r, "content", b"")[:500])
        p.refresh_from_db()
        self.assertEqual(p.status, "active")
        self.assertEqual(PromotionPayment.objects.get().external_id, "BANK-77")


class ConcurrencyTests(TransactionTestCase):
    def test_last_slot_cannot_be_oversold(self):
        from django.contrib.auth import get_user_model

        User = get_user_model()
        placement = AdPlacement.objects.create(code="one", name="Bitta", max_slots=1, price_per_day=100)
        org = Organization.objects.create(name="O", type=Organization.Type.LEARNING_CENTER)
        user = User.objects.create_user("u", password="x")
        listings = [
            Listing.objects.create(organization=org, kind="center", title=f"L{i}", description="x",
                                   region="tashkent_city", phone="1", status="published")
            for i in range(4)
        ]
        results = []

        def worker(listing):
            try:
                promotions.create_promotion(organization=org, user=user, listing_id=listing.pk,
                                            placement_code="one", days=1)
                results.append("ok")
            except Exception as e:  # noqa: BLE001
                results.append(type(e).__name__)
            finally:
                connection.close()

        threads = [threading.Thread(target=worker, args=(l,)) for l in listings]
        [t.start() for t in threads]
        [t.join() for t in threads]
        self.assertEqual(results.count("ok"), 1, results)
        self.assertEqual(Promotion.objects.count(), 1)
