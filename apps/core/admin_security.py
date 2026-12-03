"""Admin login sahifasini parol tanlashdan himoya qilish (to'lovlar admin
panelda tasdiqlanadi, shuning uchun muhim)."""

import hashlib

from django.contrib import admin
from django.contrib.auth.decorators import login_not_required
from django.http import HttpResponse
from django.views.decorators.cache import never_cache
from rest_framework.throttling import SimpleRateThrottle


class AdminLoginIPThrottle(SimpleRateThrottle):
    scope = "admin_login_ip"

    def get_cache_key(self, request, view):
        return self.cache_format % {"scope": self.scope, "ident": self.get_ident(request)}


class AdminLoginUserThrottle(SimpleRateThrottle):
    scope = "admin_login_user"

    def get_cache_key(self, request, view):
        username = request.POST.get("username", "").strip().casefold()
        if not username:
            return None
        return self.cache_format % {
            "scope": self.scope,
            "ident": hashlib.sha256(username.encode()).hexdigest(),
        }


@never_cache
@login_not_required
def admin_login(request, extra_context=None):
    if request.method == "POST":
        for throttle in (AdminLoginIPThrottle(), AdminLoginUserThrottle()):
            if not throttle.allow_request(request, None):
                response = HttpResponse(
                    "Juda ko'p urinish. Birozdan keyin qayta urinib ko'ring.",
                    status=429,
                    content_type="text/plain; charset=utf-8",
                )
                response["Retry-After"] = str(int(throttle.wait() or 60) + 1)
                return response
    return admin.site.login(request, extra_context)
