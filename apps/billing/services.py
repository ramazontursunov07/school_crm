"""Sinov va obuna qoidalari.

Sinov:
- Tashkilot sinovdan umri davomida bir marta foydalanadi (bazada ham cheklangan).
- Bitta foydalanuvchi cheklangan miqdorda sinov boshlay oladi: ko'p tashkilot
  ochib, sinovni qayta-qayta olishga qarshi.
- Sinov muddati serverda hisoblanadi: tarifdagi `trial_days` bo'yicha.

Pullik obuna (oylik / yillik):
- Foydalanuvchi tarif va davrni tanlaydi (`checkout`): narx shu paytda tarifdan
  nusxalanadi va obuna `pending` bo'lib to'lovni kutadi.
- Obunani faqat `activate_subscription` faollashtiradi. U to'lov tasdiqlanganda
  (4-qadam) chaqiriladi; foydalanuvchi uchun bunday API yo'q. Takroriy chaqiruv
  zararsiz (to'lov xabari ikki marta kelishi mumkin).
"""

import calendar
from datetime import timedelta

from django.db import IntegrityError, transaction
from django.utils import timezone
from rest_framework.exceptions import APIException, NotFound, ValidationError

from apps.audit.services import log_action
from apps.organizations.models import Organization

import secrets

from .models import Plan, Subscription, SubscriptionInvoice, SubscriptionPayment

MAX_TRIALS_PER_USER = 3
INVOICE_LIFETIME = timedelta(days=7)
MAX_EXTENSION_DAYS = 365

Status = Subscription.Status
Interval = Subscription.Interval


class BillingConflict(APIException):
    """Amalni hozir bajarib bo'lmaydi (holat to'qnashuvi). Kod xatoning turini bildiradi."""

    status_code = 409

    def __init__(self, code, detail):
        super().__init__(detail=detail, code=code)


TrialConflict = BillingConflict  # eski nom


def add_months(moment, months):
    """Oy qo'shadi; kun oy oxiridan oshsa, oy oxiriga tushadi (31-yanvar + 1 oy = 28/29-fevral)."""
    total = moment.month - 1 + months
    year = moment.year + total // 12
    month = total % 12 + 1
    day = min(moment.day, calendar.monthrange(year, month)[1])
    return moment.replace(year=year, month=month, day=day)


def period_end(start, interval):
    return add_months(start, 1 if interval == Interval.MONTHLY else 12)


def _subscriptions(organization):
    return organization.subscriptions.select_related("plan")


def entitlement(organization, now=None):
    """Hozir imkoniyat berayotgan obuna (faol sinov yoki to'langan davr), yo'q bo'lsa None."""
    now = now or timezone.now()
    for subscription in _subscriptions(organization).filter(
        status__in=[Status.TRIALING, Status.ACTIVE]
    ):
        if subscription.is_usable(now):
            return subscription
    return None


def pending_checkout(organization):
    return _subscriptions(organization).filter(status=Status.PENDING).first()


def current_subscription(organization, now=None):
    """Imkoniyat berayotgan obuna; bo'lmasa oxirgi (tugagan) obuna; to'lov kutayotgan tanlov hisobga olinmaydi."""
    return entitlement(organization, now) or _subscriptions(organization).exclude(
        status=Status.PENDING
    ).first()


def _trials_started_by(user):
    return Subscription.objects.filter(
        trial_started_by=user, trial_started_at__isnull=False
    ).count()


def trial_available(organization, user):
    """Foydalanuvchi shu tashkilot uchun sinov boshlay oladimi (tarif tanlashdan oldingi holat)."""
    return (
        not organization.subscriptions.exclude(status=Status.PENDING).exists()
        and _trials_started_by(user) < MAX_TRIALS_PER_USER
    )


def _sellable_plan(organization, code):
    plan = Plan.objects.filter(code=code, is_active=True, is_public=True).first()
    if plan is None:
        raise ValidationError({"plan": ["Tarif topilmadi."]})
    if plan.audience not in (Plan.Audience.ANY, organization.type):
        raise ValidationError({"plan": ["Bu tarif sizning tashkilot turiga mos emas."]})
    return plan


def _trial_plan(organization, code):
    plan = _sellable_plan(organization, code)
    if plan.trial_days <= 0:
        raise ValidationError({"plan": ["Bu tarif uchun sinov muddati yo'q."]})
    return plan


