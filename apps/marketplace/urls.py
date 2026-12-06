from django.urls import path

from . import ads, applications, catalog, moderation, reviews, saved, views

urlpatterns = [
    path("catalog/placements/", ads.PlacementListView.as_view(), name="placement-list"),
    path("catalog/placements/<slug:code>/listings/", ads.PlacementListingsView.as_view(), name="placement-listings"),
    path("organizations/<int:org_id>/promotions/", ads.PromotionListCreateView.as_view(), name="promotion-list"),
    path("organizations/<int:org_id>/promotions/<int:pk>/", ads.PromotionDetailView.as_view(), name="promotion-detail"),
    path("organizations/<int:org_id>/promotions/<int:pk>/cancel/", ads.PromotionCancelView.as_view(), name="promotion-cancel"),
    path("marketplace/webhooks/<slug:provider>/", ads.AdsWebhookView.as_view(), name="ads-webhook"),
    path("catalog/listings/", catalog.CatalogListView.as_view(), name="catalog-list"),
    path("catalog/listings/<slug:slug>/", catalog.CatalogDetailView.as_view(), name="catalog-detail"),
    path("catalog/listings/<slug:slug>/reviews/", reviews.ReviewListView.as_view(), name="review-list"),
    path("catalog/listings/<slug:slug>/my-review/", reviews.MyReviewView.as_view(), name="review-mine"),
    path("catalog/listings/<slug:slug>/save/", saved.SaveListingView.as_view(), name="saved-toggle"),
    path("me/saved-listings/", saved.SavedListingListView.as_view(), name="saved-list"),
    path("catalog/listings/<slug:slug>/applications/", applications.ApplicationCreateView.as_view(), name="application-create"),
    path("me/applications/", applications.MyApplicationListView.as_view(), name="application-mine"),
    path("me/applications/<int:pk>/withdraw/", applications.MyApplicationWithdrawView.as_view(), name="application-withdraw"),
    path("organizations/<int:org_id>/applications/", applications.OrgApplicationListView.as_view(), name="application-list"),
    path("organizations/<int:org_id>/applications/<int:pk>/", applications.OrgApplicationDetailView.as_view(), name="application-detail"),
    path("organizations/<int:org_id>/applications/<int:pk>/status/", applications.OrgApplicationStatusView.as_view(), name="application-status"),
    path("catalog/listings/<slug:slug>/report/", moderation.ListingReportView.as_view(), name="report-listing"),
    path("catalog/listings/<slug:slug>/reviews/<int:review_id>/report/", moderation.ReviewReportView.as_view(), name="report-review"),
    path("me/reports/", moderation.MyReportListView.as_view(), name="report-mine"),
    path("catalog/options/", catalog.CatalogOptionsView.as_view(), name="catalog-options"),
    path("organizations/<int:org_id>/listings/", views.ListingListCreateView.as_view(), name="listing-list"),
    path("organizations/<int:org_id>/listings/<int:pk>/", views.ListingDetailView.as_view(), name="listing-detail"),
    path("organizations/<int:org_id>/listings/<int:pk>/publish/", views.ListingPublishView.as_view(), name="listing-publish"),
    path("organizations/<int:org_id>/listings/<int:pk>/unpublish/", views.ListingUnpublishView.as_view(), name="listing-unpublish"),
    path("organizations/<int:org_id>/listings/<int:pk>/archive/", views.ListingArchiveView.as_view(), name="listing-archive"),
]
