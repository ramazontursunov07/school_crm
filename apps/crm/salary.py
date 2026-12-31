"""Xodimlar ish haqi: sxema, oylik hisob-kitob, avans/to'lovlar va qoldiq.

Hisoblash (oy uchun oyning oxirgi kunida amalda bo'lgan sxema olinadi):
  * qat'iy oylik — belgilangan summa;
  * dars soni bo'yicha — oy ichida o'tgan (`held`) darslar × bitta dars narxi;
  * tushumdan foiz — oy ichida xodim o'qituvchi bo'lgan guruhlarga qabul qilingan amaldagi to'lovlar × foiz.
Dars va guruh hisobi guruhning **hozirgi** o'qituvchisi bo'yicha: o'qituvchi almashtirilsa, eski darslar ham yangisiga
yoziladi (cheklov). Qoralama qayta hisoblanishi mumkin; tasdiqlangan oy qotadi. Tasdiqlash faqat oy tugagach.
Berilgan avans/ish haqi avtomatik xarajat (kategoriya `salary`) sifatida ham yoziladi, shu sabab moliyaviy xulosaga kiradi.
"""

from decimal import ROUND_HALF_UP, Decimal

from django.db import IntegrityError, transaction
from django.db.models import Q, Sum
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from apps.audit.services import log_action
from apps.organizations.models import Membership, Organization

from .finance import _void
from .models import (
    Expense,
    ExpenseCategory,
    Lesson,
    LessonStatus,
    RecordStatus,
    SalaryKind,
    SalaryPayment,
    SalaryPaymentKind,
    SalaryScheme,
    SalarySheet,
    SalarySheetChange,
    SheetStatus,
    TuitionPayment,
    TuitionRefund,
)
from .services import CrmConflict


def _notify_employee(organization, employee, kind, title, body, target):
    from apps.notifications.services import notify, safe_notify

    safe_notify(notify, organization=organization, users=[employee], kind=kind, title=title, body=body, target=target)

ZERO = Decimal("0.00")
CENT = Decimal("0.01")


def display_name(user):
    return user.get_full_name().strip() or user.username


def _month_bounds(month):
    start = month.replace(day=1)
    nxt = start.replace(year=start.year + 1, month=1) if start.month == 12 else start.replace(month=start.month + 1)
    return start, nxt  # [start, nxt)


def _lock_org(org):
    return Organization.objects.select_for_update().get(pk=org.pk)


def _check_member(org, user):
    if not Membership.objects.filter(organization=org, user=user, is_active=True).exists():
        raise ValidationError({"user": ["Bu foydalanuvchi tashkilot xodimi emas."]})


# --- Sxemalar -----------------------------------------------------------------


@transaction.atomic
def create_scheme(*, organization, user, data, request=None):
    _lock_org(organization)
    _check_member(organization, data["user"])
    if organization.type == Organization.Type.PRIVATE_SCHOOL and data["kind"] == SalaryKind.PERCENT:
        raise ValidationError({"kind": ["Maktabda tushumdan foiz sxemasi yo'q: qat'iy oylik yoki dars soni bo'yicha tanlang."]})
    try:
        with transaction.atomic():
            obj = SalaryScheme.objects.create(organization=organization, created_by=user, **data)
    except IntegrityError:
        raise CrmConflict("scheme_exists", "Bu sanadan boshlab sxema allaqachon kiritilgan.")
    log_action(action="salary_scheme.created", organization=organization, actor=user, target=obj,
               metadata={"user": obj.user_id, "kind": obj.kind}, request=request)
    return obj


@transaction.atomic
def delete_scheme(*, scheme, user, request=None):
    log_action(action="salary_scheme.deleted", organization=scheme.organization, actor=user, target=scheme,
               metadata={"user": scheme.user_id}, request=request)
    scheme.delete()


def scheme_for(org, user_id, month):
    _, nxt = _month_bounds(month)
    return SalaryScheme.objects.filter(organization=org, user_id=user_id, effective_from__lt=nxt).order_by(
        "-effective_from", "-id").first()


