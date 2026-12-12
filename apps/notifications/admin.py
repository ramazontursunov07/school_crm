from django.contrib import admin

from .models import Notification, OutboxMessage


@admin.register(Notification)
class NotificationAdmin(admin.ModelAdmin):
    list_display = ("id", "organization", "user", "kind", "is_read", "created_at")
    list_filter = ("kind", "is_read")
    search_fields = ("title", "user__username", "organization__name")


@admin.register(OutboxMessage)
class OutboxMessageAdmin(admin.ModelAdmin):
    list_display = ("id", "channel", "kind", "status", "attempts", "next_attempt_at", "created_at")
    list_filter = ("channel", "status", "kind")
    # Matn va manzil adminda ko'rsatilmaydi (shaxsiy ma'lumot).
    exclude = ("body", "recipient", "subject")
    readonly_fields = ("organization", "user", "channel", "kind", "dedupe_key", "status", "attempts",
                       "next_attempt_at", "last_error", "created_at", "sent_at")
    