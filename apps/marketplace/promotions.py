"""Pullik e'lonlar (reklama): buyurtma, hisob, to'lov, faollashtirish.

CRM obunasidan butunlay alohida: `apps.billing` jadvallariga tegilmaydi.
Joylar oshib ketmasligi uchun reklama joyi qatori qulflanadi.
"""

from datetime import timedelta
from decimal import Decimal

from django.db import IntegrityError, transaction
from django.db.models import Q
from django.utils import timezone
from rest_framework.exceptions import APIException, NotFound, ValidationError

from apps.audit.services import log_action

from .models import (
    AdPlacement,
    Listing,
    ListingStatus,
    Promotion,
    PromotionInvoice,
    PromotionPayment,
    PromotionStatus,
)

RESERVATION_HOURS = 24


class PromotionConflict(APIException):
    status_code = 409

    def __init__(self, code, detail):
        super().__init__(detail=detail, code=code)


class PromotionPaymentError(APIException):
    status_code = 409
    default_code = "payment_rejected"


def live_promotions(now=None):
    """Hozir ko'rinib turgan (to'langan va muddati tugamagan) buyurtmalar."""
    now = now or timezone.now()
    return Promotion.objects.filter(status=PromotionStatus.ACTIVE, ends_at__gt=now)


def occupied_slots(placement, now=None, exclude_pk=None):
    now = now or timezone.now()
    qs = Promotion.objects.filter(placement=placement).filter(
        Q(status=PromotionStatus.ACTIVE, ends_at__gt=now)
        | Q(status=PromotionStatus.PENDING, reserved_until__gt=now)
    )
    if exclude_pk:
        qs = qs.exclude(pk=exclude_pk)
    return qs.count()


def free_slots(placement, now=None):
    return max(placement.max_slots - occupied_slots(placement, now), 0)


@transaction.atomic
def create_promotion(*, organization, user, listing_id, placement_code, days, request=None):
    now = timezone.now()
    placement = AdPlacement.objects.select_for_update().filter(code=placement_code).first()
    if placement is None or not placement.is_active:
        raise NotFound("Reklama joyi topilmadi.")
    listing = Listing.objects.filter(pk=listing_id, organization=organization).first()
    if listing is None:
        raise ValidationError({"listing": "E'lon topilmadi."})
    if listing.status != ListingStatus.PUBLISHED:
        raise ValidationError({"listing": "Faqat nashr etilgan e'lonni reklama qilish mumkin."})
    if not 1 <= days <= placement.max_days:
        raise ValidationError({"days": f"Kunlar 1 dan {placement.max_days} gacha bo'lishi kerak."})

    # Eskirgan to'lov kutish qatorlari joyni band qilib turmasligi uchun ularni bo'shatamiz
    # (hisob ochiq qoladi: keyin pul kelsa, joy bo'sh bo'lsa faollashadi).
    existing = (
        Promotion.objects.select_for_update()
        .filter(listing=listing, placement=placement, status__in=["pending", "active"])
        .first()
    )
    if existing is not None:
        stale = (
            existing.status == PromotionStatus.PENDING
            and existing.reserved_until is not None
            and existing.reserved_until <= now
        ) or (existing.status == PromotionStatus.ACTIVE and existing.ends_at <= now)
        if not stale:
            raise PromotionConflict(
                "promotion_exists", "Bu e'lon uchun shu joyda buyurtma allaqachon bor."
            )
        _close(existing, now=now)

    if occupied_slots(placement, now) >= placement.max_slots:
        raise PromotionConflict("placement_full", "Bu reklama joyida bo'sh o'rin yo'q.")

    promotion = Promotion.objects.create(
        listing=listing, organization=organization, placement=placement, days=days,
        reserved_until=now + timedelta(hours=RESERVATION_HOURS), created_by=user,
    )
    invoice = PromotionInvoice.objects.create(
        promotion=promotion,
        amount=(placement.price_per_day * Decimal(days)).quantize(Decimal("0.01")),
        currency=placement.currency,
    )
    log_action(
        action="promotion.created", organization=organization, actor=user, target=promotion,
        metadata={"placement": placement.code, "days": days, "invoice": invoice.number,
                  "amount": str(invoice.amount)},
        request=request,
    )
    return promotion


def _close(promotion, *, now):
    """Muddati o'tgan buyurtmani yopadi (yangi buyurtma uchun joy ochiladi)."""
    if promotion.status == PromotionStatus.PENDING:
        promotion.status = PromotionStatus.CANCELLED
        promotion.save(update_fields=["status", "updated_at"])
        PromotionInvoice.objects.filter(
            promotion=promotion, status=PromotionInvoice.Status.OPEN
        ).update(status=PromotionInvoice.Status.VOID)
    else:  # ACTIVE, muddati tugagan
        promotion.status = PromotionStatus.EXPIRED
        promotion.save(update_fields=["status", "updated_at"])


