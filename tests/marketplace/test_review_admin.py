from django.contrib.admin.sites import site
from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from apps.audit.models import AuditLog
from apps.marketplace.admin import ReviewAdmin
from apps.marketplace.models import Listing, Review
from apps.organizations.models import Organization

User = get_user_model()


class ReviewAdminTests(TestCase):
    def setUp(self):
        self.boss = User.objects.create_superuser(
            username="boss", email="boss@example.com", password="Test-parol-12345"
        )
        self.client.force_login(self.boss)
        org = Organization.objects.create(name="Markaz", type=Organization.Type.LEARNING_CENTER)
        listing = Listing.objects.create(
            organization=org, kind="center", title="Ingliz tili", description="T",
            region="tashkent_city", phone="+998900000000", status="published",
        )
        self.review = Review.objects.create(listing=listing, rating=1, text="Yomon")

    def test_admin_can_hide_review_and_it_is_audited(self):
        url = reverse("admin:marketplace_review_change", args=[self.review.pk])

        response = self.client.post(url, {"status": "hidden"})

        self.assertEqual(response.status_code, 302)
        self.review.refresh_from_db()
        self.assertEqual(self.review.status, "hidden")
        self.assertEqual(self.review.text, "Yomon")  # matnni admin o'zgartira olmaydi
        log = AuditLog.objects.get(action="review.moderated")
        self.assertEqual(log.metadata, {"from": "visible", "to": "hidden"})

    def test_admin_cannot_add_or_delete(self):
        admin_obj = ReviewAdmin(Review, site)
        self.assertFalse(admin_obj.has_add_permission(None))
        self.assertFalse(admin_obj.has_delete_permission(None, self.review))
