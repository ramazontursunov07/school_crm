"""Maktab boshqaruv hisobotlari: umumiy ko'rsatkichlar, sinflar, o'qituvchilar faoliyati, moliya.

Filial: o'quvchi/sinf — o'z `branch` maydoni; to'lov — o'quvchining filiali; xarajat — o'z filiali; xodim — a'zolik filiali.
Filialsiz yozuvlar («umumiy») faqat filtrsiz hisobotda ko'rinadi.
Davr (from/to) darslar, davomat, baholar, tushum va xarajatga qo'llanadi; o'quvchi/sinf/xodim sonlari — hozirgi holat.
Moliyaviy qismlar faqat `finance.report` huquqi borlarga (oldindan tekshiriladi).
"""

from collections import defaultdict
from decimal import Decimal

from django.db.models import Avg, Count, Exists, OuterRef, Sum
from django.utils import timezone

from apps.crm.models import Expense, ExpenseCategory, RecordStatus
from apps.organizations.models import Membership

from . import tuition
from .models import (
    ClassEnrollment,
    EnrollmentStatus,
    JournalLessonStatus,
    SchoolAttendance,
    SchoolAttendanceStatus,
    SchoolClass,
    SchoolGrade,
    SchoolGradeKind,
    SchoolLesson,
    SchoolPayment,
    SchoolPaymentStatus,
    SchoolStudent,
    SchoolStudentStatus,
)
from .staff import person_name, resolve_year

ZERO = Decimal("0.00")
GRADE_KINDS = (SchoolGradeKind.LESSON, SchoolGradeKind.HOMEWORK, SchoolGradeKind.TEST, SchoolGradeKind.EXAM)


def _rate(present, total):
    return round(present * 100 / total, 1) if total else None


def _att_counts(rows):
    c = {s: 0 for s in SchoolAttendanceStatus.values}
    for r in rows:
        c[r["status"]] = r["n"]
    total = sum(c.values())
    return dict(c, total=total, rate=_rate(c["present"] + c["late"], total))


def _lessons(org, start, end, branch_id):
    qs = SchoolLesson.objects.filter(organization=org, date__gte=start, date__lte=end)
    return qs.filter(school_class__branch_id=branch_id) if branch_id else qs


def _classes(org, year, branch_id):
    qs = SchoolClass.objects.filter(organization=org, year=year, is_active=True).select_related("level", "homeroom_teacher")
    return qs.filter(branch_id=branch_id) if branch_id else qs


def _students(org, branch_id):
    qs = SchoolStudent.objects.filter(organization=org)
    return qs.filter(branch_id=branch_id) if branch_id else qs


def _expenses(org, start, end, branch_id):
    qs = Expense.objects.filter(organization=org, status=RecordStatus.VALID, spent_at__gte=start, spent_at__lte=end)
    return qs.filter(branch_id=branch_id) if branch_id else qs


def _payments(org, start, end, branch_id, status=SchoolPaymentStatus.VALID):
    qs = SchoolPayment.objects.filter(organization=org, status=status, paid_on__gte=start, paid_on__lte=end)
    return qs.filter(student__branch_id=branch_id) if branch_id else qs


def receivable(org, branch_id=None, now=None):
    """Hozirgi jami qarz (shartnomalar bo'yicha hisoblanadi, saqlanmaydi)."""
    rows = tuition.debtors(org, now=now)
    if branch_id:
        ids = set(_students(org, branch_id).values_list("pk", flat=True))
        rows = [r for r in rows if r["student"] in ids]
    return sum((r["debt"] for r in rows), ZERO), len(rows)


# --- Umumiy ko'rsatkichlar -------------------------------------------------------------


