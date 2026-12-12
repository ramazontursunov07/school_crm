"""Hodisalar bo'yicha xabarlar: obuna/sinov va reklama tugashi, qarz eslatmasi, sababsiz kelmaganlik.

Hammasi `outbox.enqueue` orqali navbatga qo'yiladi (haqiqiy yuborish `process_outbox` buyrug'ida) va `dedupe_key`
bilan himoyalangan: buyruq necha marta ishga tushirilsa ham bir xabar bir marta ketadi. Bu modul hech qachon xato
ko'tarmaydi (asosiy amal — davomat belgilash va h.k. — buzilmasligi uchun).

Qabul qiluvchilar: xodimlarga — ilova ichidagi bildirishnoma + tasdiqlangan email; ota-ona/to'lovchiga — SMS
(faqat maktab sozlamasida yoqilgan bo'lsa).
"""

import logging
from datetime import timedelta

from django.db import transaction
from django.utils import timezone

from apps.organizations.models import Membership, Organization
from apps.organizations.roles import Role

from . import outbox, sms
from .models import Notification, OutboxMessage
from .services import notify

logger = logging.getLogger(__name__)

STAFF_ROLES = (Role.OWNER, Role.DIRECTOR)
SUBSCRIPTION_WARN_DAYS = 3
PROMOTION_WARN_DAYS = 2
DEBT_MIN = 1


def _phone(raw):
    try:
        return sms.normalize_phone(raw)
    except sms.SmsError:
        return None


def _staff(org, roles=STAFF_ROLES):
    ids = Membership.objects.filter(organization=org, role__in=roles, is_active=True).values_list("user_id", flat=True)
    from django.contrib.auth import get_user_model

    return list(get_user_model().objects.filter(pk__in=list(ids)))


def notify_staff(*, org, kind, title, body, key, target=None, roles=STAFF_ROLES):
    """Xodimlarga ilova ichida (bir marta) va tasdiqlangan emailga. Qaytaradi: navbatga qo'yilgan email soni."""
    users = _staff(org, roles)
    tt = f"{target._meta.app_label}.{target._meta.model_name}" if target is not None else ""
    already = Notification.objects.filter(organization=org, kind=kind, title=title, target_type=tt,
                                          target_id=getattr(target, "pk", None)).exists()
    if not already:
        notify(organization=org, users=users, kind=kind, title=title, body=body, target=target)
    queued = 0
    for u in users:
        email = u.verified_email
        if email and outbox.enqueue(channel=OutboxMessage.Channel.EMAIL, recipient=email, subject=title, body=body,
                                    kind=kind, organization=org, user=u, dedupe_key=f"{key}:u{u.pk}"):
            queued += 1
    return queued


def _sms(org, phone, body, kind, key):
    number = _phone(phone)
    if not number:
        return False
    return outbox.enqueue(channel=OutboxMessage.Channel.SMS, recipient=number, body=body, kind=kind,
                          organization=org, dedupe_key=f"{key}:{number}"[:120]) is not None


def _fmt(n):
    return f"{n:,.0f}".replace(",", " ")


# --- Obuna / sinov va reklama tugashi ------------------------------------------------------


def subscription_expiry_reminders(now=None):
    from apps.billing.models import Subscription

    now = now or timezone.now()
    horizon = now + timedelta(days=SUBSCRIPTION_WARN_DAYS)
    S = Subscription.Status
    subs = list(Subscription.objects.select_related("organization").filter(
        status=S.TRIALING, trial_ends_at__gt=now, trial_ends_at__lte=horizon)) + list(
        Subscription.objects.select_related("organization").filter(
            status=S.ACTIVE, cancelled_at__isnull=True, current_period_end__gt=now, current_period_end__lte=horizon))
    sent = 0
    for sub in subs:
        end = sub.ends_at
        if sub.status == S.ACTIVE and Subscription.objects.filter(
                organization=sub.organization, status=S.ACTIVE, current_period_end__gt=end).exists():
            continue  # allaqachon uzaytirilgan
        bucket = 1 if end - now <= timedelta(days=1) else SUBSCRIPTION_WARN_DAYS
        what = "Sinov muddati" if sub.status == S.TRIALING else "Obuna muddati"
        local = timezone.localtime(end)
        title = f"{what} tugayapti: {bucket} kundan kam qoldi"
        body = (f"{sub.organization.name}: {what.lower()} {local:%d.%m.%Y %H:%M} da tugaydi. "
                "Xizmatdan to'xtovsiz foydalanish uchun tarif to'lovini amalga oshiring.")
        sent += _guard(notify_staff, org=sub.organization, kind="subscription.expiring", title=title, body=body,
                       key=f"subexp:{sub.pk}:{bucket}", target=sub)
    return sent


