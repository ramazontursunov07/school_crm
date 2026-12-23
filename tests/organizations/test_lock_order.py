"""Qulf tartibi: tashkilot qatori har doim a'zolik qatoridan OLDIN qulflanadi (deadlock bo'lmasligi uchun)."""

from django.db import connection
from django.test.utils import CaptureQueriesContext

from apps.organizations.models import Membership
from tests.organizations.test_invitation_fixes import InvitationFixesBase


def lock_order(queries):
    """FOR UPDATE so'rovlarida jadval tartibi: ['organizations_organization', 'organizations_membership', ...]."""
    out = []
    for q in queries:
        sql = q["sql"]
        if "FOR UPDATE" in sql and " FROM " in sql:
            out.append(sql.split(" FROM ", 1)[1].split()[0].strip('"'))
    return out


class LockOrderTests(InvitationFixesBase):
    def test_rejoining_member_locks_organization_before_membership(self):
        vali = self.make_user("vali")
        m = Membership.objects.create(user=vali, organization=self.org, role="teacher", is_active=False)
        token = self.invite(email="vali@example.com").json()["token"]
        self.login(vali)
        with CaptureQueriesContext(connection) as ctx:
            r = self.client.post(self.accept_url, {"token": token})
        self.assertEqual(r.status_code, 200, r.content)
        order = lock_order(ctx.captured_queries)
        first_org = order.index("organizations_organization")
        first_membership = order.index("organizations_membership")
        self.assertLess(first_org, first_membership, order)
        m.refresh_from_db()
        self.assertTrue(m.is_active)

    def test_reactivation_locks_organization_before_membership(self):
        vali = self.make_user("vali")
        m = Membership.objects.create(user=vali, organization=self.org, role="teacher", is_active=False)
        self.login(self.owner)
        with CaptureQueriesContext(connection) as ctx:
            r = self.client.patch(f"/api/v1/organizations/{self.org.pk}/members/{m.pk}/", {"is_active": True})
        self.assertEqual(r.status_code, 200, r.content)
        order = lock_order(ctx.captured_queries)
        self.assertLess(order.index("organizations_organization"), order.index("organizations_membership"), order)
