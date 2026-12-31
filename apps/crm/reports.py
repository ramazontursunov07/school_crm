"""Boshqaruv hisobotlari: umumiy ko'rsatkichlar, filiallar kesimi, mijozlar voronkasi, guruhlar to'lishi.

Filialga ttegishlilik: o'quvchi/mijoz/guruh/xarajat — o'z `branch` maydoni; o'quvchi to'lovi va davomat — guruhning filiali.
Filialsiz yozuvlar (`branch=None`) "umumiy" hisoblanadi va faqat filtrsiz hisobotda ko'rinadi.
Davr (from/to) yangi o'quvchi/mijoz, tushum, xarajat va davomatga qo'llanadi; o'quvchi/guruh sonlari — hozirgi holat.
"""

from collections import defaultdict
from decimal import Decimal

from django.db.models import Count, Sum

from apps.organizations.models import Branch

from . import finance
from .models import (
    Attendance,
    AttendanceStatus,
    Enrollment,
    EnrollmentStatus,
    Expense,
    Group,
    GroupStatus,
    Lead,
    LeadStatus,
    LessonStatus,
    RecordStatus,
    Student,
    StudentStatus,
    TuitionPayment,
    TuitionRefund,
)
from .schedule import summarize

ZERO = Decimal("0.00")


def _counts(qs, field):
    return {r[field]: r["n"] for r in qs.values(field).annotate(n=Count("id"))}


def _by_branch(qs, branch_id, field="branch_id"):
    return qs.filter(**{field: branch_id}) if branch_id else qs


def _money(qs, branch_id, branch_field="group__branch_id", amount="amount"):
    return _by_branch(qs, branch_id, branch_field).aggregate(s=Sum(amount))["s"] or ZERO


def branch_debt(org, branch_id=None):
    rows = finance.balances(org).values()
    if branch_id:
        ids = set(Group.objects.filter(organization=org, branch_id=branch_id).values_list("pk", flat=True))
        rows = [r for r in rows if r["group"] in ids]
    return sum((r["debt"] for r in rows), ZERO)


def overview(org, start, end, branch_id=None, with_finance=False):
    students = _by_branch(Student.objects.filter(organization=org), branch_id)
    by_status = _counts(students, "status")
    new_students = students.filter(created_at__date__gte=start, created_at__date__lte=end).count()
    groups = _by_branch(Group.objects.filter(organization=org), branch_id)
    gstatus = _counts(groups, "status")
    leads = _by_branch(Lead.objects.filter(organization=org), branch_id)
    created = leads.filter(created_at__date__gte=start, created_at__date__lte=end)
    att = _by_branch(Attendance.objects.filter(
        lesson__group__organization=org, lesson__date__gte=start, lesson__date__lte=end,
    ).exclude(lesson__status=LessonStatus.CANCELLED), branch_id, "lesson__group__branch_id")
    data = {
        "students": {"active": by_status.get(StudentStatus.ACTIVE, 0), "paused": by_status.get(StudentStatus.PAUSED, 0),
                     "archived": by_status.get(StudentStatus.ARCHIVED, 0), "new_in_period": new_students},
        "groups": {"active": gstatus.get(GroupStatus.ACTIVE, 0), "planned": gstatus.get(GroupStatus.PLANNED, 0)},
        "leads": {"new_in_period": created.count(),
                  "converted_in_period": created.filter(status=LeadStatus.CONVERTED).count(),
                  "open": leads.filter(status__in=("new", "contacted", "trial")).count()},
        "attendance": summarize(att),
        "finance": None,
    }
    if with_finance:
        pays = TuitionPayment.objects.filter(organization=org, status=RecordStatus.VALID,
                                             paid_at__gte=start, paid_at__lte=end)
        exps = Expense.objects.filter(organization=org, status=RecordStatus.VALID,
                                      spent_at__gte=start, spent_at__lte=end)
        refunds = TuitionRefund.objects.filter(organization=org, status=RecordStatus.VALID,
                                               refunded_at__gte=start, refunded_at__lte=end)
        income, expense = _money(pays, branch_id), _money(exps, branch_id, "branch_id")
        refunded = _money(refunds, branch_id, "payment__group__branch_id")
        data["finance"] = {"income": income, "refunded": refunded, "expense": expense,
                           "net": income - refunded - expense, "debt": branch_debt(org, branch_id)}
    return data


