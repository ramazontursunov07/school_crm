"""O'quvchi to'lovlari, qarzdorlik hisobi, xarajatlar va moliyaviy xulosa.

Qarzdorlik hisobi (saqlanmaydi, har safar hisoblanadi):
  * Har bir (o'quvchi, guruh) uchun oylik to'lov — qabul sanasi oyidan boshlab, chiqish sanasi (yoki bugun)
    oyigacha, har bir kalendar oy uchun **to'liq** oylik narx (kunlarga bo'linmaydi).
  * Narx — qabulning `effective_price` (individual chegirma yoki guruh/kurs narxi).
  * Bir oyda ikki marta qabul qilingan (chiqib qaytgan) o'quvchi shu oy uchun bir marta hisoblanadi.
  * Qarz = hisoblangan − to'langan (bekor qilingan to'lovlar hisobga kirmaydi). Ortiqcha to'lov — oldindan to'lov.
Cheklov: narx o'zgartirilsa, hisob o'tmish oylar uchun ham yangi narx bilan qayta hisoblanadi.
"""

from collections import defaultdict
from decimal import Decimal

from django.db import IntegrityError, transaction
from django.db.models import Count, Sum
from django.db.models.functions import TruncMonth
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from apps.audit.services import log_action

from .models import (
    Enrollment,
    Expense,
    RecordStatus,
    SalaryPayment,
    Student,
    TuitionPayment,
)
from .services import CrmConflict, _check_branch

ZERO = Decimal("0.00")


def _months(start, end):
    y, m = start.year, start.month
    while (y, m) <= (end.year, end.month):
        yield (y, m)
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)


def _enrollments(org, student_id=None, group_id=None, branch_id=None):
    qs = Enrollment.objects.filter(group__organization=org).select_related("group__course", "student")
    if branch_id:
        qs = qs.filter(group__branch_id=branch_id)
    if student_id:
        qs = qs.filter(student_id=student_id)
    if group_id:
        qs = qs.filter(group_id=group_id)
    return qs.order_by("joined_at", "id")


def balances(org, student_id=None, group_id=None, today=None, branch_id=None):
    """{(student_id, group_id): {...}} — hisoblangan, to'langan, qarz."""
    today = today or timezone.localdate()
    prices = defaultdict(dict)  # (student, group) -> {(y, m): narx}
    meta = {}
    for e in _enrollments(org, student_id, group_id, branch_id):
        key = (e.student_id, e.group_id)
        meta[key] = e
        end = min(e.left_at or today, today)
        if e.joined_at > end:
            continue
        price = e.effective_price
        for ym in _months(e.joined_at, end):
            prices[key][ym] = price  # keyingi qabul oldingisini shu oy uchun almashtiradi
    paid_qs = TuitionPayment.objects.filter(organization=org, status=RecordStatus.VALID)
    if student_id:
        paid_qs = paid_qs.filter(student_id=student_id)
    if group_id:
        paid_qs = paid_qs.filter(group_id=group_id)
    if branch_id:
        paid_qs = paid_qs.filter(group__branch_id=branch_id)
    paid = {(r["student"], r["group"]): r["s"] for r in paid_qs.values("student", "group").annotate(s=Sum("amount"))}
    out = {}
    for key in set(meta) | set(paid):
        charged = sum(prices[key].values(), ZERO)
        got = paid.get(key, ZERO)
        e = meta.get(key)
        out[key] = {
            "student": key[0], "group": key[1],
            "group_name": e.group.name if e else "",
            "charged": charged, "paid": got, "balance": got - charged,
            "debt": max(charged - got, ZERO),
        }
    return out


def student_balance(org, student, branch_id=None):
    rows = sorted(balances(org, student_id=student.pk, branch_id=branch_id).values(),
                  key=lambda r: r["group_name"])
    totals = {k: sum((r[k] for r in rows), ZERO) for k in ("charged", "paid", "debt")}
    totals["balance"] = totals["paid"] - totals["charged"]
    return {"student": student.pk, "name": str(student), "groups": rows, "totals": totals}


