from unittest import mock

from django.db import IntegrityError
from django.urls import reverse
from rest_framework.exceptions import ValidationError

from apps.audit.models import AuditLog
from apps.organizations import services
from apps.organizations.models import Branch, Invitation, Membership
from apps.organizations.roles import Role

from .helpers import TenantTestCase


class InvitationFixesBase(TenantTestCase):
    def setUp(self):
        self.owner = self.make_user("owner")
        self.org = self.make_org("A", owner=self.owner)
        self.owner_m = Membership.objects.get(user=self.owner)
        self.main = self.org.branches.get()
        self.second = Branch.objects.create(organization=self.org, name="Chilonzor")
        self.invite_url = reverse("invitation-list", args=[self.org.id])
        self.accept_url = reverse("invitation-accept")

    def invite(self, as_user=None, **data):
        self.login(as_user or self.owner)
        data.setdefault("role", "teacher")
        return self.client.post(self.invite_url, data)

    def accept(self, user, token):
        self.login(user)
        return self.client.post(self.accept_url, {"token": token})

    def message(self, response):
        details = response.json()["error"]["details"]
        return (details.get("detail") or details.get("token"))[0]


class InactiveBranchTests(InvitationFixesBase):
    def test_invitation_to_deactivated_branch_cannot_be_accepted(self):
        token = self.invite(email="vali@example.com", branch=self.second.id).json()["token"]
        Branch.objects.filter(pk=self.second.pk).update(is_active=False)
        vali = self.make_user("vali")

        response = self.accept(vali, token)

        self.assertEqual(response.status_code, 400)
        self.assertIn("filial", self.message(response))
        self.assertFalse(Membership.objects.filter(user=vali, organization=self.org).exists())
        self.assertEqual(Invitation.objects.get().status, Invitation.Status.PENDING)
        self.assertFalse(AuditLog.objects.filter(action="invitation.accepted").exists())

    def test_member_is_never_silently_given_access_to_all_branches(self):
        token = self.invite(email="vali@example.com", branch=self.second.id).json()["token"]
        Branch.objects.filter(pk=self.second.pk).update(is_active=False)
        vali = self.make_user("vali")

        self.accept(vali, token)

        # Filialsiz (branch=None) xodim barcha filiallarga kira oladi; bunday
        # xodim yaratilmasligi kerak.
        self.assertEqual(Membership.objects.filter(organization=self.org, branch=None).count(), 1)
        self.assertFalse(Membership.objects.filter(user=vali).exists())

    def test_accept_works_again_after_branch_is_reactivated(self):
        token = self.invite(email="vali@example.com", branch=self.second.id).json()["token"]
        Branch.objects.filter(pk=self.second.pk).update(is_active=False)
        vali = self.make_user("vali")
        self.assertEqual(self.accept(vali, token).status_code, 400)
        Branch.objects.filter(pk=self.second.pk).update(is_active=True)

        response = self.accept(vali, token)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(Membership.objects.get(user=vali).branch, self.second)

    def test_wrong_account_does_not_learn_about_branch_state(self):
        token = self.invite(email="vali@example.com", branch=self.second.id).json()["token"]
        Branch.objects.filter(pk=self.second.pk).update(is_active=False)
        eve = self.make_user("eve")

        response = self.accept(eve, token)

        self.assertEqual(response.status_code, 400)
        self.assertNotIn("filial", self.message(response).lower())

    def test_cannot_create_invitation_for_inactive_branch(self):
        Branch.objects.filter(pk=self.second.pk).update(is_active=False)

        response = self.invite(email="vali@example.com", branch=self.second.id)

        self.assertEqual(response.status_code, 400)
        self.assertFalse(Invitation.objects.exists())


class BranchIsKeptTests(InvitationFixesBase):
    def test_new_member_gets_invited_branch(self):
        token = self.invite(email="vali@example.com", branch=self.second.id).json()["token"]
        vali = self.make_user("vali")

        self.accept(vali, token)

        self.assertEqual(Membership.objects.get(user=vali).branch, self.second)

    def test_returning_member_gets_new_branch_and_role(self):
        vali = self.make_user("vali")
        old = self.join(vali, self.org, Role.DIRECTOR, is_active=False, branch=self.main)
        token = self.invite(email="vali@example.com", branch=self.second.id, role="admin").json()["token"]

        self.accept(vali, token)

        old.refresh_from_db()
        self.assertTrue(old.is_active)
        self.assertEqual(old.branch, self.second)
        self.assertEqual(old.role, Role.ADMIN)

    def test_invitation_without_branch_creates_member_for_all_branches(self):
        token = self.invite(email="vali@example.com").json()["token"]
        vali = self.make_user("vali")

        self.accept(vali, token)

        self.assertIsNone(Membership.objects.get(user=vali).branch)


