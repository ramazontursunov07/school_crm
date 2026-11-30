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
from rest_framework.exceptions import APIException, ValidationError

from apps.audit.services import log_action
from apps.organizations.models import Organization

from .models import Plan, Subscription

MAX_TRIALS_PER_USER = 3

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


def checkout(*, organization, plan_code, interval, user, request=None):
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

            running = entitlement(organization, now)
            if running is not None and running.is_paid:
                raise BillingConflict("subscription_active", "Tashkilotda faol obuna bor.")

            subscription = pending_checkout(organization)
            created = subscription is None
            if created:
                subscription = Subscription(organization=organization, status=Status.PENDING)
            subscription.plan = plan
            subscription.billing_interval = interval
            subscription.price = price
            subscription.currency = plan.currency
            subscription.save()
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


def activate_subscription(subscription, *, now=None, actor=None, request=None):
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
        others = (
            Subscription.objects.select_for_update()
            .filter(
                organization_id=current.organization_id,
                status__in=[Status.TRIALING, Status.ACTIVE],
            )
            .exclude(pk=current.pk)
        )
        for other in others:
            if other.status == Status.ACTIVE and other.is_usable(now):
                # To'langan vaqtni jimgina yo'qotmaslik uchun.
                raise ValueError("Tashkilotda hali tugamagan faol obuna bor.")
            other.status = Status.CONVERTED if other.status == Status.TRIALING else Status.EXPIRED
            other.save(update_fields=["status", "updated_at"])
            closed.append(other.pk)

        current.status = Status.ACTIVE
        current.activated_at = now
        current.current_period_start = now
        current.current_period_end = period_end(now, current.billing_interval)
        current.save(
            update_fields=[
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
            "closed_subscriptions": closed,
        },
        request=request,
    )
    return current
