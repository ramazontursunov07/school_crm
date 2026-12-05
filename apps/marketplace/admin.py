from django.contrib import admin

from apps.audit.services import log_action

from .models import Application, Listing, Review


@admin.register(Listing)
class ListingAdmin(admin.ModelAdmin):
    list_display = ("title", "kind", "organization", "region", "status", "created_at")
    list_filter = ("status", "kind", "region")
    search_fields = ("title", "organization__name")
    readonly_fields = ("slug", "published_at", "created_at", "updated_at")


@admin.register(Review)
class ReviewAdmin(admin.ModelAdmin):
    """Moderatsiya: faqat holatni (ko'rinadi / yashirilgan) o'zgartirish mumkin.
    Sharh matnini admin o'zgartira olmaydi."""

    list_display = ("listing", "rating", "status", "author", "created_at")
    list_filter = ("status", "rating")
    search_fields = ("listing__title", "text")
    raw_id_fields = ("listing", "author")
    readonly_fields = ("listing", "author", "rating", "text", "created_at", "updated_at")
    fields = ("listing", "author", "rating", "text", "status", "created_at", "updated_at")

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

    def save_model(self, request, obj, form, change):
        old = Review.objects.get(pk=obj.pk).status if change else None
        super().save_model(request, obj, form, change)
        if change and old != obj.status:
            log_action(
                action="review.moderated",
                organization=obj.listing.organization,
                actor=request.user,
                target=obj,
                metadata={"from": old, "to": obj.status},
                request=request,
            )


@admin.register(Application)
class ApplicationAdmin(admin.ModelAdmin):
    """Faqat ko'rish: arizalarni tashkilot API orqali ko'rib chiqadi."""

    list_display = ("listing", "organization", "name", "status", "created_at")
    list_filter = ("status",)
    search_fields = ("listing__title", "organization__name", "name")

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