# --- Hisoblash ------------------------------------------------------------------


def calculate(org, user_id, month, scheme):
    start, nxt = _month_bounds(month)
    if org.type == Organization.Type.PRIVATE_SCHOOL:
        # Maktabda dars soni jurnaldagi o'tkazilgan darslardan olinadi (tushumdan foiz maktabda yo'q).
        from apps.school.payroll import held_lessons

        lessons = held_lessons(org, user_id, start, nxt)
        calculated = scheme.amount if scheme.kind == SalaryKind.FIXED else scheme.amount * lessons
        return lessons, ZERO, Decimal(calculated).quantize(CENT, rounding=ROUND_HALF_UP)
    # Dars va to'lov o'sha paytdagi o'qituvchiga yoziladi (`taught_by` / `teacher`); eski yozuvlarda bo'sh bo'lsa
    # guruhning hozirgi o'qituvchisi olinadi.
    lessons = Lesson.objects.filter(
        Q(taught_by_id=user_id) | Q(taught_by__isnull=True, group__teacher_id=user_id),
        group__organization=org, status=LessonStatus.HELD, date__gte=start, date__lt=nxt).count()
    mine = Q(teacher_id=user_id) | Q(teacher__isnull=True, group__teacher_id=user_id)
    income = TuitionPayment.objects.filter(
        mine, organization=org, status=RecordStatus.VALID,
        paid_at__gte=start, paid_at__lt=nxt).aggregate(s=Sum("amount"))["s"] or ZERO
    # Shu oyda qaytarilgan summa tushumdan ayriladi (foiz faqat sof tushumdan).
    back = TuitionRefund.objects.filter(
        Q(payment__teacher_id=user_id) | Q(payment__teacher__isnull=True, payment__group__teacher_id=user_id),
        organization=org, status=RecordStatus.VALID, refunded_at__gte=start, refunded_at__lt=nxt,
    ).aggregate(s=Sum("amount"))["s"] or ZERO
    income = max(income - back, ZERO)
    if scheme.kind == SalaryKind.FIXED:
        calculated = scheme.amount
    elif scheme.kind == SalaryKind.PER_LESSON:
        calculated = scheme.amount * lessons
    else:
        calculated = income * scheme.percent / 100
    return lessons, income, Decimal(calculated).quantize(CENT, rounding=ROUND_HALF_UP)


def _apply(sheet, scheme, lessons, income, calculated):
    sheet.kind, sheet.amount, sheet.percent = scheme.kind, scheme.amount, scheme.percent
    sheet.lessons_count, sheet.income_base, sheet.calculated = lessons, income, calculated
    sheet.total = calculated + sheet.adjustment


def _record(sheet, action, user):
    SalarySheetChange.objects.create(
        sheet=sheet, action=action, kind=sheet.kind, lessons_count=sheet.lessons_count,
        income_base=sheet.income_base, calculated=sheet.calculated, adjustment=sheet.adjustment,
        adjustment_note=sheet.adjustment_note, total=sheet.total, status=sheet.status, changed_by=user)


def _validate_month(month):
    if month > timezone.localdate().replace(day=1):
        raise ValidationError({"month": ["Kelajak oyi uchun hisob-kitob qilib bo'lmaydi."]})


