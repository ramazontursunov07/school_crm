from django.urls import path

from . import catalog, reviews, saved, views

urlpatterns = [
    path("catalog/listings/", catalog.CatalogListView.as_view(), name="catalog-list"),
    path("catalog/listings/<slug:slug>/", catalog.CatalogDetailView.as_view(), name="catalog-detail"),
    path("catalog/listings/<slug:slug>/reviews/", reviews.ReviewListView.as_view(), name="review-list"),
    path("catalog/listings/<slug:slug>/my-review/", reviews.MyReviewView.as_view(), name="review-mine"),
    path("catalog/listings/<slug:slug>/save/", saved.SaveListingView.as_view(), name="saved-toggle"),
    path("me/saved-listings/", saved.SavedListingListView.as_view(), name="saved-list"),
    path("catalog/options/", catalog.CatalogOptionsView.as_view(), name="catalog-options"),
    path("organizations/<int:org_id>/listings/", views.ListingListCreateView.as_view(), name="listing-list"),
    path("organizations/<int:org_id>/listings/<int:pk>/", views.ListingDetailView.as_view(), name="listing-detail"),
    path("organizations/<int:org_id>/listings/<int:pk>/publish/", views.ListingPublishView.as_view(), name="listing-publish"),
    path("organizations/<int:org_id>/listings/<int:pk>/unpublish/", views.ListingUnpublishView.as_view(), name="listing-unpublish"),
    path("organizations/<int:org_id>/listings/<int:pk>/archive/", views.ListingArchiveView.as_view(), name="listing-archive"),
]
