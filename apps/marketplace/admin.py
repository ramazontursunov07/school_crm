from django.contrib import admin

from .models import Listing


@admin.register(Listing)
class ListingAdmin(admin.ModelAdmin):
    list_display = ("title", "kind", "organization", "region", "status", "created_at")
    list_filter = ("status", "kind", "region")
    search_fields = ("title", "organization__name")
    readonly_fields = ("slug", "published_at", "created_at", "updated_at")
    