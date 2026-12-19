"""Shartnomalar, o'qish haqi, to'lovlar va qarzdorlik (maktab).

Qarz saqlanmaydi, hisoblanadi: shartnoma boshlangan oydan (tugash/bekor qilingan oy yoki joriy oygacha)
to'liq kalendar oylari × (oylik summa − chegirma) − amaldagi to'lovlar. Ortiqcha to'lov — oldindan to'lov.
To'lovlar o'chirilmaydi, sabab bilan bekor qilinadi; `client_ref` takroriy so'rovdan himoya qiladi.
"""

from datetime import date
from decimal import ROUND_HALF_UP, Decimal

from django.db import IntegrityError, transaction
from django.db.models import Count, Q, Sum
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from apps.audit.services import log_action

from .models import (
    ClassEnrollment,
    EnrollmentStatus,
    SchoolContract,
    SchoolContractStatus,
    SchoolPayment,
    SchoolPaymentStatus,
    SchoolStudentStatus,
    TuitionFee,
)
from .services import SchoolConflict, _changes, _lock_org

CENT = Decimal("0.01")


def today():
    return timezone.localdate()


def _first(d):
    return d.replace(day=1)


def _months(start, end):
    y, m = start.year, start.month
    while (y, m) <= (end.year, end.month):
        yield date(y, m, 1)
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)


def effective_amount(contract):
    price = Decimal(contract.monthly_amount) * (Decimal(100) - Decimal(contract.discount_percent)) / Decimal(100)
    return price.quantize(CENT, rounding=ROUND_HALF_UP)


def _last_month(contract, now):
    last = min(_first(contract.end_month), _first(now))
    if contract.terminated_on:
        last = min(last, _first(contract.terminated_on))
    return last


def charge_months(contract, now=None):
    now = now or today()
    return list(_months(_first(contract.start_month), _last_month(contract, now)))


def charged_total(contract, now=None):
    return effective_amount(contract) * len(charge_months(contract, now))


# --- Oylik summa (daraja bo'yicha) ---------------------------------------------------


@transaction.atomic
def set_fee(*, organization, user, year, level, monthly_amount, request=None):
    if year.organization_id != organization.pk or level.organization_id != organization.pk:
        raise ValidationError({"year": ["O'quv yili yoki daraja topilmadi."]})
    if monthly_amount <= 0:
        raise ValidationError({"monthly_amount": ["Summa noldan katta bo'lishi kerak."]})
    _lock_org(organization)
    fee, created = TuitionFee.objects.get_or_create(
        year=year, level=level, defaults={"organization": organization, "monthly_amount": monthly_amount})
    if not created and fee.monthly_amount != monthly_amount:
        old = fee.monthly_amount
        fee.monthly_amount = monthly_amount
        fee.save(update_fields=["monthly_amount"])
        log_action(action="school_fee.updated", organization=organization, actor=user, target=fee,
                   metadata={"old": str(old), "new": str(monthly_amount)}, request=request)
    elif created:
        log_action(action="school_fee.created", organization=organization, actor=user, target=fee,
                   metadata={"amount": str(monthly_amount)}, request=request)
    return fee


@transaction.atomic
def delete_fee(*, fee, user, request=None):
    log_action(action="school_fee.deleted", organization=fee.organization, actor=user, target=fee,
               metadata={"amount": str(fee.monthly_amount)}, request=request)
    fee.delete()


# --- Shartnomalar ---------------------------------------------------------------------


def _check_dates(start, end, year):
    start, end = _first(start), _first(end)
    if end < start:
        raise ValidationError({"end_month": ["Tugash oyi boshlanish oyidan oldin bo'lmaydi."]})
    return start, end


def _next_number(org, year):
    n = SchoolContract.objects.filter(organization=org, year=year).count() + 1
    while SchoolContract.objects.filter(organization=org, year=year, number=f"SH-{year.start_date.year}-{n:04d}"):
        n += 1
    return f"SH-{year.start_date.year}-{n:04d}"