def branches(org, start, end, only_branch=None):
    """Har filial uchun: o'quvchilar, guruhlar, tushum, xarajat, sof natija. `None` — filialsiz (umumiy)."""
    ids = [only_branch] if only_branch else [None] + list(
        Branch.objects.filter(organization=org).order_by("name").values_list("pk", flat=True))
    names = {b.pk: b.name for b in Branch.objects.filter(organization=org)}
    students = _counts(Student.objects.filter(organization=org, status=StudentStatus.ACTIVE), "branch_id")
    groups = _counts(Group.objects.filter(organization=org, status=GroupStatus.ACTIVE), "branch_id")
    pays = TuitionPayment.objects.filter(organization=org, status=RecordStatus.VALID, paid_at__gte=start,
                                         paid_at__lte=end)
    income = {r["group__branch_id"]: r["s"] for r in pays.values("group__branch_id").annotate(s=Sum("amount"))}
    exps = Expense.objects.filter(organization=org, status=RecordStatus.VALID, spent_at__gte=start,
                                  spent_at__lte=end)
    expense = {r["branch_id"]: r["s"] for r in exps.values("branch_id").annotate(s=Sum("amount"))}
    refunds = TuitionRefund.objects.filter(organization=org, status=RecordStatus.VALID,
                                           refunded_at__gte=start, refunded_at__lte=end)
    back = {r["payment__group__branch_id"]: r["s"]
            for r in refunds.values("payment__group__branch_id").annotate(s=Sum("amount"))}
    out = []
    for bid in ids:
        i, e, b = income.get(bid, ZERO), expense.get(bid, ZERO), back.get(bid, ZERO)
        out.append({"branch": bid, "name": names.get(bid, "Umumiy (filialsiz)"),
                    "active_students": students.get(bid, 0), "active_groups": groups.get(bid, 0),
                    "income": i, "refunded": b, "expense": e, "net": i - b - e})
    return out


def lead_funnel(org, start, end, branch_id=None):
    qs = _by_branch(Lead.objects.filter(organization=org, created_at__date__gte=start, created_at__date__lte=end),
                    branch_id)
    total = qs.count()
    by_status = _counts(qs, "status")
    converted = by_status.get(LeadStatus.CONVERTED, 0)
    return {
        "total": total,
        "by_status": {s: by_status.get(s, 0) for s in LeadStatus.values},
        "by_source": _counts(qs, "source"),
        "conversion_rate": round(converted / total * 100, 1) if total else None,
    }


def groups_report(org, start, end, branch_id=None, with_finance=False):
    groups = list(_by_branch(Group.objects.filter(
        organization=org, status__in=(GroupStatus.ACTIVE, GroupStatus.PLANNED)), branch_id)
        .select_related("teacher", "course").order_by("name", "id"))
    counts = {r["group"]: r["n"] for r in Enrollment.objects.filter(
        group__in=groups, status=EnrollmentStatus.ACTIVE).values("group").annotate(n=Count("id"))}
    att = defaultdict(lambda: defaultdict(int))
    for r in Attendance.objects.filter(
            lesson__group__in=groups, lesson__date__gte=start, lesson__date__lte=end,
    ).exclude(lesson__status=LessonStatus.CANCELLED).values("lesson__group", "status").annotate(n=Count("id")):
        att[r["lesson__group"]][r["status"]] = r["n"]
    debts = defaultdict(lambda: ZERO)
    if with_finance:
        for r in finance.balances(org).values():
            debts[r["group"]] += r["debt"]
    out = []
    for g in groups:
        n = counts.get(g.pk, 0)
        a = att[g.pk]
        came = a[AttendanceStatus.PRESENT] + a[AttendanceStatus.LATE]
        denom = came + a[AttendanceStatus.ABSENT]
        out.append({
            "group": g.pk, "name": g.name, "status": g.status, "course": g.course.name,
            "teacher": (g.teacher.get_full_name().strip() or g.teacher.username) if g.teacher_id else None,
            "students": n, "capacity": g.capacity,
            "fill_percent": round(n / g.capacity * 100, 1) if g.capacity else None,
            "attendance_rate": round(came / denom * 100, 1) if denom else None,
            "debt": debts[g.pk] if with_finance else None,
        })
    return out