def promotion_expiry_reminders(now=None):
    from apps.marketplace.models import Promotion, PromotionStatus

    now = now or timezone.now()
    promos = Promotion.objects.select_related("organization", "listing").filter(
        status=PromotionStatus.ACTIVE, ends_at__gt=now, ends_at__lte=now + timedelta(days=PROMOTION_WARN_DAYS))
    sent = 0
    for p in promos:
        local = timezone.localtime(p.ends_at)
        sent += _guard(
            notify_staff, org=p.organization, kind="promotion.expiring", title="Reklama muddati tugayapti",
            body=f"«{p.listing.title}» e'loni reklamasi {local:%d.%m.%Y %H:%M} da tugaydi.",
            key=f"promoexp:{p.pk}", target=p)
    return sent


def _guard(func, **kwargs):
    """Bitta tashkilotdagi xato boshqalarni to'xtatmasin."""
    try:
        with transaction.atomic():
            return func(**kwargs)
    except Exception:  # noqa: BLE001
        logger.exception("Hodisa xabari yuborilmadi: %s", kwargs.get("kind"))
        return 0


# --- Maktab: ota-onaga SMS -------------------------------------------------------------------


def _school_settings(org):
    from apps.school.services import get_settings

    return get_settings(org)


def _guardian_phones(student, limit=2):
    from apps.school.models import SchoolStudentGuardian

    links = SchoolStudentGuardian.objects.filter(student=student).select_related("guardian")
    seen, out = set(), []
    for link in links:
        p = _phone(link.guardian.phone)
        if p and p not in seen:
            seen.add(p)
            out.append(link.guardian.phone)
    return out[:limit]


def absence_alerts(*, lesson, student_ids):
    """Yangi 'kelmadi' deb belgilanganlar ota-onasiga SMS. Qaytaradi: navbatga qo'yilgan SMS soni."""
    try:
        with transaction.atomic():
            org = lesson.organization
            if not _school_settings(org).notify_absence:
                return 0
            from apps.school.models import SchoolStudent

            sent = 0
            subject = lesson.assignment.subject.name
            for st in SchoolStudent.objects.filter(pk__in=student_ids, organization=org):
                body = (f"{org.name}: {st.first_name} {st.last_name} {lesson.date:%d.%m.%Y} kuni "
                        f"{subject} darsiga kelmadi.")
                for phone in _guardian_phones(st):
                    sent += _sms(org, phone, body, "school.absence", f"absent:{lesson.pk}:{st.pk}")
            return sent
    except Exception:  # noqa: BLE001
        logger.exception("Kelmaganlik xabari yuborilmadi (dars %s).", getattr(lesson, "pk", None))
        return 0


def school_debt_reminders(now=None, min_debt=DEBT_MIN):
    """Har oyda bir marta: amaldagi shartnomasi bo'yicha qarzi bor o'quvchining to'lovchisiga/ota-onasiga SMS."""
    from apps.school import tuition
    from apps.school.models import SchoolContractStatus, SchoolStudent

    today = timezone.localdate(now) if now else timezone.localdate()
    sent = 0
    for org in Organization.objects.filter(type=Organization.Type.PRIVATE_SCHOOL):
        sent += _guard(_debt_for_org, org=org, today=today, min_debt=min_debt, tuition=tuition,
                       Status=SchoolContractStatus, Student=SchoolStudent, kind="school.debt")
    return sent


def _debt_for_org(*, org, today, min_debt, tuition, Status, Student, kind):
    if not _school_settings(org).notify_debt:
        return 0
    sent = 0
    for row in tuition.debtors(org, now=today):
        if row["status"] != Status.ACTIVE or row["debt"] < min_debt:
            continue
        phones = [row["payer_phone"]] if _phone(row["payer_phone"]) else _guardian_phones(
            Student.objects.get(pk=row["student"]))
        body = (f"{org.name}: {row['student_name']} uchun o'qish haqi qarzi {_fmt(row['debt'])} so'm. "
                "Iltimos, to'lovni amalga oshiring.")
        for phone in phones:
            sent += _sms(org, phone, body, kind, f"debt:s:{row['contract']}:{today:%Y%m}")
    return sent


def run_all(now=None):
    return {
        "subscription": subscription_expiry_reminders(now),
        "promotion": promotion_expiry_reminders(now),
        "school_debt": school_debt_reminders(now),
    }