@transaction.atomic
def generate_sheets(*, organization, actor, month, user_id=None, request=None, only_users=None):
    """Oy uchun qoralama hisob-kitoblarni yaratadi/yangilaydi. Qaytaradi: {created, updated, skipped}."""
    month = month.replace(day=1)
    _validate_month(month)
    _lock_org(organization)
    if user_id is not None and not Membership.objects.filter(
            organization=organization, user_id=user_id, is_active=True).exists():
        raise ValidationError({"user": ["Bu foydalanuvchi tashkilot xodimi emas."]})
    ids = [user_id] if user_id is not None else sorted(
        set(SalaryScheme.objects.filter(organization=organization).values_list("user_id", flat=True)))
    if only_users is not None:  # filialga biriktirilgan xodim faqat o'z filiali xodimlari uchun hisoblaydi
        ids = [i for i in ids if i in only_users]
    result = {"created": [], "updated": [], "skipped": []}
    for uid in ids:
        scheme = scheme_for(organization, uid, month)
        if scheme is None:
            result["skipped"].append({"user": uid, "reason": "no_scheme"})
            continue
        sheet = SalarySheet.objects.filter(organization=organization, user_id=uid, month=month).first()
        if sheet is not None and sheet.status == SheetStatus.APPROVED:
            result["skipped"].append({"user": uid, "reason": "approved"})
            continue
        lessons, income, calculated = calculate(organization, uid, month, scheme)
        created = sheet is None
        if created:
            sheet = SalarySheet(organization=organization, user_id=uid, month=month)
        _apply(sheet, scheme, lessons, income, calculated)
        if sheet.total < 0:
            result["skipped"].append({"user": uid, "reason": "negative_total"})
            continue
        before = None if created else SalarySheetChange.objects.filter(sheet=sheet).first()
        sheet.save()
        same = before is not None and (before.kind, before.lessons_count, before.income_base, before.calculated,
                                       before.total) == (sheet.kind, sheet.lessons_count, sheet.income_base,
                                                         sheet.calculated, sheet.total)
        if not same:
            _record(sheet, "generated" if created else "recalculated", actor)
        result["created" if created else "updated"].append(sheet.pk)
    log_action(action="salary_sheets.generated", organization=organization, actor=actor,
               metadata={"month": str(month), "created": len(result["created"]), "updated": len(result["updated"])},
               request=request)
    return result


@transaction.atomic
def update_sheet(*, sheet, user, data, request=None):
    sheet = SalarySheet.objects.select_for_update().select_related("organization").get(pk=sheet.pk)
    if sheet.status == SheetStatus.APPROVED:
        raise CrmConflict("sheet_approved", "Tasdiqlangan hisob-kitobni o'zgartirib bo'lmaydi.")
    adjustment = data.get("adjustment", sheet.adjustment)
    if sheet.calculated + adjustment < 0:
        raise ValidationError({"adjustment": ["Ushlab qolish hisoblangan summadan oshib ketadi."]})
    if "adjustment" in data:
        sheet.adjustment = adjustment
    if "adjustment_note" in data:
        sheet.adjustment_note = data["adjustment_note"]
    sheet.total = sheet.calculated + sheet.adjustment
    sheet.save()
    _record(sheet, "adjusted", user)
    log_action(action="salary_sheet.updated", organization=sheet.organization, actor=user, target=sheet,
               metadata={"adjustment": str(sheet.adjustment)}, request=request)
    return sheet


@transaction.atomic
def approve_sheet(*, sheet, user, request=None):
    sheet = SalarySheet.objects.select_for_update().select_related("organization").get(pk=sheet.pk)
    if sheet.status == SheetStatus.APPROVED:
        raise CrmConflict("sheet_approved", "Hisob-kitob allaqachon tasdiqlangan.")
    if sheet.month >= timezone.localdate().replace(day=1):
        raise CrmConflict("month_not_finished", "Oy tugamaguncha hisob-kitobni tasdiqlab bo'lmaydi.")
    scheme = scheme_for(sheet.organization, sheet.user_id, sheet.month)
    if scheme is not None:  # tasdiqlash oldidan oxirgi marta qayta hisoblanadi
        _apply(sheet, scheme, *calculate(sheet.organization, sheet.user_id, sheet.month, scheme))
    if sheet.total < 0:
        raise CrmConflict("negative_total", "Ushlab qolish hisoblangan summadan oshib ketdi. Tuzatishni kamaytiring.")
    sheet.status = SheetStatus.APPROVED
    sheet.approved_by = user
    sheet.approved_at = timezone.now()
    sheet.save()
    _record(sheet, "approved", user)
    log_action(action="salary_sheet.approved", organization=sheet.organization, actor=user, target=sheet,
               metadata={"user": sheet.user_id, "month": str(sheet.month), "total": str(sheet.total)}, request=request)
    _notify_employee(sheet.organization, sheet.user_id, "salary.approved", "Ish haqi hisob-kitobi tasdiqlandi",
                     f"{sheet.month:%Y-%m}: {sheet.total}", sheet)
    return sheet


