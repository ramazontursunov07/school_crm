from django.db import transaction
from django.utils import timezone
from rest_framework.exceptions import APIException, ValidationError

from apps.audit.services import log_action

from .models import Listing, ListingStatus

REQUIRED_FOR_PUBLISH = {
    "description": "Tavsif",
    "phone": "Telefon",
    "region": "Hudud",
}


class ListingBlocked(APIException):
    status_code = 409

    def __init__(self, note=""):
        message = "E'lon moderator tomonidan bloklangan."
        if note:
            message += f" Sabab: {note}"
        super().__init__(detail=message, code="listing_blocked")


def _locked(listing_id, organization):
    """E'lonni qulflab oladi. Bloklangan e'lon bilan hech narsa qilib bo'lmaydi."""
    listing = Listing.objects.select_for_update().get(
        pk=listing_id, organization=organization
    )
    if listing.status == ListingStatus.BLOCKED:
        raise ListingBlocked(listing.moderation_note)
    return listing


@transaction.atomic
def create_listing(*, organization, user, data, request=None):
    listing = Listing.objects.create(
        organization=organization, created_by=user, **data
    )
    log_action(
        action="listing.created",
        organization=organization,
        actor=user,
        target=listing,
        request=request,
    )
    return listing


@transaction.atomic
def update_listing(*, listing, user, data, request=None):
    listing = _locked(listing.pk, listing.organization)
    if listing.status == ListingStatus.ARCHIVED:
        raise ValidationError(
            {"detail": "Arxivlangan e'lonni tahrirlab bo'lmaydi."}, code="archived"
        )
    changes = {
        k: {"old": str(getattr(listing, k)), "new": str(v)}
        for k, v in data.items()
        if getattr(listing, k) != v
    }
    for key, value in data.items():
        setattr(listing, key, value)
    if listing.status == ListingStatus.PUBLISHED:
        _ensure_publishable(listing)
    listing.save()
    if changes:
        log_action(
            action="listing.updated",
            organization=listing.organization,
            actor=user,
            target=listing,
            metadata={"changes": changes},
            request=request,
        )
    return listing


def _ensure_publishable(listing):
    missing = {
        field: f"{label} nashr uchun majburiy."
        for field, label in REQUIRED_FOR_PUBLISH.items()
        if not getattr(listing, field)
    }
    if missing:
        raise ValidationError(missing, code="not_publishable")


@transaction.atomic
def publish_listing(*, listing, user, request=None):
    listing = _locked(listing.pk, listing.organization)
    if listing.status == ListingStatus.ARCHIVED:
        raise ValidationError(
            {"detail": "Arxivlangan e'lonni nashr qilib bo'lmaydi."}, code="archived"
        )
    if listing.status == ListingStatus.PUBLISHED:
        return listing
    _ensure_publishable(listing)
    listing.status = ListingStatus.PUBLISHED
    listing.published_at = timezone.now()
    listing.save(update_fields=["status", "published_at", "updated_at"])
    log_action(
        action="listing.published",
        organization=listing.organization,
        actor=user,
        target=listing,
        request=request,
    )
    return listing


@transaction.atomic
def unpublish_listing(*, listing, user, request=None):
    """Nashrdan olish: qoralamaga qaytadi."""
    listing = _locked(listing.pk, listing.organization)
    if listing.status != ListingStatus.PUBLISHED:
        return listing
    listing.status = ListingStatus.DRAFT
    listing.save(update_fields=["status", "updated_at"])
    log_action(
        action="listing.unpublished",
        organization=listing.organization,
        actor=user,
        target=listing,
        request=request,
    )
    return listing


@transaction.atomic
def archive_listing(*, listing, user, request=None):
    listing = _locked(listing.pk, listing.organization)
    if listing.status == ListingStatus.ARCHIVED:
        return listing
    listing.status = ListingStatus.ARCHIVED
    listing.save(update_fields=["status", "updated_at"])
    log_action(
        action="listing.archived",
        organization=listing.organization,
        actor=user,
        target=listing,
        request=request,
    )
    return listing