@transaction.atomic
def create_contract(*, organization, user, data, request=None):
    student, year = data["student"], data["year"]
    if student.organization_id != organization.pk or year.organization_id != organization.pk:
        raise ValidationError({"student": ["O'quvchi yoki o'quv yili topilmadi."]})
    if student.status != SchoolStudentStatus.ACTIVE:
        raise ValidationError({"student": ["Faqat o'qiyotgan o'quvchi uchun shartnoma tuziladi."]})
    _lock_org(organization)
    amount = data.get("monthly_amount")
    if amount is None:
        enr = ClassEnrollment.objects.filter(student=student, year=year, status=EnrollmentStatus.ACTIVE
                                             ).select_related("school_class").first()
        fee = TuitionFee.objects.filter(year=year, level_id=enr.school_class.level_id).first() if enr else None
        if fee is None:
            raise ValidationError({"monthly_amount": [
                "Oylik summani kiriting yoki sinf darajasi uchun o'qish haqini belgilang."]})
        amount = fee.monthly_amount
    if amount <= 0:
        raise ValidationError({"monthly_amount": ["Summa noldan katta bo'lishi kerak."]})
    discount = data.get("discount_percent", Decimal(0))
    if not Decimal(0) <= discount <= Decimal(100):
        raise ValidationError({"discount_percent": ["Chegirma 0 dan 100 gacha bo'lishi kerak."]})
    start, end = _check_dates(data.get("start_month") or year.start_date, data.get("end_month") or year.end_date,
                              year)
    if SchoolContract.objects.filter(student=student, year=year, status=SchoolContractStatus.ACTIVE).exists():
        raise SchoolConflict("active_contract_exists", "Bu o'quvchining shu yil uchun amaldagi shartnomasi bor.")
    number = (data.get("number") or "").strip() or _next_number(organization, year)
    try:
        with transaction.atomic():
            obj = SchoolContract.objects.create(
                organization=organization, student=student, year=year, number=number,
                payer_name=data.get("payer_name", ""), payer_phone=data.get("payer_phone", ""),
                monthly_amount=amount, discount_percent=discount, start_month=start, end_month=end,
                signed_on=data.get("signed_on") or today(), note=data.get("note", ""), created_by=user)
    except IntegrityError:
        raise SchoolConflict("contract_conflict", "Shartnoma raqami band yoki o'quvchida amaldagi shartnoma bor.")
    log_action(action="school_contract.created", organization=organization, actor=user, target=obj,
               metadata={"student": student.pk, "number": obj.number, "amount": str(amount),
                         "discount": str(discount)}, request=request)
    return obj


@transaction.atomic
def update_contract(*, contract, user, data, request=None):
    _lock_org(contract.organization)
    locked = SchoolContract.objects.select_for_update().get(pk=contract.pk)
    if locked.status != SchoolContractStatus.ACTIVE:
        raise SchoolConflict("contract_not_active", "Bekor qilingan shartnomani o'zgartirib bo'lmaydi.")
    data = dict(data)
    for f in ("monthly_amount",):
        if f in data and data[f] <= 0:
            raise ValidationError({f: ["Summa noldan katta bo'lishi kerak."]})
    if "discount_percent" in data and not Decimal(0) <= data["discount_percent"] <= Decimal(100):
        raise ValidationError({"discount_percent": ["Chegirma 0 dan 100 gacha bo'lishi kerak."]})
    if "end_month" in data or "start_month" in data:
        s, e = _check_dates(data.get("start_month", locked.start_month), data.get("end_month", locked.end_month),
                            locked.year)
        data["start_month"], data["end_month"] = s, e
    changes = _changes(locked, data)
    if not changes:
        return locked
    for k, v in data.items():
        setattr(locked, k, v)
    locked.save(update_fields=list(data))
    log_action(action="school_contract.updated", organization=locked.organization, actor=user, target=locked,
               metadata=changes, request=request)
    return locked


@transaction.atomic
def terminate_contract(*, contract, user, on=None, reason="", request=None):
    _lock_org(contract.organization)
    locked = SchoolContract.objects.select_for_update().get(pk=contract.pk)
    if locked.status != SchoolContractStatus.ACTIVE:
        raise SchoolConflict("contract_not_active", "Shartnoma allaqachon bekor qilingan.")
    on = on or today()
    if _first(on) < _first(locked.start_month):
        raise ValidationError({"terminated_on": ["Bekor qilish sanasi shartnoma boshidan oldin bo'lmaydi."]})
    locked.status = SchoolContractStatus.TERMINATED
    locked.terminated_on = on
    locked.termination_reason = (reason or "").strip()
    locked.save(update_fields=["status", "terminated_on", "termination_reason"])
    log_action(action="school_contract.terminated", organization=locked.organization, actor=user, target=locked,
               metadata={"on": str(on), "reason": locked.termination_reason}, request=request)
    return locked