def start_trial(*, organization, plan_code, user, request=None):
    plan = _trial_plan(organization, plan_code)
    now = timezone.now()
    try:
        with transaction.atomic():
            # Tashkilot qatorini qulflash: parallel so'rovlar ikkita sinov ochmasin.
            Organization.objects.select_for_update().get(pk=organization.pk)

            # To'lov kutayotgan tanlov sinovga to'sqinlik qilmaydi.
            past = list(organization.subscriptions.exclude(status=Status.PENDING))
            if past:
                running = next((s for s in past if s.is_usable(now)), None)
                if running is not None and running.is_trial:
                    raise BillingConflict(
                        "trial_active", "Tashkilotda sinov muddati allaqachon boshlangan."
                    )
                if running is not None:
                    raise BillingConflict(
                        "subscription_active", "Tashkilotda faol obuna bor."
                    )
                if any(s.is_trial for s in past):
                    raise BillingConflict(
                        "trial_already_used",
                        "Bu tashkilot sinov muddatidan allaqachon foydalangan.",
                    )
                raise BillingConflict(
                    "trial_not_available", "Bu tashkilot uchun sinov mavjud emas."
                )
            if _trials_started_by(user) >= MAX_TRIALS_PER_USER:
                raise BillingConflict(
                    "trial_limit_reached",
                    "Siz boshlashingiz mumkin bo'lgan sinovlar soni tugagan.",
                )

            subscription = Subscription.objects.create(
                organization=organization,
                plan=plan,
                status=Subscription.Status.TRIALING,
                trial_started_at=now,
                trial_ends_at=now + timedelta(days=plan.trial_days),
                trial_started_by=user,
            )
    except IntegrityError:
        # Baza cheklovi parallel so'rovni ushlab qoldi.
        raise BillingConflict(
            "trial_already_used", "Bu tashkilot sinov muddatidan allaqachon foydalangan."
        )

    log_action(
        action="billing.trial_started",
        organization=organization,
        actor=user,
        target=subscription,
        metadata={
            "plan": plan.code,
            "trial_days": plan.trial_days,
            "ends_at": subscription.trial_ends_at.isoformat(),
        },
        request=request,
    )
    return subscription


def expire_due_trials(now=None):
    """Muddati o'tgan sinovlarni `expired` qiladi. Nechtasi yopilganini qaytaradi.

    Muddatdan keyin sinov baribir ishlamaydi (`effective_status`); bu funksiya
    holatni bazada yangilaydi va tarixga yozadi. Vaqti-vaqti bilan ishga
    tushiriladi (`manage.py expire_trials`, 9-bosqichda jadvalga qo'yiladi).
    """
    now = now or timezone.now()
    closed = 0
    due_ids = list(
        Subscription.objects.filter(
            status=Subscription.Status.TRIALING, trial_ends_at__lte=now
        ).values_list("pk", flat=True)
    )
    for pk in due_ids:
        with transaction.atomic():
            subscription = (
                Subscription.objects.select_for_update()
                .select_related("plan")
                .get(pk=pk)
            )
            if subscription.status != Subscription.Status.TRIALING:
                continue  # boshqa jarayon allaqachon yopgan
            subscription.status = Subscription.Status.EXPIRED
            subscription.save(update_fields=["status", "updated_at"])
            log_action(
                action="billing.trial_expired",
                organization=subscription.organization,
                target=subscription,
                metadata={"plan": subscription.plan.code},
            )
            closed += 1
    return closed


