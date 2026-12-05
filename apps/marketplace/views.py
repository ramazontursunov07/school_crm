from drf_spectacular.utils import extend_schema
from rest_framework import generics, status
from rest_framework.generics import get_object_or_404
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.organizations import roles
from apps.organizations.permissions import OrganizationScopedMixin

from . import services
from .models import Listing
from .serializers import ListingSerializer


class _ListingBase(OrganizationScopedMixin):
    # E'lon CRM obunasiga bog'liq emas (e'lon to'lovlari alohida bo'ladi).
    allow_without_subscription = True

    def get_queryset(self):
        return Listing.objects.filter(organization=self.organization)


class ListingListCreateView(_ListingBase, generics.ListCreateAPIView):
    serializer_class = ListingSerializer
    permission_map = {"GET": roles.LISTING_VIEW, "POST": roles.LISTING_MANAGE}

    def get_queryset(self):
        qs = super().get_queryset()
        status_ = self.request.query_params.get("status")
        if status_:
            qs = qs.filter(status=status_)
        return qs

    def perform_create(self, serializer):
        serializer.instance = services.create_listing(
            organization=self.organization,
            user=self.request.user,
            data=serializer.validated_data,
            request=self.request,
        )


class ListingDetailView(_ListingBase, generics.RetrieveUpdateAPIView):
    serializer_class = ListingSerializer
    http_method_names = ["get", "patch", "head", "options"]
    permission_map = {"GET": roles.LISTING_VIEW, "PATCH": roles.LISTING_MANAGE}

    def perform_update(self, serializer):
        serializer.instance = services.update_listing(
            listing=serializer.instance,
            user=self.request.user,
            data=serializer.validated_data,
            request=self.request,
        )


class _ListingActionView(_ListingBase, APIView):
    http_method_names = ["post", "options"]
    permission_map = {"POST": roles.LISTING_MANAGE}
    service = None

    @extend_schema(request=None, responses=ListingSerializer)
    def post(self, request, org_id, pk):
        listing = get_object_or_404(self.get_queryset(), pk=pk)
        listing = self.service(listing=listing, user=request.user, request=request)
        return Response(ListingSerializer(listing).data, status=status.HTTP_200_OK)


class ListingPublishView(_ListingActionView):
    service = staticmethod(services.publish_listing)


class ListingUnpublishView(_ListingActionView):
    service = staticmethod(services.unpublish_listing)


class ListingArchiveView(_ListingActionView):
    service = staticmethod(services.archive_listing)
    