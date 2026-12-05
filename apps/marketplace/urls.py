from django.urls import path

from . import views

urlpatterns = [
    path("organizations/<int:org_id>/listings/", views.ListingListCreateView.as_view(), name="listing-list"),
    path("organizations/<int:org_id>/listings/<int:pk>/", views.ListingDetailView.as_view(), name="listing-detail"),
    path("organizations/<int:org_id>/listings/<int:pk>/publish/", views.ListingPublishView.as_view(), name="listing-publish"),
    path("organizations/<int:org_id>/listings/<int:pk>/unpublish/", views.ListingUnpublishView.as_view(), name="listing-unpublish"),
    path("organizations/<int:org_id>/listings/<int:pk>/archive/", views.ListingArchiveView.as_view(), name="listing-archive"),
]