def checkout(*, organization, plan_code, interval, user, request=None, renew=False):
    """Tarif va to'lov davrini tanlaydi. (obuna, yangi_yaratildimi) qaytaradi.

    Obuna `pending` bo'ladi va to'lovni kutadi. Narx shu paytda tarifdan
    nusxalanadi. To'lov kutayotgan tanlov bo'lsa, u yangisi bilan almashtiriladi.
    Tarif bepul (narx 0) bo'lsa, to'lov kerak emas: obuna darhol faollashadi.
    """
    plan = _sellable_plan(organization, plan_code)
    price = plan.price_monthly if interval == Interval.MONTHLY else plan.price_yearly
    if price is None:
        raise ValidationError(
            {"interval": ["Bu tarif uchun tanlangan to'lov davri mavjud emas."]}
        )

    now = timezone.now()
    try:
        with transaction.atomic():
            # Tashkilot qatorini qulflash: parallel so'rovlar ikkita tanlov yaratmasin.
            Organization.objects.select_for_update().get(pk=organization.pk)

            open_row = _open_row(organization)
            if open_row is not None and open_row.suspended_at is not None:
                raise BillingConflict(
                    "subscription_suspended", "Obuna cheklangan. Administratorga murojaat qiling."
                )
            running = entitlement(organization, now)
            if running is not None and running.is_paid:
                if not renew:
                    raise BillingConflict("subscription_active", "Tashkilotda faol obuna bor.")
                if running.plan_id != plan.pk:
                    # Aks holda arzon davrga qimmat tarif limitlarini olish mumkin bo'lardi.
                    raise BillingConflict(
                        "plan_change_blocked",
                        "To'langan davr tugamaguncha tarifni almashtirib bo'lmaydi.",
                    )
            elif renew:
                raise BillingConflict("nothing_to_renew", "Uzaytiriladigan pullik obuna yo'q.")

            subscription = pending_checkout(organization)
            created = subscription is None
            if created:
                subscription = Subscription(organization=organization, status=Status.PENDING)
            subscription.plan = plan
            subscription.billing_interval = interval
            subscription.price = price
            subscription.currency = plan.currency
            subscription.save()
            # Tanlov o'zgargan bo'lsa, eski narxdagi ochiq hisob yaroqsiz.
            for stale in SubscriptionInvoice.objects.select_for_update().filter(
                organization=organization, status=SubscriptionInvoice.Status.OPEN
            ):
                if stale.subscription_id != subscription.pk or (
                    stale.amount, stale.currency, stale.billing_interval
                ) != (price, plan.currency, interval):
                    _void(stale, actor=user, reason="checkout_changed", request=request)
    except IntegrityError:
        raise BillingConflict("checkout_conflict", "Tanlovni saqlab bo'lmadi. Qayta urinib ko'ring.")

    log_action(
        action="billing.checkout_created" if created else "billing.checkout_updated",
        organization=organization,
        actor=user,
        target=subscription,
        metadata={
            "plan": plan.code,
            "interval": interval,
            "price": str(price),
            "currency": plan.currency,
        },
        request=request,
    )
    if price == 0:
        subscription = activate_subscription(
            subscription, now=now, actor=user, request=request
        )
    return subscription, created


def activate_subscription(subscription, *, now=None, actor=None, request=None, renew=False):
    """Kutilayotgan obunani faollashtiradi va to'langan davrni boshlaydi.

    Faqat to'lov tasdiqlanganda (yoki bepul tarifda) chaqiriladi. Takroriy
    chaqiruv zararsiz: allaqachon faol obuna o'zgarmaydi. Tashkilotning sinov
    qatori `converted` bo'ladi.
    """
    now = now or timezone.now()
    with transaction.atomic():
        Organization.objects.select_for_update().get(pk=subscription.organization_id)
        current = (
            Subscription.objects.select_for_update()
            .select_related("plan", "organization")
            .get(pk=subscription.pk)
        )
        if current.status == Status.ACTIVE:
            return current  # takroriy to'lov xabari
        if current.status != Status.PENDING:
            raise ValueError("Faqat to'lov kutayotgan obunani faollashtirish mumkin.")

        closed = []
        start = now
        carried_suspension = None
        others = (
            Subscription.objects.select_for_update()
            .filter(
                organization_id=current.organization_id,
                status__in=[Status.TRIALING, Status.ACTIVE],
            )
            .exclude(pk=current.pk)
        )
        for other in others:
            if other.suspended_at is not None:
                carried_suspension = other.suspended_at  # to'lov cheklovni olib tashlamaydi
            if other.status == Status.ACTIVE and other.effective_status(now, ignore_suspension=True) in (
                Status.ACTIVE, Status.GRACE
            ):
                if not renew or other.plan_id != current.plan_id:
                    # To'langan vaqtni jimgina yo'qotmaslik uchun.
                    raise ValueError("Tashkilotda hali tugamagan faol obuna bor.")
                # Uzaytirish: yangi davr eskisi tugagan joydan boshlanadi (kun yo'qolmaydi,
                # imtiyozli muddatda to'lansa ham bepul kun qo'shilmaydi).
                start = other.current_period_end
            other.status = Status.CONVERTED if other.status == Status.TRIALING else Status.EXPIRED
            other.save(update_fields=["status", "updated_at"])
            closed.append(other.pk)

        current.status = Status.ACTIVE
        current.activated_at = now
        current.current_period_start = start
        current.current_period_end = period_end(start, current.billing_interval)
        current.suspended_at = carried_suspension
        current.save(
            update_fields=[
                "suspended_at",
                "status",
                "activated_at",
                "current_period_start",
                "current_period_end",
                "updated_at",
            ]
        )

    log_action(
        action="billing.subscription_activated",
        organization=current.organization,
        actor=actor,
        target=current,
        metadata={
            "plan": current.plan.code,
            "interval": current.billing_interval,
            "price": str(current.price),
            "currency": current.currency,
            "period_end": current.current_period_end.isoformat(),
            "renewal": renew,
            "closed_subscriptions": closed,
        },
        request=request,
    )
    return current


