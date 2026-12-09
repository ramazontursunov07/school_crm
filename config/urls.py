from django.contrib import admin
from django.urls import include, path
from drf_spectacular.views import SpectacularAPIView, SpectacularSwaggerView

from apps.core.admin_security import admin_login

urlpatterns = [
    # admin.site.urls dan OLDIN: login urinishlari cheklanadi.
    path("admin/login/", admin_login),
    path("admin/", admin.site.urls),
    path("api/v1/", include("apps.core.urls")),
    path("api/v1/", include("apps.accounts.urls")),
    path("api/v1/", include("apps.organizations.urls")),
    path("api/v1/", include("apps.audit.urls")),
    path("api/v1/", include("apps.family.urls")),
    path('api/v1/', include('apps.billing.urls')),
    path("api/v1/", include("apps.marketplace.urls")),
    path("api/v1/", include("apps.crm.urls")),
    path("api/v1/", include("apps.notifications.urls")),
    path("api/v1/", include("apps.school.urls")),
    path("api/v1/schema/", SpectacularAPIView.as_view(), name="schema"),
    path(
        "api/v1/docs/",
        SpectacularSwaggerView.as_view(url_name="schema"),
        name="docs",
    ),
]

handler400 = "apps.core.views.bad_request"
handler403 = "apps.core.views.permission_denied"
handler404 = "apps.core.views.not_found"
handler500 = "apps.core.views.server_error"
