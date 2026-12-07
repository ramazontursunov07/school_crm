import threading
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.db import connection, transaction
from django.test import TransactionTestCase
from django.utils import timezone

from apps.billing.models import Plan, Subscription
from apps.billing.services import PlanLimitReached, ensure_within_limit
from apps.organizations.models import Branch, Organization
from apps.organizations.roles import Role


class LimitCountedAfterLockTests(TransactionTestCase):
    """`current` funksiya bo'lsa, qulfdan keyin hisoblanadi: parallel so'rovlar limitni oshira olmaydi."""

    def test_branch_limit_with_parallel_creators(self):
        org = Organization.objects.create(name="O", type=Organization.Type.LEARNING_CENTER)
        plan = Plan.objects.create(code="p", name="P", price_monthly=1000, max_branches=2)
        now = timezone.now()
        Subscription.objects.create(organization=org, plan=plan, status="trialing",
                                    trial_started_at=now, trial_ends_at=now + timedelta(days=14))
        results = []

        def worker(i):
            try:
                with transaction.atomic():
                    ensure_within_limit(
                        org, kind="branches",
                        current=lambda: Branch.objects.filter(organization=org, is_active=True).count(),
                    )
                    Branch.objects.create(organization=org, name=f"F{i}")
                results.append("ok")
            except PlanLimitReached:
                results.append("limit")
            finally:
                connection.close()

        threads = [threading.Thread(target=worker, args=(i,)) for i in range(6)]
        [t.start() for t in threads]
        [t.join() for t in threads]
        self.assertEqual(results.count("ok"), 2, results)
        self.assertEqual(Branch.objects.filter(organization=org).count(), 2)
        