# --- Cheklash: obuna holatiga qarab yozishni to'xtatish va limitlar -----------


class SubscriptionInactive(APIException):
    status_code = 403
    default_code = "subscription_inactive"
    default_detail = (
        "Obuna faol emas: tashkilot faqat ko'rish rejimida. Davom etish uchun obunani to'lang."
    )


class PlanLimitReached(APIException):
    status_code = 403
    default_code = "plan_limit_reached"
    default_detail = "Tarif limiti tugagan."


def _open_row(organization):
    """Sinov yoki faol qator (muddati o'tgan bo'lsa ham)."""
    return (
        _subscriptions(organization)
        .filter(status__in=[Status.TRIALING, Status.ACTIVE])
        .first()
    )


def ensure_can_write(organization):
    """Faol sinov yoki to'langan davr (imtiyozli muddat ham) bo'lmasa, yozish taqiqlanadi.
    O'qish, to'lov va kirishni yopish (xodimni o'chirish) ruxsat etilgan joylarda
    bu funksiya chaqirilmaydi."""
    if entitlement(organization) is None:
        raise SubscriptionInactive()


def ensure_within_limit(organization, *, kind, current):
    """`kind`: "branches" | "staff" | "students". Yana bittasi qo'shilishidan oldin chaqiriladi,
    tranzaksiya ichida: avval tashkilot qatori qulflanadi (parallel so'rovlar limitni
    chetlab o'tmasligi uchun), keyin sanaladi."""
    Organization.objects.select_for_update().get(pk=organization.pk)
    if callable(current):
        # Qulfdan KEYIN hisoblanadi: tayyor son berilsa, uni qulfdan oldin hisoblagan
        # parallel so'rovlar bir xil eski sonni ko'rib, limitni oshirib yuborishi mumkin.
        current = current()
    subscription = entitlement(organization)
    if subscription is None:
        raise SubscriptionInactive()
    limit = subscription.plan.limits[kind]
    if limit is not None and current >= limit:
        label = {"branches": "filial", "staff": "xodim", "students": "o'quvchi"}[kind]
        raise PlanLimitReached(
            f"Tarif limiti tugagan: eng ko'pi {limit} ta {label}. Yuqoriroq tarifga o'ting."
        )


# --- Hisob-faktura va to'lov ----------------------------------------------------


class PaymentError(APIException):
    status_code = 409
    default_code = "payment_rejected"


def _void(invoice, *, actor, reason, request=None):
    invoice.status = SubscriptionInvoice.Status.VOID
    invoice.voided_at = timezone.now()
    invoice.save(update_fields=["status", "voided_at"])
    log_action(
        action="billing.invoice_voided",
        organization=invoice.organization,
        actor=actor,
        target=invoice,
        metadata={"number": invoice.number, "reason": reason},
        request=request,
    )