# --- To'lovlar --------------------------------------------------------------------------


@transaction.atomic
def create_payment(*, organization, user, contract, amount, method="cash", paid_on=None, note="", client_ref="",
                   request=None):
    """Qaytaradi (to'lov, yangi_mi). `client_ref` takrorlansa avvalgisi qaytadi."""
    if contract.organization_id != organization.pk:
        raise ValidationError({"contract": ["Shartnoma topilmadi."]})
    if amount <= 0:
        raise ValidationError({"amount": ["Summa noldan katta bo'lishi kerak."]})
    paid_on = paid_on or today()
    if paid_on > today():
        raise ValidationError({"paid_on": ["To'lov sanasi kelajakda bo'lmaydi."]})
    try:
        with transaction.atomic():
            payment = SchoolPayment.objects.create(
                organization=organization, contract=contract, student_id=contract.student_id, amount=amount,
                method=method, paid_on=paid_on, note=note, client_ref=client_ref, received_by=user)
    except IntegrityError:
        existing = SchoolPayment.objects.filter(organization=organization, client_ref=client_ref).first() \
            if client_ref else None
        if existing is None:
            raise
        if (existing.contract_id, existing.amount) != (contract.pk, amount):
            raise SchoolConflict("client_ref_mismatch", "Bu `client_ref` boshqa to'lov uchun ishlatilgan.")
        return existing, False
    log_action(action="school_payment.created", organization=organization, actor=user, target=payment,
               metadata={"contract": contract.pk, "amount": str(amount), "method": method}, request=request)
    return payment, True


@transaction.atomic
def void_payment(*, payment, user, reason, request=None):
    locked = SchoolPayment.objects.select_for_update().select_related("organization").get(pk=payment.pk)
    if locked.status == SchoolPaymentStatus.VOIDED:
        raise SchoolConflict("already_voided", "Bu to'lov allaqachon bekor qilingan.")
    reason = (reason or "").strip()
    if not reason:
        raise ValidationError({"reason": ["Bekor qilish sababini kiriting."]})
    locked.status = SchoolPaymentStatus.VOIDED
    locked.voided_at = timezone.now()
    locked.voided_by = user
    locked.void_reason = reason
    locked.save(update_fields=["status", "voided_at", "voided_by", "void_reason"])
    log_action(action="school_payment.voided", organization=locked.organization, actor=user, target=locked,
               metadata={"reason": reason, "amount": str(locked.amount)}, request=request)
    from apps.notifications.services import notify_roles, safe_notify
    from apps.organizations.roles import Role

    safe_notify(
        notify_roles, organization=locked.organization, roles=[Role.OWNER, Role.DIRECTOR], exclude=user,
        kind="payment.voided", title="To'lov bekor qilindi", body=f"{locked.amount}: {reason}"[:500], target=locked)
    return locked


# --- Hisob-kitob va hisobotlar --------------------------------------------------------


def _paid_map(contract_ids):
    rows = SchoolPayment.objects.filter(contract_id__in=contract_ids, status=SchoolPaymentStatus.VALID
                                        ).values("contract_id").annotate(total=Sum("amount"))
    return {r["contract_id"]: r["total"] for r in rows}


def _class_map(student_ids, year_ids):
    out = {}
    for e in ClassEnrollment.objects.filter(student_id__in=student_ids, year_id__in=year_ids,
                                            status=EnrollmentStatus.ACTIVE).select_related("school_class__level"):
        out[(e.student_id, e.year_id)] = e.school_class
    return out


def _row(c, paid, klass, now):
    months = charge_months(c, now)
    charged = effective_amount(c) * len(months)
    balance = charged - paid  # > 0 qarz, < 0 oldindan to'lov
    return {
        "contract": c.pk, "number": c.number, "student": c.student_id, "student_name": c.student.full_name,
        "year": c.year_id, "school_class": klass.pk if klass else None,
        "school_class_name": f"{klass.level.name}-{klass.section}" if klass else "",
        "status": c.status, "payer_name": c.payer_name, "payer_phone": c.payer_phone,
        "monthly_amount": c.monthly_amount, "discount_percent": c.discount_percent,
        "effective_amount": effective_amount(c), "months": len(months), "charged": charged, "paid": paid,
        "debt": max(balance, Decimal(0)), "prepaid": max(-balance, Decimal(0)),
    }