def debtors(org, group_id=None, q="", min_debt=ZERO, limit=100, branch_id=None):
    rows = [r for r in balances(org, group_id=group_id, branch_id=branch_id).values() if r["debt"] > 0]
    by_student = defaultdict(list)
    for r in rows:
        by_student[r["student"]].append(r)
    students = {s.pk: s for s in Student.objects.filter(pk__in=by_student.keys())}
    out = []
    for sid, items in by_student.items():
        s = students.get(sid)
        if s is None:
            continue
        if q and q.lower() not in f"{s.first_name} {s.last_name} {s.phone}".lower():
            continue
        debt = sum((i["debt"] for i in items), ZERO)
        if debt < min_debt:
            continue
        out.append({"student": sid, "name": str(s), "phone": s.phone, "debt": debt,
                    "groups": sorted(items, key=lambda i: -i["debt"])})
    out.sort(key=lambda r: (-r["debt"], r["name"]))
    return {"count": len(out), "total_debt": sum((r["debt"] for r in out), ZERO), "results": out[:limit]}


# --- To'lovlar -------------------------------------------------------------------


@transaction.atomic
def create_payment(*, organization, user, data, request=None):
    """Qaytaradi (to'lov, yangi_mi). `client_ref` takrorlansa — avvalgisi qaytadi, ikkinchi yozuv yaratilmaydi."""
    student = data["student"]
    group = data["group"]
    if student.organization_id != organization.pk or group.organization_id != organization.pk:
        raise ValidationError({"student": ["O'quvchi yoki guruh topilmadi."]})
    if not Enrollment.objects.filter(student=student, group=group).exists():
        raise ValidationError({"group": ["O'quvchi bu guruhga qabul qilinmagan."]})
    paid_at = data.get("paid_at") or timezone.localdate()
    if paid_at > timezone.localdate():
        raise ValidationError({"paid_at": ["To'lov sanasi kelajakda bo'lmaydi."]})
    ref = data.get("client_ref", "")
    fields = {k: v for k, v in data.items() if k not in ("paid_at", "client_ref")}
    try:
        with transaction.atomic():
            payment = TuitionPayment.objects.create(
                organization=organization, paid_at=paid_at, client_ref=ref, received_by=user, **fields)
    except IntegrityError:
        existing = TuitionPayment.objects.filter(organization=organization, client_ref=ref).first() if ref else None
        if existing is None:
            raise
        if (existing.student_id, existing.group_id, existing.amount) != (student.pk, group.pk, fields["amount"]):
            raise CrmConflict("client_ref_mismatch", "Bu `client_ref` boshqa to'lov uchun ishlatilgan.")
        return existing, False
    log_action(action="tuition_payment.created", organization=organization, actor=user, target=payment,
               metadata={"student": student.pk, "group": group.pk, "amount": str(payment.amount)}, request=request)
    return payment, True


def _void(obj, *, user, reason, action, request=None):
    model = type(obj)
    locked = model.objects.select_for_update().get(pk=obj.pk)
    if locked.status == RecordStatus.VOIDED:
        raise CrmConflict("already_voided", "Bu yozuv allaqachon bekor qilingan.")
    reason = (reason or "").strip()
    if not reason:
        raise ValidationError({"reason": ["Bekor qilish sababini kiriting."]})
    locked.status = RecordStatus.VOIDED
    locked.voided_at = timezone.now()
    locked.voided_by = user
    locked.void_reason = reason
    locked.save(update_fields=["status", "voided_at", "voided_by", "void_reason"])
    log_action(action=action, organization=locked.organization, actor=user, target=locked,
               metadata={"reason": reason, "amount": str(locked.amount)}, request=request)
    return locked


