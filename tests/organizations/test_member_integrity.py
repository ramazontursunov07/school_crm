import threading
from django.utils import timezone

from django.db import connection
from django.test import TransactionTestCase
from rest_framework.exceptions import NotFound, PermissionDenied, ValidationError

from apps.audit.models import AuditLog
from apps.organizations import services
from apps.organizations.models import Branch, Membership, Organization
from apps.organizations.roles import Role

from .helpers import TenantTestCase


class MemberIntegrityBase(TenantTestCase):
    def setUp(self):
        self.owner = self.make_user("owner")
        self.org = self.make_org("A", owner=self.owner)
        self.owner_m = Membership.objects.get(user=self.owner)
        self.admin = self.make_user("admin")
        self.admin_m = self.join(self.admin, self.org, Role.ADMIN)
        self.teacher = self.make_user("teacher")
        self.teacher_m = self.join(self.teacher, self.org, Role.TEACHER)
        self.main = self.org.branches.get()

    def update(self, target, actor, **changes):
        return services.update_membership(
            target=target, actor_membership=actor, changes=changes
        )


class StaleDataTests(MemberIntegrityBase):
    """So'rov o'qilgandan keyin ma'lumot o'zgargan bo'lsa (parallel so'rov),
    eskirgan nusxa asosida qaror qabul qilinmasligi kerak."""

    def test_stale_target_cannot_bypass_rank_check(self):
        stale = Membership.objects.get(pk=self.teacher_m.pk)  # teacher
        Membership.objects.filter(pk=self.teacher_m.pk).update(role=Role.ADMIN)  # endi admin bilan teng

        with self.assertRaises(PermissionDenied):
            self.update(stale, self.admin_m, is_active=False)

        self.assertTrue(Membership.objects.get(pk=self.teacher_m.pk).is_active)

    def test_role_change_does_not_resurrect_concurrently_deactivated_member(self):
        stale = Membership.objects.get(pk=self.teacher_m.pk)  # hali faol
        Membership.objects.filter(pk=self.teacher_m.pk).update(is_active=False)

        self.update(stale, self.admin_m, role=Role.ACCOUNTANT)

        fresh = Membership.objects.get(pk=self.teacher_m.pk)
        self.assertEqual(fresh.role, Role.ACCOUNTANT)
        self.assertFalse(fresh.is_active)  # eskirgan nusxa uni qayta faollashtirmadi

    def test_role_change_does_not_overwrite_concurrent_branch_change(self):
        stale = Membership.objects.get(pk=self.teacher_m.pk)
        Membership.objects.filter(pk=self.teacher_m.pk).update(branch=self.main)

        self.update(stale, self.admin_m, role=Role.ACCOUNTANT)

        self.assertEqual(Membership.objects.get(pk=self.teacher_m.pk).branch, self.main)

    def test_actor_deactivated_in_the_meantime_is_denied(self):
        stale_actor = Membership.objects.get(pk=self.admin_m.pk)
        Membership.objects.filter(pk=self.admin_m.pk).update(is_active=False)

        with self.assertRaises(PermissionDenied):
            self.update(self.teacher_m, stale_actor, is_active=False)

        self.assertTrue(Membership.objects.get(pk=self.teacher_m.pk).is_active)

    def test_actor_demoted_in_the_meantime_is_denied(self):
        stale_actor = Membership.objects.get(pk=self.admin_m.pk)  # admin
        Membership.objects.filter(pk=self.admin_m.pk).update(role=Role.TEACHER)

        with self.assertRaises(PermissionDenied):
            self.update(self.teacher_m, stale_actor, role=Role.ACCOUNTANT)

        self.assertEqual(Membership.objects.get(pk=self.teacher_m.pk).role, Role.TEACHER)

    def test_target_deleted_in_the_meantime_is_not_found(self):
        stale = Membership.objects.get(pk=self.teacher_m.pk)
        Membership.objects.filter(pk=self.teacher_m.pk).delete()

        with self.assertRaises(NotFound):
            self.update(stale, self.admin_m, is_active=False)