@transaction.atomic
def cancel_promotion(*, organization, promotion_id, user, request=None):
    promotion = (
        Promotion.objects.select_for_update()
        .filter(pk=promotion_id, organization=organization)
        .first()
    )
    if promotion is None:
        raise NotFound("Buyurtma topilmadi.")
    if promotion.status != PromotionStatus.PENDING:
        raise PromotionConflict(
            "cannot_cancel", "Faqat to'lov kutilayotgan buyurtmani bekor qilish mumkin."
        )
    promotion.status = PromotionStatus.CANCELLED
    promotion.save(update_fields=["status", "updated_at"])
    PromotionInvoice.objects.filter(
        promotion=promotion, status=PromotionInvoice.Status.OPEN
    ).update(status=PromotionInvoice.Status.VOID)
    log_action(
        action="promotion.cancelled", organization=organization, actor=user,
        target=promotion, request=request,
    )
    return promotion


def normalize_external_id(provider, external_id):
    value = " ".join(str(external_id).split())
    return value.upper() if provider == PromotionPayment.MANUAL else value


def record_payment(
    *, invoice, amount, currency, method, external_id, provider=PromotionPayment.MANUAL,
    paid_at=None, note="", recorded_by=None, request=None,
):
    """To'lovni qayd etadi va reklamani faollashtiradi. `(to'lov, yangimi)`.

    Faqat pul haqiqatan kelganidan keyin chaqiriladi: qo'lda faqat platforma
    administratori, onlayn esa imzosi tekshirilgan xabar bo'yicha."""
    external_id = normalize_external_id(provider, external_id)
    if not external_id:
        raise PromotionPaymentError("Tranzaksiya raqami bo'sh bo'lishi mumkin emas.")
    with transaction.atomic():
        promotion = Promotion.objects.select_related("placement").get(pk=invoice.promotion_id)
        # Qulf tartibi: reklama joyi -> buyurtma -> hisob (yaratishdagi bilan bir xil).
        AdPlacement.objects.select_for_update().get(pk=promotion.placement_id)
        promotion = Promotion.objects.select_for_update().select_related("placement").get(pk=promotion.pk)
        invoice = PromotionInvoice.objects.select_for_update().get(pk=invoice.pk)

        existing = PromotionPayment.objects.filter(provider=provider, external_id=external_id).first()
        if existing is not None:
            if (existing.invoice_id, existing.amount, existing.currency) == (invoice.pk, amount, currency):
                return existing, False
            raise PromotionPaymentError("Bu tranzaksiya raqami boshqa to'lovda ishlatilgan.")
        if invoice.status == PromotionInvoice.Status.PAID:
            raise PromotionPaymentError("Bu hisob allaqachon to'langan.")
        if invoice.status == PromotionInvoice.Status.VOID:
            raise PromotionPaymentError("Bu hisob bekor qilingan.")
        if (amount, currency) != (invoice.amount, invoice.currency):
            raise PromotionPaymentError(f"Summa mos emas: kutilgan {invoice.amount} {invoice.currency}.")

        now = timezone.now()
        try:
            with transaction.atomic():
                payment = PromotionPayment.objects.create(
                    invoice=invoice, amount=amount, currency=currency, method=method,
                    provider=provider, external_id=external_id, note=note,
                    paid_at=paid_at or now, recorded_by=recorded_by,
                )
        except IntegrityError:
            raise PromotionPaymentError("Bu tranzaksiya raqami boshqa to'lovda ishlatilgan.")
        invoice.status = PromotionInvoice.Status.PAID
        invoice.paid_at = payment.paid_at
        invoice.save(update_fields=["status", "paid_at"])

        # Joy: o'z bandi hisobga olinmaydi.
        if occupied_slots(promotion.placement, now, exclude_pk=promotion.pk) >= promotion.placement.max_slots:
            promotion.status = PromotionStatus.REFUND_REQUIRED
            promotion.save(update_fields=["status", "updated_at"])
            outcome = "refund_required"
        else:
            promotion.status = PromotionStatus.ACTIVE
            promotion.starts_at = now
            promotion.ends_at = now + timedelta(days=promotion.days)
            promotion.reserved_until = None
            promotion.save(update_fields=["status", "starts_at", "ends_at", "reserved_until", "updated_at"])
            outcome = "active"
        log_action(
            action="promotion.payment_recorded", organization=promotion.organization,
            actor=recorded_by, target=payment,
            metadata={"invoice": invoice.number, "amount": str(amount), "currency": currency,
                      "provider": provider, "external_id": external_id, "outcome": outcome},
            request=request,
        )
        return payment, True
    