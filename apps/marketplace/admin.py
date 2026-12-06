from django import forms
from django.contrib import admin, messages

from apps.audit.services import log_action

from . import moderation
from .models import Application, Listing, ListingStatus, Report, ReportStatus, Review


@admin.register(Listing)
class ListingAdmin(admin.ModelAdmin):
    list_display = ("title", "kind", "organization", "region", "status", "created_at")
    list_filter = ("status", "kind", "region")
    search_fields = ("title", "organization__name")
    # Holatni faqat egasi (API) yoki moderatsiya (shikoyat, blokdan chiqarish) o'zgartiradi.
    readonly_fields = ("slug", "status", "moderation_note", "published_at", "created_at", "updated_at")
    actions = ["unblock_listings"]

    @admin.action(description="Tanlangan bloklangan e'lonlarni blokdan chiqarish")
    def unblock_listings(self, request, queryset):
        count = 0
        for listing in queryset.filter(status=ListingStatus.BLOCKED):
            moderation.unblock_listing(listing=listing, actor=request.user, request=request)
            count += 1
        self.message_user(request, f"Blokdan chiqarildi: {count} ta (qoralamaga qaytdi).", messages.SUCCESS)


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


class ReportModerationForm(forms.ModelForm):
    class Meta:
        model = Report
        fields = ["status", "resolution_note"]

    def clean(self):
        data = super().clean()
        if data.get("status") == ReportStatus.ACTION_TAKEN and not (data.get("resolution_note") or "").strip():
            self.add_error(
                "resolution_note",
                "Chora ko'rilganda izoh yozish shart: e'lon egasi sababni shu izohdan ko'radi.",
            )
        return data


@admin.register(Report)
class ReportAdmin(admin.ModelAdmin):
    """Moderator shikoyatni ko'rib chiqadi.

    Holat «Chora ko'rildi» bo'lsa, e'lon bloklanadi (yoki sharh yashiriladi); «Asossiz» bo'lsa
    hech narsa o'zgarmaydi. Ko'rib chiqilgan shikoyat qayta o'zgartirilmaydi.
    """

    form = ReportModerationForm
    list_display = ("id", "target", "reason", "status", "reporter", "created_at")
    list_filter = ("status", "reason")
    search_fields = ("listing__title", "review__listing__title", "details")
    fields = (
        "target", "reporter", "reason", "details", "status", "resolution_note",
        "resolved_by", "resolved_at", "created_at",
    )
    actions = ["dismiss_reports"]

    @admin.display(description="Nima haqida")
    def target(self, report):
        if report.listing_id:
            return f"E'lon: {report.listing.title}"
        return f"Sharh #{report.review_id}: {report.review.text[:80]}"

    def get_queryset(self, request):
        return super().get_queryset(request).select_related("listing", "review", "reporter")

    def get_readonly_fields(self, request, obj=None):
        base = ("target", "reporter", "reason", "details", "resolved_by", "resolved_at", "created_at")
        if obj is not None and obj.status != ReportStatus.OPEN:
            return base + ("status", "resolution_note")
        return base

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

    def save_model(self, request, obj, form, change):
        before = Report.objects.get(pk=obj.pk)
        if before.status == ReportStatus.OPEN and obj.status != ReportStatus.OPEN:
            try:
                moderation.resolve_report(
                    report=before,
                    action_taken=obj.status == ReportStatus.ACTION_TAKEN,
                    note=obj.resolution_note,
                    actor=request.user,
                    request=request,
                )
            except ValueError as error:  # boshqa moderator shu paytda yopib qo'ygan
                self.message_user(request, str(error), messages.ERROR)
        elif before.status == ReportStatus.OPEN:
            obj.save(update_fields=["resolution_note", "updated_at"])

    @admin.action(description="Tanlangan shikoyatlarni asossiz deb yopish")
    def dismiss_reports(self, request, queryset):
        count = 0
        for report in queryset.filter(status=ReportStatus.OPEN):
            moderation.resolve_report(
                report=report, action_taken=False, note="", actor=request.user, request=request
            )
            count += 1
        self.message_user(request, f"Asossiz deb yopildi: {count} ta.", messages.SUCCESS)