class ValidationIntegrityTests(MemberIntegrityBase):
    def test_members_of_different_organizations_cannot_be_mixed(self):
        other_owner = self.make_user("other")
        other_org = self.make_org("B", owner=other_owner)
        other_m = Membership.objects.get(user=other_owner)

        with self.assertRaises(PermissionDenied):
            self.update(self.teacher_m, other_m, is_active=False)

        self.assertTrue(Membership.objects.get(pk=self.teacher_m.pk).is_active)
        self.assertIsNotNone(other_org)

    def test_unknown_role_is_rejected(self):
        with self.assertRaises(ValidationError):
            self.update(self.teacher_m, self.owner_m, role="superadmin")

        self.assertEqual(Membership.objects.get(pk=self.teacher_m.pk).role, Role.TEACHER)

    def test_branch_deactivated_before_save_is_rejected(self):
        branch = Branch.objects.create(organization=self.org, name="Yangi")
        Branch.objects.filter(pk=branch.pk).update(is_active=False)

        with self.assertRaises(ValidationError):
            self.update(self.teacher_m, self.owner_m, branch=branch)

        self.assertIsNone(Membership.objects.get(pk=self.teacher_m.pk).branch)

    def test_foreign_branch_is_rejected_at_service_level(self):
        other_org = self.make_org("B", owner=self.make_user("other"))
        foreign = other_org.branches.get()

        with self.assertRaises(ValidationError):
            self.update(self.teacher_m, self.owner_m, branch=foreign)

        self.assertIsNone(Membership.objects.get(pk=self.teacher_m.pk).branch)

    def test_valid_branch_can_be_set_and_cleared(self):
        self.update(self.teacher_m, self.owner_m, branch=self.main)
        self.assertEqual(Membership.objects.get(pk=self.teacher_m.pk).branch, self.main)

        self.update(self.teacher_m, self.owner_m, branch=None)
        self.assertIsNone(Membership.objects.get(pk=self.teacher_m.pk).branch)

    def test_no_op_update_writes_no_audit_entry(self):
        self.update(self.teacher_m, self.owner_m, role=Role.TEACHER, is_active=True)

        self.assertFalse(AuditLog.objects.filter(action="membership.updated").exists())

    def test_audit_records_only_real_changes(self):
        self.update(self.teacher_m, self.owner_m, role=Role.ACCOUNTANT, is_active=True)

        entry = AuditLog.objects.get(action="membership.updated")
        self.assertEqual(
            entry.metadata["changes"],
            {"role": {"old": Role.TEACHER, "new": Role.ACCOUNTANT}},
        )

    def test_last_active_owner_still_protected(self):
        ghost = self.make_user("ghost")
        ghost_m = self.join(ghost, self.org, Role.OWNER, is_active=False)

        for changes in ({"is_active": False}, {"role": Role.DIRECTOR}):
            with self.assertRaises((ValidationError, PermissionDenied)):
                self.update(self.owner_m, ghost_m, **changes)

        self.assertTrue(Membership.objects.get(pk=self.owner_m.pk).is_active)


class ConcurrentOwnerChangeTests(TransactionTestCase):
    """Haqiqiy parallel so'rovlar (alohida ulanishlar): ikki ega bir-birini
    bir vaqtda tushirmoqchi bo'lsa, tashkilot egasiz qolmasligi va
    deadlock bo'lmasligi kerak."""

    def test_two_owners_cannot_demote_each_other_simultaneously(self):
        from django.contrib.auth import get_user_model

        User = get_user_model()
        a = User.objects.create_user(username="own_a", password="x-Test-12345")
        b = User.objects.create_user(username="own_b", password="x-Test-12345")
        org = Organization.objects.create(name="Org", type=Organization.Type.LEARNING_CENTER)
        from datetime import timedelta

        from apps.billing.models import Plan, Subscription

        now = timezone.now()
        Subscription.objects.create(
            organization=org,
            plan=Plan.objects.create(code="t", name="T", price_monthly=1),
            status=Subscription.Status.TRIALING,
            trial_started_at=now,
            trial_ends_at=now + timedelta(days=14),
        )
        ma = Membership.objects.create(user=a, organization=org, role=Role.OWNER)
        mb = Membership.objects.create(user=b, organization=org, role=Role.OWNER)

        barrier = threading.Barrier(2)
        outcomes = {}

        def demote(name, actor_pk, target_pk):
            try:
                actor = Membership.objects.get(pk=actor_pk)
                target = Membership.objects.get(pk=target_pk)
                barrier.wait(timeout=10)
                services.update_membership(
                    target=target, actor_membership=actor, changes={"role": Role.DIRECTOR}
                )
                outcomes[name] = "ok"
            except Exception as exc:  # noqa: BLE001
                outcomes[name] = type(exc).__name__
            finally:
                connection.close()

        threads = [
            threading.Thread(target=demote, args=("a", ma.pk, mb.pk)),
            threading.Thread(target=demote, args=("b", mb.pk, ma.pk)),
        ]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=30)

        owners = Membership.objects.filter(
            organization=org, role=Role.OWNER, is_active=True
        ).count()
        self.assertGreaterEqual(owners, 1, outcomes)
        self.assertNotIn("OperationalError", outcomes.values(), outcomes)  # deadlock yo'q
        self.assertNotIn("DeadlockDetected", outcomes.values(), outcomes)
        self.assertEqual(sorted(outcomes.values()).count("ok"), 1, outcomes)