def create_invoice(*, organization, user, request=None):
    """To'lov kutayotgan tanlov uchun hisob-faktura. `(hisob, yangimi)`.
    Takroriy so'rov o'sha hisobni qaytaradi (ikkinchisi ochilmaydi)."""
    with transaction.atomic():
        Organization.objects.select_for_update().get(pk=organization.pk)
        pending = pending_checkout(organization)
        if pending is None:
            raise BillingConflict("no_pending_checkout", "Avval tarif va davrni tanlang.")
        if not pending.price:
            raise BillingConflict("nothing_to_pay", "Bu tarif uchun to'lov kerak emas.")
        now = timezone.now()
        for existing in SubscriptionInvoice.objects.select_for_update().filter(
            organization=organization, status=SubscriptionInvoice.Status.OPEN
        ):
            if (
                existing.subscription_id == pending.pk
                and existing.expires_at > now
                and (existing.amount, existing.currency) == (pending.price, pending.currency)
            ):
                return existing, False
            _void(existing, actor=user, reason="replaced", request=request)
        invoice = SubscriptionInvoice.objects.create(
            number=f"SUB-{timezone.localdate():%Y%m%d}-{secrets.token_hex(5).upper()}",
            organization=organization,
            subscription=pending,
            plan_name=pending.plan.name,
            billing_interval=pending.billing_interval,
            amount=pending.price,
            currency=pending.currency,
            expires_at=now + INVOICE_LIFETIME,
            created_by=user,
        )
        log_action(
            action="billing.invoice_created",
            organization=organization,
            actor=user,
            target=invoice,
            metadata={"number": invoice.number, "amount": str(invoice.amount), "currency": invoice.currency},
            request=request,
        )
        return invoice, True


def void_invoice(*, organization, invoice_id, actor, request=None):
    with transaction.atomic():
        Organization.objects.select_for_update().get(pk=organization.pk)
        invoice = SubscriptionInvoice.objects.select_for_update().filter(
            pk=invoice_id, organization=organization
        ).first()
        if invoice is None:
            raise NotFound("Hisob topilmadi.")
        if invoice.status != SubscriptionInvoice.Status.OPEN:
            raise BillingConflict("invoice_closed", "Faqat to'lov kutayotgan hisobni bekor qilish mumkin.")
        _void(invoice, actor=actor, reason="manual", request=request)
        return invoice


def normalize_external_id(provider, external_id):
    value = " ".join(str(external_id).split())
    # Qo'lda kiritishda "ab-1" va "AB-1" bitta hujjat. Xizmat ID'lari o'zgartirilmaydi.
    return value.upper() if provider == SubscriptionPayment.MANUAL else value


def record_payment(
    *, invoice, amount, currency, method, external_id,
    provider=SubscriptionPayment.MANUAL, paid_at=None, note="", recorded_by=None, request=None,
):
    """To'lovni qayd etadi va obunani faollashtiradi/uzaytiradi. `(to'lov, yangimi)`.

    Faqat pul HAQIQATAN kelgani tasdiqlangandan keyin chaqiriladi: qo'lda faqat
    platforma administratori, onlayn esa imzosi tekshirilgan xabar bo'yicha.
    Tashkilot API'si uni chaqirmaydi. Bir xil (provider, external_id) qayta kelsa
    va hisob/summa mos bo'lsa, hech narsa o'zgarmaydi: mavjud yozuv qaytadi."""
    external_id = normalize_external_id(provider, external_id)
    if not external_id:
        raise PaymentError("Tranzaksiya raqami bo'sh bo'lishi mumkin emas.")
    with transaction.atomic():
        Organization.objects.select_for_update().get(pk=invoice.organization_id)
        invoice = SubscriptionInvoice.objects.select_for_update().select_related(
            "subscription", "organization"
        ).get(pk=invoice.pk)
        existing = SubscriptionPayment.objects.filter(provider=provider, external_id=external_id).first()
        if existing is not None:
            if (existing.invoice_id, existing.amount, existing.currency) == (invoice.pk, amount, currency):
                return existing, False
            raise PaymentError("Bu tranzaksiya raqami boshqa to'lovda ishlatilgan.")
        if invoice.status == SubscriptionInvoice.Status.PAID:
            raise PaymentError("Bu hisob allaqachon to'langan.")
        if invoice.status == SubscriptionInvoice.Status.VOID:
            raise PaymentError("Bu hisob bekor qilingan.")
        if (amount, currency) != (invoice.amount, invoice.currency):
            raise PaymentError(f"Summa mos emas: kutilgan {invoice.amount} {invoice.currency}.")
        now = timezone.now()
        try:
            with transaction.atomic():
                payment = SubscriptionPayment.objects.create(
                    invoice=invoice, amount=amount, currency=currency, method=method,
                    provider=provider, external_id=external_id, note=note,
                    paid_at=paid_at or now, recorded_by=recorded_by,
                )
        except IntegrityError:
            raise PaymentError("Bu tranzaksiya raqami boshqa to'lovda ishlatilgan.")
        invoice.status = SubscriptionInvoice.Status.PAID
        invoice.paid_at = payment.paid_at
        invoice.save(update_fields=["status", "paid_at"])
        activated = activate_subscription(
            invoice.subscription, now=now, actor=recorded_by, request=request, renew=True
        )
        log_action(
            action="billing.payment_recorded",
            organization=invoice.organization,
            actor=recorded_by,
            target=payment,
            metadata={
                "invoice": invoice.number, "amount": str(amount), "currency": currency,
                "provider": provider, "external_id": external_id,
                "paid_until": activated.current_period_end.isoformat(),
            },
            request=request,
        )
        return payment, True


