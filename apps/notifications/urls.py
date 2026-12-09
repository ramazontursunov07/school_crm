from django.urls import path

from . import views

O = "organizations/<int:org_id>/"

urlpatterns = [
    path(O + "notifications/", views.NotificationListView.as_view(), name="notification-list"),
    path(O + "notifications/unread-count/", views.UnreadCountView.as_view(), name="notification-unread-count"),
    path(O + "notifications/read-all/", views.MarkAllReadView.as_view(), name="notification-read-all"),
    path(O + "notifications/<int:pk>/read/", views.MarkReadView.as_view(), name="notification-read"),
]