def contract_balance(contract, now=None):
    now = now or today()
    paid = _paid_map([contract.pk]).get(contract.pk, Decimal(0))
    klass = _class_map([contract.student_id], [contract.year_id]).get((contract.student_id, contract.year_id))
    return _row(contract, paid, klass, now)


def debtors(organization, *, year=None, school_class=None, q="", min_debt=None, limit=None, now=None,
            branch_id=None):
    now = now or today()
    qs = SchoolContract.objects.filter(organization=organization).select_related("student")
    if branch_id:
        qs = qs.filter(student__branch_id=branch_id)
    if year:
        qs = qs.filter(year_id=year)
    if q:
        qs = qs.filter(Q(student__first_name__icontains=q) | Q(student__last_name__icontains=q)
                       | Q(number__icontains=q) | Q(payer_name__icontains=q))
    contracts = list(qs)
    paid = _paid_map([c.pk for c in contracts])
    classes = _class_map({c.student_id for c in contracts}, {c.year_id for c in contracts})
    rows = []
    for c in contracts:
        klass = classes.get((c.student_id, c.year_id))
        if school_class and (klass is None or klass.pk != school_class):
            continue
        row = _row(c, paid.get(c.pk, Decimal(0)), klass, now)
        if row["debt"] > 0 and (min_debt is None or row["debt"] >= min_debt):
            rows.append(row)
    rows.sort(key=lambda r: (-r["debt"], r["student_name"]))
    return rows[:limit] if limit else rows


def statement(contract, now=None):
    """Shartnoma bo'yicha oylar kesimida hisoblangan summa va to'lovlar."""
    now = now or today()
    months = charge_months(contract, now)
    price = effective_amount(contract)
    payments = list(contract.payments.select_related("received_by").order_by("paid_on", "id"))
    valid = [p for p in payments if p.status == SchoolPaymentStatus.VALID]
    left = sum((p.amount for p in valid), Decimal(0))
    rows = []
    for m in months:  # to'lovlar eng eski oylardan boshlab yopiladi
        covered = min(price, left)
        left -= covered
        rows.append({"month": m, "charged": price, "paid": covered, "debt": price - covered})
    return {"summary": contract_balance(contract, now), "months": rows, "prepaid_left": left, "payments": payments}


def summary(organization, start, end, branch_id=None):
    """Davr bo'yicha tushum: usullar, oylar va sinflar kesimida (bekor qilinganlar kirmaydi).

    `branch_id` — faqat shu filial o'quvchilarining to'lovlari (filialga biriktirilgan xodim uchun)."""
    valid = SchoolPayment.objects.filter(organization=organization, status=SchoolPaymentStatus.VALID,
                                         paid_on__gte=start, paid_on__lte=end)
    if branch_id:
        valid = valid.filter(student__branch_id=branch_id)
    total = valid.aggregate(s=Sum("amount"), n=Count("id"))
    by_method = {r["method"]: r["s"] for r in valid.values("method").annotate(s=Sum("amount"))}
    by_month = {}
    for r in valid.values("paid_on", "amount"):
        key = r["paid_on"].strftime("%Y-%m")
        by_month[key] = by_month.get(key, Decimal(0)) + r["amount"]
    pays = list(valid.select_related("contract"))
    classes = _class_map({p.student_id for p in pays}, {p.contract.year_id for p in pays})
    by_class = {}
    for p in pays:
        k = classes.get((p.student_id, p.contract.year_id))
        name = f"{k.level.name}-{k.section}" if k else "Sinfsiz"
        by_class[name] = by_class.get(name, Decimal(0)) + p.amount
    voided = SchoolPayment.objects.filter(organization=organization, status=SchoolPaymentStatus.VOIDED,
                                          paid_on__gte=start, paid_on__lte=end)
    if branch_id:
        voided = voided.filter(student__branch_id=branch_id)
    voided = voided.aggregate(s=Sum("amount"), n=Count("id"))
    return {"start": start, "end": end, "total": total["s"] or Decimal(0), "count": total["n"],
            "by_method": by_method, "by_month": dict(sorted(by_month.items())),
            "by_class": dict(sorted(by_class.items())),
            "voided_total": voided["s"] or Decimal(0), "voided_count": voided["n"]}
