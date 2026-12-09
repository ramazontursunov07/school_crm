"""Bildirishnoma yaratish. Asosiy amalni hech qachon buzmaydi: xatolik bo'lsa jurnalga yoziladi."""

import logging

from django.db import transaction
from django.utils import timezone

from apps.organizations.models import Membership

from .models import Notification

logger = logging.getLogger(__name__)


def notify(*, organization, users, kind, title, body="", target=None):
    """`users` — foydalanuvchi obyektlari yoki id'lar. Qaytaradi: yaratilgan bildirishnomalar soni."""
    ids = {getattr(u, "pk", u) for u in users}
    if not ids:
        return 0
    # Faqat shu tashkilotning faol a'zolariga.
    ids = set(
        Membership.objects.filter(organization=organization, user_id__in=ids, is_active=True)
        .values_list("user_id", flat=True)
    )
    if not ids:
        return 0
    target_type = target_id = None
    if target is not None:
        target_type, target_id = f"{target._meta.app_label}.{target._meta.model_name}", target.pk
    rows = [
        Notification(organization=organization, user_id=uid, kind=kind, title=title[:200], body=body[:500],
                     target_type=target_type or "", target_id=target_id)
        for uid in sorted(ids)
    ]
    Notification.objects.bulk_create(rows)
    return len(rows)


def notify_roles(*, organization, roles, exclude=None, **kwargs):
    ids = Membership.objects.filter(organization=organization, role__in=roles, is_active=True).values_list(
        "user_id", flat=True)
    skip = getattr(exclude, "pk", exclude)
    return notify(organization=organization, users=[i for i in ids if i != skip], **kwargs)


def safe_notify(func, **kwargs):
    """Bildirishnoma xatosi asosiy amalni (to'lov, ariza, ...) bekor qilmasligi uchun."""
    try:
        with transaction.atomic():
            return func(**kwargs)
    except Exception:  # noqa: BLE001
        logger.exception("Bildirishnoma yuborilmadi: %s", kwargs.get("kind"))
        return 0


def mark_read(queryset):
    return queryset.filter(is_read=False).update(is_read=True, read_at=timezone.now())
