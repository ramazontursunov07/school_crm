"""Uy vazifalari va imtihonlar (nazorat ishlari).

Uy vazifasi: sinf+fan uchun muddat bilan; o'quvchilar bo'yicha holat (topshirdi/kech/topshirmadi/sababli) va ixtiyoriy baho.
Imtihon: sana, ixtiyoriy dars vaqti/xona; natijalar — baho (jurnal bilan umumiy `SchoolGrade`) yoki qatnashmadi/sababli.
Qoidalar: o'qituvchi faqat o'z fanida yozadi; bir sinfda bir kunda bitta oraliq/yakuniy imtihon, nazorat ishi esa ko'pi bilan ikkita (`exam_day_busy`);
natijasi bor imtihon/uy vazifasini o'chirib, imtihonni boshqa sanaga ko'chirib bo'lmaydi.
"""

from django.db import transaction
from rest_framework.exceptions import ValidationError

from apps.audit.services import log_action

from . import journal
from .models import (
    ClassEnrollment,
    Holiday,
    SchoolExam,
    SchoolExamKind,
    SchoolExamResult,
    SchoolExamResultStatus,
    SchoolGradeKind,
    SchoolHomework,
    SchoolHomeworkResult,
    SchoolHomeworkStatus,
    TeachingAssignment,
)
from .services import SchoolConflict, _changes
from .timetable import _lock_org

MAX_TESTS_PER_DAY = 2


def _assignment(org, pk, role, user):
    a = TeachingAssignment.objects.select_related("school_class__year", "subject").filter(
        organization=org, pk=getattr(pk, "pk", pk)).first()
    if a is None:
        raise ValidationError({"assignment": ["Biriktirish topilmadi."]})
    journal._check_actor(role, user, a.teacher_id)
    if not a.school_class.is_active:
        raise SchoolConflict("class_inactive", "Nofaol sinf uchun yozib bo'lmaydi.")
    return a


def _in_year(year, d, field):
    if not (year.start_date <= d <= year.end_date):
        raise ValidationError({field: ["Sana sinfning o'quv yili ichida bo'lishi kerak."]})


# --- Uy vazifalari ---------------------------------------------------------------------------------


@transaction.atomic
def create_homework(*, organization, user, role, assignment, title, description="", assigned_date=None, due_date,
                    lesson=None, request=None):
    a = _assignment(organization, assignment, role, user)
    assigned_date = assigned_date or journal.today()
    if due_date < assigned_date:
        raise ValidationError({"due_date": ["Topshirish muddati berilgan sanadan oldin bo'lmasin."]})
    year = a.school_class.year
    _in_year(year, assigned_date, "assigned_date")
    _in_year(year, due_date, "due_date")
    if lesson is not None and (lesson.organization_id != organization.pk or lesson.assignment_id != a.pk):
        raise ValidationError({"lesson": ["Dars bu fan/sinfga tegishli emas."]})
    obj = SchoolHomework.objects.create(
        organization=organization, year=year, school_class=a.school_class, assignment=a, lesson=lesson, title=title,
        description=description, assigned_date=assigned_date, due_date=due_date, created_by=user)
    log_action(action="homework.created", organization=organization, actor=user, target=obj,
               metadata={"class": a.school_class.name, "subject": a.subject.name, "due": str(due_date)},
               request=request)
    return obj


@transaction.atomic
def update_homework(*, homework, user, role, data, request=None):
    obj = SchoolHomework.objects.select_for_update().select_related("assignment", "year").get(pk=homework.pk)
    journal._check_actor(role, user, obj.assignment.teacher_id)
    due = data.get("due_date", obj.due_date)
    if due < obj.assigned_date:
        raise ValidationError({"due_date": ["Topshirish muddati berilgan sanadan oldin bo'lmasin."]})
    _in_year(obj.year, due, "due_date")
    changes = _changes(obj, data)
    for k, v in data.items():
        setattr(obj, k, v)
    obj.save()
    log_action(action="homework.updated", organization=obj.organization, actor=user, target=obj, metadata=changes,
               request=request)
    return obj


@transaction.atomic
def delete_homework(*, homework, user, role, request=None):
    obj = SchoolHomework.objects.select_for_update().select_related("assignment").get(pk=homework.pk)
    journal._check_actor(role, user, obj.assignment.teacher_id)
    if obj.results.exists():
        raise SchoolConflict("homework_has_results", "Natijalari kiritilgan uy vazifasini o'chirib bo'lmaydi.")
    log_action(action="homework.deleted", organization=obj.organization, actor=user, target=obj,
               metadata={"title": obj.title}, request=request)
    obj.delete()


def homework_roster(hw):
    return journal.roster(hw.school_class, min(hw.due_date, journal.today()))


