from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import generics
from rest_framework.generics import get_object_or_404
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.organizations import roles
from apps.organizations.permissions import OrganizationScopedMixin

from . import services
from .models import Notification
from .serializers import NotificationSerializer, ReadAllSerializer, UnreadCountSerializer


class _Mixin(OrganizationScopedMixin):
    """Bildirishnoma — foydalanuvchining o'zi uchun; obuna tugagan bo'lsa ham o'qish/belgilash ishlaydi."""

    allow_without_subscription = True

    def mine(self):
        return Notification.objects.filter(organization=self.organization, user=self.request.user)


class NotificationListView(_Mixin, generics.ListAPIView):
    serializer_class = NotificationSerializer
    permission_map = {"GET": roles.NOTIFICATION_SELF}

    def get_queryset(self):
        qs = self.mine()
        p = self.request.query_params
        if p.get("unread") in ("1", "true"):
            qs = qs.filter(is_read=False)
        if p.get("kind"):
            qs = qs.filter(kind=p["kind"][:40])
        return qs

    @extend_schema(parameters=[OpenApiParameter("unread", bool), OpenApiParameter("kind", str)])
    def get(self, request, *args, **kwargs):
        return super().get(request, *args, **kwargs)


class UnreadCountView(_Mixin, APIView):
    http_method_names = ["get", "head", "options"]
    permission_map = {"GET": roles.NOTIFICATION_SELF}

    @extend_schema(responses=UnreadCountSerializer)
    def get(self, request, org_id):
        return Response({"count": self.mine().filter(is_read=False).count()})


class MarkReadView(_Mixin, APIView):
    http_method_names = ["post", "options"]
    permission_map = {"POST": roles.NOTIFICATION_SELF}

    @extend_schema(request=None, responses=NotificationSerializer)
    def post(self, request, org_id, pk):
        item = get_object_or_404(self.mine(), pk=pk)
        services.mark_read(self.mine().filter(pk=item.pk))
        item.refresh_from_db()
        return Response(NotificationSerializer(item).data)


class MarkAllReadView(_Mixin, APIView):
    http_method_names = ["post", "options"]
    permission_map = {"POST": roles.NOTIFICATION_SELF}

    @extend_schema(request=None, responses=ReadAllSerializer)
    def post(self, request, org_id):
        return Response({"updated": services.mark_read(self.mine())})
    