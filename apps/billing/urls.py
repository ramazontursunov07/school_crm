from django.urls import path

from . import views

urlpatterns = [
    path("billing/plans/", views.PlanListView.as_view(), name="plan-list"),
    path("billing/plans/<slug:code>/", views.PlanDetailView.as_view(), name="plan-detail"),
    path(
        "organizations/<int:org_id>/subscription/",
        views.SubscriptionView.as_view(),
        name="subscription-detail",
    ),
    path(
        "organizations/<int:org_id>/subscription/trial/",
        views.StartTrialView.as_view(),
        name="subscription-trial",
    ),
    path("organizations/<int:org_id>/subscription/renew/", views.RenewView.as_view(), name="subscription-renew"),
    path("organizations/<int:org_id>/subscription/cancel/", views.CancelView.as_view(), name="subscription-cancel"),
    path("organizations/<int:org_id>/subscription/resume/", views.ResumeView.as_view(), name="subscription-resume"),
    path("organizations/<int:org_id>/invoices/", views.InvoiceListCreateView.as_view(), name="invoice-list"),
    path("organizations/<int:org_id>/invoices/<int:pk>/", views.InvoiceDetailView.as_view(), name="invoice-detail"),
    path("organizations/<int:org_id>/invoices/<int:pk>/void/", views.InvoiceVoidView.as_view(), name="invoice-void"),
    path("organizations/<int:org_id>/payments/", views.PaymentListView.as_view(), name="payment-list"),
    path("billing/webhooks/<slug:provider>/", views.PaymentWebhookView.as_view(), name="payment-webhook"),
    path(
        "organizations/<int:org_id>/subscription/checkout/",
        views.CheckoutView.as_view(),
        name="subscription-checkout",
    ),
]