class InviterAuthorityTests(InvitationFixesBase):
    def setUp(self):
        super().setUp()
        self.director = self.make_user("director")
        self.director_m = self.join(self.director, self.org, Role.DIRECTOR)
        self.vali = self.make_user("vali")

    def token_from_director(self, role="admin"):
        return self.invite(as_user=self.director, email="vali@example.com", role=role).json()["token"]

    def test_invitation_still_works_while_inviter_is_authorized(self):
        token = self.token_from_director()

        self.assertEqual(self.accept(self.vali, token).status_code, 200)

    def test_deactivated_inviter_invitation_is_rejected(self):
        token = self.token_from_director()
        Membership.objects.filter(pk=self.director_m.pk).update(is_active=False)

        response = self.accept(self.vali, token)

        self.assertEqual(response.status_code, 400)
        self.assertFalse(Membership.objects.filter(user=self.vali).exists())

    def test_demoted_inviter_cannot_hand_out_higher_role(self):
        token = self.token_from_director(role="admin")
        Membership.objects.filter(pk=self.director_m.pk).update(role=Role.TEACHER)

        self.assertEqual(self.accept(self.vali, token).status_code, 400)
        self.assertFalse(Membership.objects.filter(user=self.vali).exists())

    def test_inviter_with_enough_rank_after_change_is_still_fine(self):
        token = self.token_from_director(role="teacher")
        Membership.objects.filter(pk=self.director_m.pk).update(role=Role.ADMIN)

        self.assertEqual(self.accept(self.vali, token).status_code, 200)

    def test_deleted_inviter_invitation_is_rejected(self):
        token = self.token_from_director()
        self.director.delete()

        self.assertEqual(self.accept(self.vali, token).status_code, 400)

    def test_inviter_who_left_another_organization_is_unaffected(self):
        other_org = self.make_org("B", owner=self.make_user("other_owner"))
        self.join(self.director, other_org, Role.DIRECTOR)
        token = self.token_from_director()
        Membership.objects.filter(user=self.director, organization=other_org).update(is_active=False)

        self.assertEqual(self.accept(self.vali, token).status_code, 200)


class RevokeLogicTests(InvitationFixesBase):
    def test_revoke_cannot_overwrite_an_invitation_accepted_meanwhile(self):
        raw = self.invite(email="vali@example.com").json()
        stale = Invitation.objects.get(pk=raw["id"])  # status hali "pending"
        vali = self.make_user("vali")
        self.accept(vali, raw["token"])

        with self.assertRaises(ValidationError):
            services.revoke_invitation(invitation=stale, actor_membership=self.owner_m)

        self.assertEqual(Invitation.objects.get(pk=raw["id"]).status, Invitation.Status.ACCEPTED)
        self.assertFalse(AuditLog.objects.filter(action="invitation.revoked").exists())

    def test_revoke_via_api_after_accept_is_400_and_keeps_accepted(self):
        raw = self.invite(email="vali@example.com").json()
        self.accept(self.make_user("vali"), raw["token"])
        self.login(self.owner)

        response = self.client.delete(reverse("invitation-detail", args=[self.org.id, raw["id"]]))

        self.assertEqual(response.status_code, 400)
        self.assertEqual(Invitation.objects.get().status, Invitation.Status.ACCEPTED)

    def test_expired_invitation_gets_clear_message_and_is_not_changed(self):
        from datetime import timedelta

        from django.utils import timezone

        raw = self.invite(email="vali@example.com").json()
        Invitation.objects.filter(pk=raw["id"]).update(expires_at=timezone.now() - timedelta(hours=1))
        self.login(self.owner)

        response = self.client.delete(reverse("invitation-detail", args=[self.org.id, raw["id"]]))

        self.assertEqual(response.status_code, 400)
        self.assertIn("muddati", self.message(response))
        self.assertEqual(Invitation.objects.get().status, Invitation.Status.PENDING)

    def test_revoked_invitation_cannot_be_accepted(self):
        raw = self.invite(email="vali@example.com").json()
        self.login(self.owner)
        self.client.delete(reverse("invitation-detail", args=[self.org.id, raw["id"]]))

        response = self.accept(self.make_user("vali"), raw["token"])

        self.assertEqual(response.status_code, 400)


class DuplicateInvitationMessageTests(InvitationFixesBase):
    def test_message_tells_until_when_and_what_to_do(self):
        first = self.invite(email="vali@example.com").json()

        response = self.invite(email="VALI@example.com", role="admin")

        self.assertEqual(response.status_code, 400)
        message = self.message(response)
        self.assertIn("allaqachon yuborilgan", message)
        self.assertIn("bekor qiling", message)
        from django.utils import timezone

        expires = timezone.localtime(Invitation.objects.get(pk=first["id"]).expires_at)
        self.assertIn(expires.strftime("%d.%m.%Y"), message)

    def test_duplicate_by_phone_has_same_message(self):
        self.invite(phone="+998901234567")

        response = self.invite(phone="+998901234567")

        self.assertEqual(response.status_code, 400)
        self.assertIn("bekor qiling", self.message(response))
        self.assertEqual(Invitation.objects.count(), 1)

    def test_existing_member_message(self):
        vali = self.make_user("vali")
        self.join(vali, self.org, Role.TEACHER)

        response = self.invite(email="vali@example.com")

        self.assertEqual(response.status_code, 400)
        self.assertIn("allaqachon", self.message(response))
        self.assertIn("xodim", self.message(response))

    def test_race_between_two_requests_returns_clear_400_not_500(self):
        self.login(self.owner)
        with mock.patch.object(Invitation, "create_with_token", side_effect=IntegrityError):
            response = self.client.post(self.invite_url, {"email": "vali@example.com", "role": "teacher"})

        self.assertEqual(response.status_code, 400)
        self.assertIn("bekor qiling", self.message(response))
        self.assertFalse(Invitation.objects.exists())

    def test_can_reinvite_after_revoking(self):
        first = self.invite(email="vali@example.com").json()
        self.login(self.owner)
        self.client.delete(reverse("invitation-detail", args=[self.org.id, first["id"]]))

        self.assertEqual(self.invite(email="vali@example.com").status_code, 201)