def _grade_for(*, org, user, role, assignment, student, kind, date, value, letter, comment, existing, **link):
    if existing is not None:
        return journal.update_grade(grade=existing, user=user, role=role, value=value, letter=letter,
                                    comment=comment or None)
    return journal.add_grade(organization=org, user=user, role=role, assignment=assignment, student=student,
                             kind=kind, date=date, value=value, letter=letter, comment=comment, **link)


@transaction.atomic
def mark_homework(*, homework, user, role, records, default_status=None, request=None):
    """`records`: [{student, status, note, value?, letter?}]. Baho berilsa, jurnaldagi baholar bilan umumiy yoziladi."""
    hw = SchoolHomework.objects.select_for_update().select_related("assignment", "school_class",
                                                                   "organization").get(pk=homework.pk)
    journal._check_actor(role, user, hw.assignment.teacher_id)
    students = {s.pk: s for s in homework_roster(hw)}
    seen = set()
    for r in records:
        sid = r["student"].pk
        if sid in seen:
            raise ValidationError({"records": ["Bir o'quvchi ikki marta kiritilgan."]})
        seen.add(sid)
        if sid not in students:
            raise ValidationError({"records": [f"{r['student'].full_name} bu sinfda emas."]})
    existing = {x.student_id: x for x in SchoolHomeworkResult.objects.select_related("grade").filter(homework=hw)}
    for r in records:
        sid = r["student"].pk
        res = existing.get(sid) or SchoolHomeworkResult(homework=hw, student_id=sid)
        res.status, res.note, res.checked_by = r["status"], r.get("note", ""), user
        value, letter = r.get("value"), r.get("letter")
        if value is not None or letter is not None:
            res.grade = _grade_for(org=hw.organization, user=user, role=role, assignment=hw.assignment,
                                   student=r["student"], kind=SchoolGradeKind.HOMEWORK, date=journal.today(),
                                   value=value, letter=letter, comment=hw.title, existing=res.grade)
        res.save()
        existing[sid] = res
    if default_status:
        for sid in students:
            if sid not in existing:
                existing[sid] = SchoolHomeworkResult.objects.create(homework=hw, student_id=sid,
                                                                    status=default_status, checked_by=user)
    log_action(action="homework.checked", organization=hw.organization, actor=user, target=hw,
               metadata={"records": len(records), "default": default_status or ""}, request=request)
    return [(s, existing.get(s.pk)) for s in students.values()]


def student_homework(*, student, year, status=None):
    """O'quvchi sinfidagi uy vazifalari va uning holati (ota-ona/mobil uchun)."""
    e = ClassEnrollment.objects.filter(student=student, year=year).order_by("-joined_on").first()
    if e is None:
        return []
    results = {r.homework_id: r for r in SchoolHomeworkResult.objects.filter(student=student, homework__year=year)
               .select_related("grade")}
    out = []
    for hw in SchoolHomework.objects.filter(school_class=e.school_class).select_related("assignment__subject"):
        r = results.get(hw.pk)
        st = r.status if r else SchoolHomeworkStatus.PENDING
        if status and st != status:
            continue
        out.append({"homework": hw, "status": st, "note": r.note if r else "", "grade": r.grade if r else None})
    return out


# --- Imtihonlar ------------------------------------------------------------------------------------------


def _check_exam_slot(org, school_class, kind, date, exclude_pk=None):
    if Holiday.objects.filter(organization=org, start_date__lte=date, end_date__gte=date).exists():
        raise SchoolConflict("holiday", "Bu kun dam olish kuni.")
    same = SchoolExam.objects.filter(school_class=school_class, date=date)
    if exclude_pk:
        same = same.exclude(pk=exclude_pk)
    if kind == SchoolExamKind.TEST:
        if same.filter(kind=SchoolExamKind.TEST).count() >= MAX_TESTS_PER_DAY or same.exclude(
                kind=SchoolExamKind.TEST).exists():
            raise SchoolConflict("exam_day_busy", "Bu kunda sinfda boshqa imtihon/nazorat ishlari yetarli.")
    elif same.exists():
        raise SchoolConflict("exam_day_busy", "Bu kunda sinfda boshqa imtihon/nazorat ishi bor.")


def _check_exam_refs(org, period, classroom):
    if period is not None and period.organization_id != org.pk:
        raise ValidationError({"period": ["Dars vaqti topilmadi."]})
    if classroom is not None and classroom.organization_id != org.pk:
        raise ValidationError({"classroom": ["Xona topilmadi."]})