@transaction.atomic
def void_payment(*, payment, user, reason, request=None):
    locked = _void(payment, user=user, reason=reason, action="tuition_payment.voided", request=request)
    from apps.notifications.services import notify_roles, safe_notify
    from apps.organizations.roles import Role

    safe_notify(
        notify_roles, organization=locked.organization, roles=[Role.OWNER, Role.DIRECTOR], exclude=user,
        kind="payment.voided", title="To'lov bekor qilindi", body=f"{locked.amount}: {reason.strip()}"[:500],
        target=locked)
    return locked


# --- Xarajatlar ------------------------------------------------------------------


@transaction.atomic
def create_expense(*, organization, user, data, request=None):
    _check_branch(organization, data.get("branch"))
    if data["spent_at"] > timezone.localdate():
        raise ValidationError({"spent_at": ["Xarajat sanasi kelajakda bo'lmaydi."]})
    obj = Expense.objects.create(organization=organization, created_by=user, **data)
    log_action(action="expense.created", organization=organization, actor=user, target=obj,
               metadata={"amount": str(obj.amount), "category": obj.category}, request=request)
    return obj


@transaction.atomic
def update_expense(*, expense, user, data, request=None):
    expense = Expense.objects.select_for_update().select_related("organization").get(pk=expense.pk)
    if expense.status == RecordStatus.VOIDED:
        raise CrmConflict("already_voided", "Bekor qilingan xarajatni o'zgartirib bo'lmaydi.")
    _check_not_salary(expense)
    if "branch" in data:
        _check_branch(expense.organization, data["branch"])
    if "spent_at" in data and data["spent_at"] > timezone.localdate():
        raise ValidationError({"spent_at": ["Xarajat sanasi kelajakda bo'lmaydi."]})
    for k, v in data.items():
        setattr(expense, k, v)
    expense.save()
    log_action(action="expense.updated", organization=expense.organization, actor=user, target=expense,
               request=request)
    return expense


def _check_not_salary(expense):
    if SalaryPayment.objects.filter(expense=expense).exists():
        raise CrmConflict("managed_by_salary", "Bu xarajat ish haqi to'lovidan hosil bo'lgan: uni ish haqi bo'limida o'zgartiring.")


@transaction.atomic
def void_expense(*, expense, user, reason, request=None):
    _check_not_salary(expense)
    return _void(expense, user=user, reason=reason, action="expense.voided", request=request)


# --- Xulosa ----------------------------------------------------------------------


def summary(org, start, end, branch_id=None):
    pay = TuitionPayment.objects.filter(organization=org, status=RecordStatus.VALID,
                                        paid_at__gte=start, paid_at__lte=end)
    exp = Expense.objects.filter(organization=org, status=RecordStatus.VALID,
                                 spent_at__gte=start, spent_at__lte=end)
    if branch_id:
        pay = pay.filter(group__branch_id=branch_id)
        exp = exp.filter(branch_id=branch_id)
    income = pay.aggregate(total=Sum("amount"), n=Count("id"))
    spent = exp.aggregate(total=Sum("amount"), n=Count("id"))
    income_total = income["total"] or ZERO
    expense_total = spent["total"] or ZERO
    months = defaultdict(lambda: {"income": ZERO, "expense": ZERO})
    for r in pay.annotate(m=TruncMonth("paid_at")).values("m").annotate(s=Sum("amount")):
        months[r["m"].strftime("%Y-%m")]["income"] = r["s"]
    for r in exp.annotate(m=TruncMonth("spent_at")).values("m").annotate(s=Sum("amount")):
        months[r["m"].strftime("%Y-%m")]["expense"] = r["s"]
    return {
        "income": income_total, "income_count": income["n"],
        "expense": expense_total, "expense_count": spent["n"],
        "net": income_total - expense_total,
        "income_by_method": {r["method"]: r["s"] for r in pay.values("method").annotate(s=Sum("amount"))},
        "expense_by_category": {r["category"]: r["s"] for r in exp.values("category").annotate(s=Sum("amount"))},
        "by_month": [dict(month=k, **v, net=v["income"] - v["expense"]) for k, v in sorted(months.items())],
    }