def overview(org, start, end, branch_id=None, with_finance=False):
    year = resolve_year(org)
    students = _students(org, branch_id)
    by_status = {s: 0 for s in SchoolStudentStatus.values}
    by_status.update({r["status"]: r["n"] for r in students.values("status").annotate(n=Count("id"))})
    classes = list(_classes(org, year, branch_id)) if year else []
    enrolled = {r["school_class_id"]: r["n"] for r in ClassEnrollment.objects.filter(
        school_class__in=classes, status=EnrollmentStatus.ACTIVE).values("school_class_id").annotate(n=Count("id"))}
    capped = [c for c in classes if c.capacity]
    capacity = sum(c.capacity for c in capped)
    capped_enrolled = sum(enrolled.get(c.pk, 0) for c in capped)
    lessons = _lessons(org, start, end, branch_id)
    lesson_counts = {s: 0 for s in JournalLessonStatus.values}
    lesson_counts.update({r["status"]: r["n"] for r in lessons.values("status").annotate(n=Count("id"))})
    unclosed = lessons.filter(status=JournalLessonStatus.SCHEDULED, date__lt=timezone.localdate()).count()
    att = SchoolAttendance.objects.filter(lesson__in=lessons.filter(status=JournalLessonStatus.HELD))
    members = Membership.objects.filter(organization=org, is_active=True)
    if branch_id:
        members = members.filter(branch_id=branch_id)
    data = {
        "year": {"id": year.pk, "name": year.name} if year else None,
        "students": {"total": sum(by_status.values()), "by_status": by_status,
                     "new_in_period": students.filter(joined_on__gte=start, joined_on__lte=end).count()},
        "classes": {"count": len(classes), "enrolled": sum(enrolled.get(c.pk, 0) for c in classes),
                    "capacity": capacity, "fill_percent": _rate(capped_enrolled, capacity),
                    "without_students": sum(1 for c in classes if not enrolled.get(c.pk))},
        "lessons": {"held": lesson_counts["held"], "cancelled": lesson_counts["cancelled"],
                    "scheduled": lesson_counts["scheduled"], "unclosed_past": unclosed},
        "attendance": _att_counts(att.values("status").annotate(n=Count("id"))),
        "staff": {r["role"]: r["n"] for r in members.values("role").annotate(n=Count("id"))},
    }
    if with_finance:
        income = _payments(org, start, end, branch_id).aggregate(s=Sum("amount"))["s"] or ZERO
        expenses = _expenses(org, start, end, branch_id)
        spent = expenses.aggregate(s=Sum("amount"))["s"] or ZERO
        salaries = expenses.filter(category=ExpenseCategory.SALARY).aggregate(s=Sum("amount"))["s"] or ZERO
        debt, debtors = receivable(org, branch_id)
        data["finance"] = {"income": income, "expenses": spent, "salaries": salaries, "net": income - spent,
                           "receivable": debt, "debtors": debtors}
    return data


# --- Sinflar -----------------------------------------------------------------------------


def classes_report(org, start, end, branch_id=None, year=None):
    year = year or resolve_year(org)
    if year is None:
        return []
    classes = list(_classes(org, year, branch_id))
    ids = [c.pk for c in classes]
    enrolled = {r["school_class_id"]: r["n"] for r in ClassEnrollment.objects.filter(
        school_class_id__in=ids, status=EnrollmentStatus.ACTIVE).values("school_class_id").annotate(n=Count("id"))}
    lessons = defaultdict(dict)
    for r in SchoolLesson.objects.filter(school_class_id__in=ids, date__gte=start, date__lte=end
                                         ).values("school_class_id", "status").annotate(n=Count("id")):
        lessons[r["school_class_id"]][r["status"]] = r["n"]
    att = defaultdict(list)
    for r in SchoolAttendance.objects.filter(
            lesson__school_class_id__in=ids, lesson__date__gte=start, lesson__date__lte=end,
            lesson__status=JournalLessonStatus.HELD).values("lesson__school_class_id", "status").annotate(n=Count("id")):
        att[r["lesson__school_class_id"]].append(r)
    grades = {r["assignment__school_class_id"]: r for r in SchoolGrade.objects.filter(
        assignment__school_class_id__in=ids, date__gte=start, date__lte=end, kind__in=GRADE_KINDS
    ).values("assignment__school_class_id").annotate(avg=Avg("value"), n=Count("id"))}
    out = []
    for c in classes:
        n = enrolled.get(c.pk, 0)
        g = grades.get(c.pk)
        out.append({
            "school_class": c.pk, "name": c.name, "branch": c.branch_id,
            "homeroom_teacher": person_name(c.homeroom_teacher) if c.homeroom_teacher else None,
            "students": n, "capacity": c.capacity, "fill_percent": _rate(n, c.capacity) if c.capacity else None,
            "lessons_held": lessons[c.pk].get("held", 0), "lessons_cancelled": lessons[c.pk].get("cancelled", 0),
            "attendance_rate": _att_counts(att[c.pk])["rate"],
            "grades_count": g["n"] if g else 0,
            "average_grade": round(Decimal(g["avg"]), 2) if g else None,
        })
    return out