@transaction.atomic
def create_exam(*, organization, user, role, assignment, kind, title, date, period=None, classroom=None,
                duration_minutes=None, request=None):
    org = _lock_org(organization)
    a = _assignment(org, assignment, role, user)
    _in_year(a.school_class.year, date, "date")
    _check_exam_refs(org, period, classroom)
    _check_exam_slot(org, a.school_class, kind, date)
    obj = SchoolExam.objects.create(
        organization=org, year=a.school_class.year, school_class=a.school_class, assignment=a, kind=kind,
        title=title, date=date, period=period, classroom=classroom, duration_minutes=duration_minutes,
        created_by=user)
    log_action(action="exam.created", organization=org, actor=user, target=obj,
               metadata={"class": a.school_class.name, "subject": a.subject.name, "date": str(date), "kind": kind},
               request=request)
    return obj


@transaction.atomic
def update_exam(*, exam, user, role, data, request=None):
    org = _lock_org(exam.organization)
    obj = SchoolExam.objects.select_related("assignment", "school_class", "year").get(pk=exam.pk)
    journal._check_actor(role, user, obj.assignment.teacher_id)
    date, kind = data.get("date", obj.date), data.get("kind", obj.kind)
    if (date != obj.date or kind != obj.kind) and obj.results.exists():
        raise SchoolConflict("exam_has_results", "Natijalari kiritilgan imtihonning sanasi/turini o'zgartirib bo'lmaydi.")
    _in_year(obj.year, date, "date")
    _check_exam_refs(org, data.get("period"), data.get("classroom"))
    if date != obj.date or kind != obj.kind:
        _check_exam_slot(org, obj.school_class, kind, date, exclude_pk=obj.pk)
    changes = _changes(obj, data)
    for k, v in data.items():
        setattr(obj, k, v)
    obj.save()
    log_action(action="exam.updated", organization=org, actor=user, target=obj, metadata=changes, request=request)
    return obj


@transaction.atomic
def delete_exam(*, exam, user, role, request=None):
    org = _lock_org(exam.organization)
    obj = SchoolExam.objects.select_related("assignment").get(pk=exam.pk)
    journal._check_actor(role, user, obj.assignment.teacher_id)
    if obj.results.exists() or obj.grades.exists():
        raise SchoolConflict("exam_has_results", "Natijalari kiritilgan imtihonni o'chirib bo'lmaydi.")
    log_action(action="exam.deleted", organization=org, actor=user, target=obj, metadata={"title": obj.title},
               request=request)
    obj.delete()


def exam_roster(exam):
    return journal.roster(exam.school_class, exam.date)


@transaction.atomic
def record_exam_results(*, exam, user, role, records, request=None):
    """`records`: [{student, status, value?, letter?, comment}]. `graded` — baho majburiy; boshqa holatda baho olib tashlanadi."""
    ex = SchoolExam.objects.select_for_update().select_related("assignment", "school_class",
                                                               "organization").get(pk=exam.pk)
    journal._check_actor(role, user, ex.assignment.teacher_id)
    if ex.date > journal.today():
        raise SchoolConflict("exam_not_held", "Hali o'tkazilmagan imtihonga natija kiritib bo'lmaydi.")
    students = {s.pk: s for s in exam_roster(ex)}
    seen = set()
    for r in records:
        sid = r["student"].pk
        if sid in seen:
            raise ValidationError({"records": ["Bir o'quvchi ikki marta kiritilgan."]})
        seen.add(sid)
        if sid not in students:
            raise ValidationError({"records": [f"{r['student'].full_name} imtihon kuni sinfda emas."]})
    existing = {x.student_id: x for x in SchoolExamResult.objects.select_related("grade").filter(exam=ex)}
    kind = SchoolGradeKind.TEST if ex.kind == SchoolExamKind.TEST else SchoolGradeKind.EXAM
    for r in records:
        sid = r["student"].pk
        res = existing.get(sid) or SchoolExamResult(exam=ex, student_id=sid)
        res.status, res.comment = r["status"], r.get("comment", "")
        if r["status"] == SchoolExamResultStatus.GRADED:
            if r.get("value") is None and r.get("letter") is None:
                raise ValidationError({"records": [f"{r['student'].full_name}: bahoni kiriting."]})
            res.grade = _grade_for(org=ex.organization, user=user, role=role, assignment=ex.assignment,
                                   student=r["student"], kind=kind, date=ex.date, value=r.get("value"),
                                   letter=r.get("letter"), comment=r.get("comment", ""), existing=res.grade, exam=ex)
        elif res.grade is not None:
            old, res.grade = res.grade, None
            res.save()
            journal.delete_grade(grade=old, user=user, role=role)
        res.save()
        existing[sid] = res
    log_action(action="exam.results", organization=ex.organization, actor=user, target=ex,
               metadata={"records": len(records)}, request=request)
    return [(s, existing.get(s.pk)) for s in students.values()]