# --- Bekor qilish, tiklash, cheklash, uzaytirish -------------------------------


def _lock(organization):
    Organization.objects.select_for_update().get(pk=organization.pk)


def cancel_subscription(*, organization, actor, request=None):
    """To'langan davr oxirigacha ishlaydi, imtiyozli muddat berilmaydi. Ochiq hisob bekor."""
    with transaction.atomic():
        _lock(organization)
        row = _open_row(organization)
        if row is None or not row.is_paid or row.effective_status() != Status.ACTIVE:
            raise BillingConflict("nothing_to_cancel", "Bekor qilinadigan faol pullik obuna yo'q.")
        if row.cancelled_at is None:
            row.cancelled_at = timezone.now()
            row.save(update_fields=["cancelled_at", "updated_at"])
            for invoice in SubscriptionInvoice.objects.select_for_update().filter(
                organization=organization, status=SubscriptionInvoice.Status.OPEN
            ):
                _void(invoice, actor=actor, reason="subscription_cancelled", request=request)
            log_action(
                action="billing.subscription_cancelled", organization=organization, actor=actor,
                target=row, metadata={"period_end": row.current_period_end.isoformat()}, request=request,
            )
        return row


def resume_subscription(*, organization, actor, request=None):
    with transaction.atomic():
        _lock(organization)
        row = _open_row(organization)
        if row is None or row.cancelled_at is None or row.effective_status() != Status.ACTIVE:
            raise BillingConflict("nothing_to_resume", "Qayta tiklanadigan bekor qilingan obuna yo'q.")
        row.cancelled_at = None
        row.save(update_fields=["cancelled_at", "updated_at"])
        log_action(action="billing.subscription_resumed", organization=organization, actor=actor,
                   target=row, request=request)
        return row


def set_suspended(*, organization, suspended, actor, request=None):
    """Platforma administratori cheklaydi (faqat ko'rish) yoki cheklovni olib tashlaydi.
    To'lov cheklovni o'zi olib tashlamaydi."""
    with transaction.atomic():
        _lock(organization)
        row = _open_row(organization)
        if row is None:
            raise BillingConflict("no_subscription", "Tashkilotda sinov yoki faol obuna yo'q.")
        if (row.suspended_at is not None) != suspended:
            row.suspended_at = timezone.now() if suspended else None
            row.save(update_fields=["suspended_at", "updated_at"])
            log_action(
                action="billing.subscription_suspended" if suspended else "billing.subscription_unsuspended",
                organization=organization, actor=actor, target=row, request=request,
            )
        return row


def extend_subscription(*, organization, days, actor, request=None):
    """Platforma administratori bepul kun qo'shadi (masalan, kompensatsiya)."""
    if not 1 <= days <= MAX_EXTENSION_DAYS:
        raise ValidationError({"days": [f"Kun soni 1 dan {MAX_EXTENSION_DAYS} gacha bo'lishi kerak."]})
    with transaction.atomic():
        _lock(organization)
        row = _open_row(organization)
        if row is None:
            raise BillingConflict("no_subscription", "Tashkilotda sinov yoki faol obuna yo'q.")
        field = "trial_ends_at" if row.is_trial else "current_period_end"
        now = timezone.now()
        setattr(row, field, max(getattr(row, field), now) + timedelta(days=days))
        row.save(update_fields=[field, "updated_at"])
        log_action(
            action="billing.subscription_extended", organization=organization, actor=actor, target=row,
            metadata={"days": days, "until": getattr(row, field).isoformat()}, request=request,
        )
        return row