# --- O'qituvchilar faoliyati ---------------------------------------------------------------


def teachers_report(org, start, end, branch_id=None):
    """Davr uchun o'qituvchilar: o'tkazilgan/bekor/yopilmagan darslar, almashtirishlar, davomatsiz o'tkazilgan darslar.

    «O'tkazilgan» ish haqi hisobidagi (`per_lesson`) dars soni bilan bir xil: darsni haqiqatda o'tkazgan o'qituvchiga yoziladi."""
    lessons = _lessons(org, start, end, branch_id).select_related("teacher", "assignment__teacher")
    has_att = SchoolAttendance.objects.filter(lesson_id=OuterRef("pk"))
    today = timezone.localdate()
    rows = {}

    def row(user):
        return rows.setdefault(user.pk, {
            "teacher": user.pk, "teacher_name": person_name(user), "held": 0, "cancelled": 0, "unclosed_past": 0,
            "substituted_for_others": 0, "replaced_by_others": 0, "held_without_attendance": 0})

    for les in lessons.annotate(has_att=Exists(has_att)):
        actual, assigned = les.teacher, les.assignment.teacher
        owner = actual if les.status == JournalLessonStatus.HELD else (actual or assigned)
        if owner is None:
            continue
        r = row(owner)
        if les.status == JournalLessonStatus.HELD:
            r["held"] += 1
            r["held_without_attendance"] += 0 if les.has_att else 1
        elif les.status == JournalLessonStatus.CANCELLED:
            r["cancelled"] += 1
        elif les.date < today:
            r["unclosed_past"] += 1
        if actual and assigned and actual.pk != assigned.pk:
            r["substituted_for_others"] += 1
            row(assigned)["replaced_by_others"] += 1
    return sorted(rows.values(), key=lambda r: (-r["held"], r["teacher_name"].lower()))


# --- Moliya --------------------------------------------------------------------------------


def finance_report(org, start, end, branch_id=None):
    pays = _payments(org, start, end, branch_id)
    total = pays.aggregate(s=Sum("amount"), n=Count("id"))
    by_method = {r["method"]: r["s"] for r in pays.values("method").annotate(s=Sum("amount"))}
    income_month, expense_month = defaultdict(Decimal), defaultdict(Decimal)
    for r in pays.values("paid_on", "amount"):
        income_month[r["paid_on"].strftime("%Y-%m")] += r["amount"]
    exp = _expenses(org, start, end, branch_id)
    by_category = {r["category"]: r["s"] for r in exp.values("category").annotate(s=Sum("amount"))}
    for r in exp.values("spent_at", "amount"):
        expense_month[r["spent_at"].strftime("%Y-%m")] += r["amount"]
    spent = sum(by_category.values(), ZERO)
    months = sorted(set(income_month) | set(expense_month))
    voided = _payments(org, start, end, branch_id, SchoolPaymentStatus.VOIDED).aggregate(s=Sum("amount"))["s"] or ZERO
    debt, debtors = receivable(org, branch_id)
    income = total["s"] or ZERO
    return {
        "income": {"total": income, "count": total["n"], "by_method": by_method, "voided_total": voided},
        "expenses": {"total": spent, "by_category": by_category},
        "salaries_paid": by_category.get(ExpenseCategory.SALARY, ZERO),
        "net": income - spent,
        "months": [{"month": m, "income": income_month[m], "expenses": expense_month[m],
                    "net": income_month[m] - expense_month[m]} for m in months],
        "receivable": {"total": debt, "debtors": debtors},
    }
