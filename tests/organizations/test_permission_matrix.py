"""Rollar × endpointlar huquq jadvali: har bir marshrut va usul uchun har bir rol sinaladi.

Qoida: rolda marshrut `permission_map` dagi ruxsat bo'lmasa, javob aynan «Bu amalni bajarishga ruxsat yo'q» (403)
bo'lishi shart; ruxsat bo'lsa, bu 403 bo'lmasligi shart (boshqa javob: 200/400/404/409 — obyekt yo'q va h.k.).
"""

import re

from django.urls import get_resolver

from apps.organizations.models import Organization
from apps.organizations.permissions import OrganizationScopedMixin
from apps.organizations.roles import ROLE_PERMISSIONS, Role, has_permission
from tests.organizations.helpers import TenantTestCase

DENIED = "Bu amalni bajarishga ruxsat yo'q."
HTTP = {"GET": "get", "POST": "post", "PATCH": "patch", "PUT": "put", "DELETE": "delete"}


def org_routes():
    def walk(patterns, prefix=""):
        for p in patterns:
            s = prefix + str(p.pattern)
            if hasattr(p, "url_patterns"):
                yield from walk(p.url_patterns, s)
            else:
                yield p, s

    for p, route in walk(get_resolver().url_patterns):
        if "org_id" in route:
            cls = getattr(p.callback, "cls", None) or getattr(p.callback, "view_class", None)
            yield cls, route


def build_url(route, org_id):
    url = "/" + route.replace("<int:org_id>", str(org_id))
    return re.sub(r"<[^>]+>", "999999", url).replace("^", "").replace("$", "")


class PermissionMatrixTests(TenantTestCase):
    def setUp(self):
        self.owner = self.make_user("owner")
        self.center = self.make_org("Markaz", owner=self.owner)
        self.school = self.make_org("Maktab", owner=self.owner)
        Organization.objects.filter(pk=self.school.pk).update(type="private_school")
        self.users = {}
        for role in Role:
            u = self.make_user(f"u_{role.value}")
            self.join(u, self.center, role)
            self.join(u, self.school, role)
            self.users[role] = u

    def org_for(self, cls):
        return self.school if cls.__module__.startswith("apps.school") else self.center

    def test_every_role_gets_exactly_its_permissions(self):
        checked = 0
        for cls, route in org_routes():
            self.assertTrue(issubclass(cls, OrganizationScopedMixin), route)
            org = self.org_for(cls)
            url = build_url(route, org.pk)
            for method, perm in cls.permission_map.items():
                self.assertIn(perm, ROLE_PERMISSIONS[Role.OWNER], f"{route}: noma'lum ruxsat {perm}")
                if method not in cls().allowed_methods:
                    continue
                for role in Role:
                    self.client.force_authenticate(self.users[role])
                    r = getattr(self.client, HTTP[method])(url, {}, format="json")
                    denied = r.status_code == 403 and DENIED in r.content.decode()
                    allowed = has_permission(role, perm)
                    self.assertEqual(
                        denied, not allowed,
                        f"{role.value} {method} /{route} ({perm}): status={r.status_code}, kutilgan ruxsat={allowed}")
                    checked += 1
        self.assertGreater(checked, 1000)

    def test_unmapped_method_is_denied(self):
        """permission_map da ko'rsatilmagan usul hech bir rolga ochiq emas (egasiga ham)."""
        for cls, route in org_routes():
            for method in HTTP:
                if method in cls.permission_map or method not in cls().allowed_methods:
                    continue
                self.client.force_authenticate(self.users[Role.OWNER])
                r = getattr(self.client, HTTP[method])(build_url(route, self.org_for(cls).pk), {}, format="json")
                self.assertEqual(r.status_code, 403, f"{method} /{route}")


class MatrixDocTests(TenantTestCase):
    def test_doc_is_in_sync_with_code(self):
        from pathlib import Path

        from django.conf import settings

        from apps.organizations.management.commands.permission_matrix import build

        doc = (Path(settings.BASE_DIR) / "docs" / "rollar-huquqlar-jadvali.md").read_text(encoding="utf-8")
        self.assertEqual(doc.replace("\r\n", "\n").strip(), build().strip(),
                         "docs/rollar-huquqlar-jadvali.md eskirgan: `python manage.py permission_matrix > docs/rollar-huquqlar-jadvali.md`")

    def test_role_hierarchy_invariants(self):
        """Admin direktorga, hisobchi/o'qituvchi administratorga xos amallarga ega emas."""
        for role in (Role.ADMIN, Role.ACCOUNTANT, Role.TEACHER):
            self.assertNotIn("branch.transfer", ROLE_PERMISSIONS[role])
            self.assertNotIn("org.manage", ROLE_PERMISSIONS[role])
            self.assertNotIn("billing.manage", ROLE_PERMISSIONS[role])
        for perm in ("members.manage", "members.invite", "student.manage", "payment.void", "salary.manage"):
            self.assertNotIn(perm, ROLE_PERMISSIONS[Role.TEACHER])
        self.assertNotIn("payment.manage", ROLE_PERMISSIONS[Role.TEACHER])
        self.assertNotIn("student.manage", ROLE_PERMISSIONS[Role.ACCOUNTANT])
        self.assertNotIn("salary.manage", ROLE_PERMISSIONS[Role.ADMIN])
        self.assertNotIn("payment.void", ROLE_PERMISSIONS[Role.ADMIN])