# --- Avans va to'lovlar --------------------------------------------------------


@transaction.atomic
def create_payment(*, organization, user, data, request=None):
    """Qaytaradi (to'lov, yangi_mi). `client_ref` takrorlansa avvalgisi qaytadi."""
    employee = data["user"]
    _check_member(organization, employee)
    paid_at = data.get("paid_at") or timezone.localdate()
    if paid_at > timezone.localdate():
        raise ValidationError({"paid_at": ["To'lov sanasi kelajakda bo'lmaydi."]})
    ref = data.get("client_ref", "")
    kind = data.get("kind", SalaryPaymentKind.SALARY)
    label = "Avans" if kind == SalaryPaymentKind.ADVANCE else "Ish haqi"
    try:
        with transaction.atomic():
            expense = Expense.objects.create(
                organization=organization, category=ExpenseCategory.SALARY, amount=data["amount"],
                method=data["method"], spent_at=paid_at, description=f"{label}: {display_name(employee)}"[:300],
                created_by=user)
            payment = SalaryPayment.objects.create(
                organization=organization, user=employee, kind=kind, amount=data["amount"], method=data["method"],
                paid_at=paid_at, note=data.get("note", ""), client_ref=ref, expense=expense, created_by=user)
    except IntegrityError:
        existing = SalaryPayment.objects.filter(organization=organization, client_ref=ref).first() if ref else None
        if existing is None:
            raise
        if (existing.user_id, existing.amount, existing.kind) != (employee.pk, data["amount"], kind):
            raise CrmConflict("client_ref_mismatch", "Bu `client_ref` boshqa to'lov uchun ishlatilgan.")
        return existing, False
    log_action(action="salary_payment.created", organization=organization, actor=user, target=payment,
               metadata={"user": employee.pk, "amount": str(payment.amount), "kind": kind}, request=request)
    _notify_employee(organization, employee.pk, "salary.paid", f"{label} berildi", f"{payment.amount}", payment)
    return payment, True


@transaction.atomic
def void_payment(*, payment, user, reason, request=None):
    locked = _void(payment, user=user, reason=reason, action="salary_payment.voided", request=request)
    _void(Expense.objects.get(pk=locked.expense_id), user=user, reason=reason, action="expense.voided", request=request)
    return locked


# --- Qoldiq --------------------------------------------------------------------


def balances(org, user_id=None, approved_only=False):
    sheets = SalarySheet.objects.filter(organization=org)
    pays = SalaryPayment.objects.filter(organization=org, status=RecordStatus.VALID)
    if user_id is not None:
        sheets, pays = sheets.filter(user_id=user_id), pays.filter(user_id=user_id)
    accrued = {r["user_id"]: r["s"] for r in sheets.filter(status=SheetStatus.APPROVED).values("user_id").annotate(s=Sum("total"))}
    draft = {r["user_id"]: r["s"] for r in sheets.filter(status=SheetStatus.DRAFT).values("user_id").annotate(s=Sum("total"))}
    paid = {r["user_id"]: r["s"] for r in pays.values("user_id").annotate(s=Sum("amount"))}
    advances = {r["user_id"]: r["s"] for r in pays.filter(kind=SalaryPaymentKind.ADVANCE).values("user_id").annotate(s=Sum("amount"))}
    ids = set(accrued) | set(paid) | (set() if approved_only else set(draft))
    from django.contrib.auth import get_user_model

    users = {u.pk: u for u in get_user_model().objects.filter(pk__in=ids)}
    rows = []
    for uid in ids:
        a, p = accrued.get(uid, ZERO), paid.get(uid, ZERO)
        rows.append({"user": uid, "name": display_name(users[uid]), "accrued": a, "paid": p,
                     "advances": advances.get(uid, ZERO), "owed": a - p,
                     "draft": ZERO if approved_only else draft.get(uid, ZERO)})
    return sorted(rows, key=lambda r: (r["name"], r["user"]))
