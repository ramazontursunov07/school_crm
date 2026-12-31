"""Elektron jurnal: aniq sanali darslar, davomat va baholar.

- Darslar haftalik jadvaldan (bayramlar hisobga olingan) yaratiladi yoki qo'shimcha dars sifatida qo'shiladi.
- O'qituvchi faqat o'zining (yoki o'zi almashtirgan) darsi va fanida yozadi; direktor/administrator/egasi — hammasida.
- Kelajakdagi dars uchun davomat va baho yozilmaydi; bekor qilingan darsga yozib bo'lmaydi.
- O'quvchi darsning sanasida sinfda bo'lishi shart (ro'yxatga olish tarixi bo'yicha).
- Davomat va baholar uchun yozuvlar bazadagi noyoblik cheklovlari bilan himoyalangan; dars qatori qulflanadi.
"""

from collections import defaultdict
from datetime import timedelta
from decimal import ROUND_HALF_UP, Decimal

from django.db import IntegrityError, transaction
from django.db.models import Q
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied, ValidationError

from apps.audit.services import log_action
from apps.organizations.models import Membership
from apps.organizations.roles import Role

from . import presets
from .models import (
    ClassEnrollment,
    Holiday,
    JournalLessonStatus,
    SchoolAttendance,
    SchoolAttendanceChange,
    SchoolAttendanceStatus,
    SchoolGrade,
    SchoolGradeChange,
    SchoolGradeKind,
    SchoolLesson,
    TeachingAssignment,
    Term,
)
from .services import SchoolConflict, _changes, _lock_org, get_settings
from .timetable import schedule_range

AVG_KINDS = (SchoolGradeKind.LESSON, SchoolGradeKind.HOMEWORK, SchoolGradeKind.TEST, SchoolGradeKind.EXAM)
Q2 = Decimal("0.01")


def today():
    return timezone.localdate()


def _deny():
    raise PermissionDenied("Siz faqat o'z fan va darslaringizda yoza olasiz.", code="not_your_lesson")


def _check_actor(role, user, *teacher_ids):
    """O'qituvchi roli faqat o'ziga tegishli (biriktirilgan yoki almashtirgan) darsda yoza oladi."""
    if role == Role.TEACHER and user.pk not in {t for t in teacher_ids if t}:
        _deny()


# --- Darslar ----------------------------------------------------------------------------------


@transaction.atomic
def generate_lessons(*, organization, user, start, end, school_class=None, branch_id=None, request=None):
    """Jadvaldan sanalar oralig'iga darslar yaratadi (bayramlar va o'quv yili tashqarisi o'tkazib yuboriladi).
    Takroriy chaqiruv xavfsiz: mavjud darslarga tegmaydi. Qaytaradi: yaratilganlar soni."""
    _lock_org(organization)
    days = schedule_range(organization=organization, start=start, end=end, school_class=school_class,
                          branch_id=branch_id)
    have = set(SchoolLesson.objects.filter(organization=organization, date__gte=start, date__lte=end)
               .values_list("school_class_id", "date", "period_id"))
    new = []
    for day in days:
        for e in day["lessons"]:
            key = (e.school_class_id, day["date"], e.period_id)
            if key in have:
                continue
            have.add(key)
            new.append(SchoolLesson(organization=organization, year_id=e.year_id, school_class_id=e.school_class_id,
                                    assignment_id=e.assignment_id, entry=e, date=day["date"], period_id=e.period_id,
                                    classroom_id=e.classroom_id, teacher_id=e.assignment.teacher_id))
    SchoolLesson.objects.bulk_create(new)
    log_action(action="lessons.generated", organization=organization, actor=user, target=organization,
               metadata={"from": str(start), "to": str(end), "created": len(new)}, request=request)
    return len(new)


def _teacher_busy(org, teacher_id, date, period, exclude_pk=None):
    qs = SchoolLesson.objects.filter(organization=org, teacher_id=teacher_id, date=date, period=period).exclude(
        status=JournalLessonStatus.CANCELLED)
    if exclude_pk:
        qs = qs.exclude(pk=exclude_pk)
    return qs.select_related("school_class__level").first()


@transaction.atomic
def create_lesson(*, organization, user, assignment, date, period, topic="", classroom=None, request=None):
    """Jadvaldan tashqari qo'shimcha dars."""
    org = _lock_org(organization)
    a = TeachingAssignment.objects.select_related("school_class__year", "school_class__level", "subject").filter(
        organization=org, pk=getattr(assignment, "pk", assignment)).first()
    if a is None:
        raise ValidationError({"assignment": ["Biriktirish topilmadi."]})
    c = a.school_class
    if period.organization_id != org.pk:
        raise ValidationError({"period": ["Dars vaqti topilmadi."]})
    if classroom is not None and classroom.organization_id != org.pk:
        raise ValidationError({"classroom": ["Xona topilmadi."]})
    if not (c.year.start_date <= date <= c.year.end_date):
        raise ValidationError({"date": ["Sana sinfning o'quv yili ichida bo'lishi kerak."]})
    if Holiday.objects.filter(organization=org, start_date__lte=date, end_date__gte=date).exists():
        raise SchoolConflict("holiday", "Bu kun dam olish kuni.")
    if SchoolLesson.objects.filter(school_class=c, date=date, period=period).exists():
        raise SchoolConflict("lesson_exists", "Sinfda bu sana va vaqtda dars allaqachon bor.")
    busy = _teacher_busy(org, a.teacher_id, date, period)
    if busy:
        raise SchoolConflict("teacher_busy", f"O'qituvchi bu vaqtda {busy.school_class.name} sinfida dars beradi.")
    try:
        with transaction.atomic():
            obj = SchoolLesson.objects.create(organization=org, year=c.year, school_class=c, assignment=a, date=date,
                                              period=period, classroom=classroom, teacher_id=a.teacher_id,
                                              topic=topic)
    except IntegrityError:
        raise SchoolConflict("lesson_exists", "Sinfda bu sana va vaqtda dars allaqachon bor.")
    log_action(action="lesson.created", organization=org, actor=user, target=obj,
               metadata={"class": c.name, "subject": a.subject.name, "date": str(date)}, request=request)
    return obj


@transaction.atomic
def update_lesson(*, lesson, user, role, data, request=None):
    org = _lock_org(lesson.organization)
    obj = SchoolLesson.objects.select_for_update().select_related("assignment", "period").get(pk=lesson.pk)
    _check_actor(role, user, obj.teacher_id, obj.assignment.teacher_id)
    if "teacher" in data:
        if role == Role.TEACHER:
            _deny()  # almashtirishni faqat boshqaruvchi belgilaydi
        t = data["teacher"]
        if t is not None and not Membership.objects.filter(
                user=t, organization=org, is_active=True,
                role__in=(Role.TEACHER, Role.DIRECTOR, Role.OWNER)).exists():
            raise ValidationError({"teacher": ["Bu foydalanuvchi tashkilotning faol o'qituvchisi emas."]})
        data = dict(data)
        data["teacher"] = t or obj.assignment.teacher
        busy = _teacher_busy(org, data["teacher"].pk, obj.date, obj.period, exclude_pk=obj.pk)
        if busy:
            raise SchoolConflict("teacher_busy", f"O'qituvchi bu vaqtda {busy.school_class.name} sinfida band.")
    new_status = data.get("status", obj.status)
    if new_status == JournalLessonStatus.CANCELLED and obj.attendance.exists():
        raise SchoolConflict("lesson_has_records", "Davomat yozilgan darsni bekor qilib bo'lmaydi.")
    if new_status == JournalLessonStatus.CANCELLED and obj.grades.exists():
        raise SchoolConflict("lesson_has_records", "Baho qo'yilgan darsni bekor qilib bo'lmaydi.")
    if new_status != JournalLessonStatus.CANCELLED and "cancel_reason" not in data:
        data = dict(data)
        data["cancel_reason"] = ""
    changes = _changes(obj, data)
    for k, v in data.items():
        setattr(obj, k, v)
    obj.save()
    log_action(action="lesson.updated", organization=org, actor=user, target=obj, metadata=changes, request=request)
    return obj


@transaction.atomic
def delete_lesson(*, lesson, user, request=None):
    org = _lock_org(lesson.organization)
    obj = SchoolLesson.objects.get(pk=lesson.pk)
    if obj.attendance.exists() or obj.grades.exists():
        raise SchoolConflict("lesson_has_records", "Davomat yoki bahosi bor darsni o'chirib bo'lmaydi.")
    log_action(action="lesson.deleted", organization=org, actor=user, target=obj,
               metadata={"date": str(obj.date)}, request=request)
    obj.delete()


# --- Davomat --------------------------------------------------------------------------------------


def roster(lesson_or_class, on_date=None):
    """Sana bo'yicha sinfdagi o'quvchilar (ro'yxatga olish tarixi bo'yicha)."""
    school_class, d = (lesson_or_class.school_class, lesson_or_class.date) if on_date is None else (
        lesson_or_class, on_date)
    return [e.student for e in ClassEnrollment.objects.filter(school_class=school_class, joined_on__lte=d).filter(
        Q(left_on__isnull=True) | Q(left_on__gte=d)).select_related("student").order_by(
        "student__last_name", "student__first_name", "student_id")]


def _lock_lesson(lesson):
    return SchoolLesson.objects.select_for_update().select_related(
        "assignment", "school_class", "organization").get(pk=lesson.pk)


def _check_writable(lesson):
    if lesson.status == JournalLessonStatus.CANCELLED:
        raise SchoolConflict("lesson_cancelled", "Bekor qilingan darsga yozib bo'lmaydi.")
    if lesson.date > today():
        raise SchoolConflict("lesson_in_future", "Kelajakdagi darsga davomat yoki baho yozib bo'lmaydi.")


@transaction.atomic
def mark_attendance(*, lesson, user, role, records, default_status=None, request=None):
    """`records`: [{student, status, note}]. `default_status` — ro'yxatda yo'q o'quvchilarga (faqat hali belgilanmaganlarga)."""
    obj = _lock_lesson(lesson)
    _check_actor(role, user, obj.teacher_id, obj.assignment.teacher_id)
    _check_writable(obj)
    students = {s.pk: s for s in roster(obj)}
    seen = set()
    for r in records:
        sid = r["student"].pk
        if sid in seen:
            raise ValidationError({"records": ["Bir o'quvchi ikki marta kiritilgan."]})
        seen.add(sid)
        if sid not in students:
            raise ValidationError({"records": [f"{r['student'].full_name} bu sanada sinfda emas."]})
    existing = {a.student_id: a for a in SchoolAttendance.objects.filter(lesson=obj)}
    newly_absent = []
    for r in records:
        sid = r["student"].pk
        a = existing.get(sid)
        if r["status"] == SchoolAttendanceStatus.ABSENT and (a is None or a.status != r["status"]):
            newly_absent.append(sid)
        note = r.get("note", "")
        if a is None or a.status != r["status"] or a.note != note:
            SchoolAttendanceChange.objects.create(
                lesson=obj, student_id=sid, changed_by=user, old_status=a.status if a else "",
                new_status=r["status"], old_note=a.note if a else "", new_note=note)
        if a is None:
            a = SchoolAttendance(lesson=obj, student_id=sid)
        a.status, a.note, a.marked_by = r["status"], note, user
        a.save()
        existing[sid] = a
    if default_status:
        for sid in students:
            if sid not in existing:
                a = SchoolAttendance.objects.create(lesson=obj, student_id=sid, status=default_status, marked_by=user)
                SchoolAttendanceChange.objects.create(lesson=obj, student_id=sid, changed_by=user,
                                                      new_status=default_status)
                existing[sid] = a
                if default_status == SchoolAttendanceStatus.ABSENT:
                    newly_absent.append(sid)
    if obj.status == JournalLessonStatus.SCHEDULED:
        obj.status = JournalLessonStatus.HELD
        obj.save(update_fields=["status", "updated_at"])
    log_action(action="attendance.marked", organization=obj.organization, actor=user, target=obj,
               metadata={"records": len(records), "default": default_status or ""}, request=request)
    if newly_absent and obj.date >= today() - timedelta(days=1):  # eski darsni qayta belgilash ota-onani bezovta qilmasin
        from apps.notifications.events import absence_alerts

        absence_alerts(lesson=obj, student_ids=newly_absent)
    return [(s, existing.get(s.pk)) for s in students.values()]


def attendance_summary(*, organization, school_class, start, end):
    """Sinf bo'yicha davomat: har o'quvchi uchun holatlar soni va qatnashish foizi (o'tkazilgan darslar bo'yicha)."""
    rows = SchoolAttendance.objects.filter(
        lesson__organization=organization, lesson__school_class=school_class, lesson__date__gte=start,
        lesson__date__lte=end).exclude(lesson__status=JournalLessonStatus.CANCELLED).select_related("student")
    acc = {}
    for a in rows:
        d = acc.setdefault(a.student_id, {"student": a.student_id, "student_name": a.student.full_name,
                                          "present": 0, "absent": 0, "late": 0, "excused": 0})
        d[a.status] += 1
    out = []
    for d in acc.values():
        total = d["present"] + d["absent"] + d["late"] + d["excused"]
        d["total"] = total
        d["attendance_rate"] = float((Decimal(d["present"] + d["late"]) * 100 / total).quantize(Q2,
                                                                                               ROUND_HALF_UP)) if total else None
        out.append(d)
    return sorted(out, key=lambda d: d["student_name"])


# --- Baholar -----------------------------------------------------------------------------------------


def resolve_value(scale, value, letter):
    """Shkalaga ko'ra bahoni tekshiradi. Qaytaradi: (Decimal qiymat, harf)."""
    spec = presets.SCALES[scale]
    if spec["kind"] == "letter":
        if letter is None:
            raise ValidationError({"letter": ["Harfli shkalada harf kiriting (A, B, C, D, F)."]})
        letter = letter.strip().upper()
        if letter not in spec["letters"]:
            raise ValidationError({"letter": ["Harf A, B, C, D yoki F bo'lishi kerak."]})
        return Decimal(str(spec["letters"][letter])), letter
    if value is None:
        raise ValidationError({"value": ["Bahoni kiriting."]})
    value = Decimal(value)
    lo, hi, step = Decimal(spec["min"]), Decimal(spec["max"]), Decimal(spec["step"])
    if not lo <= value <= hi:
        raise ValidationError({"value": [f"Baho {spec['min']} dan {spec['max']} gacha bo'lishi kerak."]})
    if (value - lo) % step != 0:
        raise ValidationError({"value": [f"Baho {spec['step']} qadam bilan kiritiladi."]})
    return value, ""


def _term_for(year, d):
    return Term.objects.filter(year=year, start_date__lte=d, end_date__gte=d).first()


def _check_student_in_class(student, school_class, d):
    ok = ClassEnrollment.objects.filter(student=student, school_class=school_class, joined_on__lte=d).filter(
        Q(left_on__isnull=True) | Q(left_on__gte=d)).exists()
    if not ok:
        raise ValidationError({"student": ["O'quvchi bu sanada sinfda emas."]})


@transaction.atomic
def add_grade(*, organization, user, role, assignment, student, kind, date, value=None, letter=None, term=None,
              lesson=None, exam=None, comment="", request=None):
    org = organization
    a = TeachingAssignment.objects.select_related("school_class__year", "subject").filter(
        organization=org, pk=getattr(assignment, "pk", assignment)).first()
    if a is None:
        raise ValidationError({"assignment": ["Biriktirish topilmadi."]})
    c, year = a.school_class, a.school_class.year
    _check_actor(role, user, a.teacher_id)
    if student.organization_id != org.pk:
        raise ValidationError({"student": ["O'quvchi topilmadi."]})
    if date > today():
        raise SchoolConflict("date_in_future", "Kelajak sanasiga baho qo'yib bo'lmaydi.")
    if not (year.start_date <= date <= year.end_date):
        raise ValidationError({"date": ["Sana sinfning o'quv yili ichida bo'lishi kerak."]})
    _check_student_in_class(student, c, date)
    value, label = resolve_value(get_settings(org).grading_scale, value, letter)
    if lesson is not None:
        if lesson.organization_id != org.pk or lesson.assignment_id != a.pk:
            raise ValidationError({"lesson": ["Dars bu fan/sinfga tegishli emas."]})
        if lesson.status == JournalLessonStatus.CANCELLED:
            raise SchoolConflict("lesson_cancelled", "Bekor qilingan darsga baho qo'yib bo'lmaydi.")
        if lesson.date != date:
            raise ValidationError({"date": ["Baho sanasi dars sanasi bilan bir xil bo'lishi kerak."]})
    if exam is not None and (exam.organization_id != org.pk or exam.assignment_id != a.pk):
        raise ValidationError({"exam": ["Imtihon bu fan/sinfga tegishli emas."]})
    if kind == SchoolGradeKind.TERM_FINAL:
        if term is None or term.year_id != year.pk:
            raise ValidationError({"term": ["Chorak/davr bahosi uchun shu o'quv yilining davrini tanlang."]})
    elif kind == SchoolGradeKind.YEAR_FINAL:
        term = None
    else:
        term = _term_for(year, date)
    try:
        with transaction.atomic():
            obj = SchoolGrade.objects.create(
                organization=org, year=year, term=term, student=student, assignment=a, lesson=lesson, exam=exam, kind=kind,
                date=date, value=value, label=label, comment=comment, graded_by=user)
    except IntegrityError:
        raise SchoolConflict("final_exists", "Bu o'quvchi va fan uchun yakuniy baho allaqachon qo'yilgan.")
    SchoolGradeChange.objects.create(
        organization=org, grade=obj, student=student, assignment=a, action=SchoolGradeChange.Action.ADDED,
        new_value=value, new_label=label, new_comment=comment, changed_by=user)
    log_action(action="grade.added", organization=org, actor=user, target=obj,
               metadata={"student": student.pk, "subject": a.subject.name, "value": str(value), "kind": kind},
               request=request)
    return obj


@transaction.atomic
def update_grade(*, grade, user, role, value=None, letter=None, comment=None, request=None):
    org = grade.organization
    obj = SchoolGrade.objects.select_for_update().select_related("assignment__subject").get(pk=grade.pk)
    _check_actor(role, user, obj.assignment.teacher_id)
    old = str(obj.value)
    old_value, old_label, old_comment = obj.value, obj.label, obj.comment
    if value is not None or letter is not None:
        obj.value, obj.label = resolve_value(get_settings(org).grading_scale, value, letter)
    if comment is not None:
        obj.comment = comment
    obj.graded_by = user
    obj.save()
    if (old_value, old_label, old_comment) != (obj.value, obj.label, obj.comment):
        SchoolGradeChange.objects.create(
            organization=org, grade=obj, student_id=obj.student_id, assignment=obj.assignment,
            action=SchoolGradeChange.Action.UPDATED, old_value=old_value, new_value=obj.value,
            old_label=old_label, new_label=obj.label, old_comment=old_comment, new_comment=obj.comment,
            changed_by=user)
    log_action(action="grade.updated", organization=org, actor=user, target=obj,
               metadata={"from": old, "to": str(obj.value)}, request=request)
    return obj


@transaction.atomic
def delete_grade(*, grade, user, role, request=None):
    obj = SchoolGrade.objects.select_for_update().select_related("assignment").get(pk=grade.pk)
    _check_actor(role, user, obj.assignment.teacher_id)
    SchoolGradeChange.objects.create(
        organization=grade.organization, grade=obj, student_id=obj.student_id, assignment=obj.assignment,
        action=SchoolGradeChange.Action.DELETED, old_value=obj.value, old_label=obj.label,
        old_comment=obj.comment, changed_by=user)
    log_action(action="grade.deleted", organization=grade.organization, actor=user, target=obj,
               metadata={"student": obj.student_id, "value": str(obj.value), "kind": obj.kind}, request=request)
    obj.delete()


def average(values):
    vals = [Decimal(v) for v in values]
    return (sum(vals) / len(vals)).quantize(Q2, ROUND_HALF_UP) if vals else None


def gradebook(*, organization, assignment, start, end):
    """Fan jurnali: sana oralig'idagi darslar, o'quvchilar, ularning davomati va baholari, o'rtacha."""
    c = assignment.school_class
    lessons = list(SchoolLesson.objects.filter(assignment=assignment, date__gte=start, date__lte=end)
                   .select_related("period", "teacher"))
    att = defaultdict(dict)
    for a in SchoolAttendance.objects.filter(lesson__in=lessons):
        att[a.student_id][a.lesson_id] = a.status
    grades = defaultdict(list)
    for g in SchoolGrade.objects.filter(assignment=assignment, date__gte=start, date__lte=end):
        grades[g.student_id].append(g)
    ids = set(att) | set(grades)
    students = {s.pk: s for s in roster(c, end)}
    for s in roster(c, start):
        students.setdefault(s.pk, s)
    from .models import SchoolStudent  # noqa: PLC0415

    for s in SchoolStudent.objects.filter(pk__in=ids - set(students)):
        students[s.pk] = s
    rows = []
    for s in sorted(students.values(), key=lambda s: (s.last_name, s.first_name, s.pk)):
        gs = grades.get(s.pk, [])
        rows.append({"student": s.pk, "student_name": s.full_name, "attendance": att.get(s.pk, {}), "grades": gs,
                     "average": average(g.value for g in gs if g.kind in AVG_KINDS)})
    return {"assignment": assignment, "lessons": lessons, "students": rows}


def student_report(*, organization, student, year, term=None):
    """O'quvchi hisoboti: fanlar bo'yicha baholar va o'rtachalar, davomat soni (ota-onalar/mobil uchun asos)."""
    enrollment = ClassEnrollment.objects.filter(student=student, year=year).order_by("-joined_on").first()
    subjects, attendance = [], {"present": 0, "absent": 0, "late": 0, "excused": 0}
    if enrollment is None:
        return {"school_class": None, "subjects": subjects, "attendance": attendance}
    qs = SchoolGrade.objects.filter(student=student, year=year).select_related("assignment__subject", "term")
    if term:
        qs = qs.filter(Q(term=term) | Q(kind=SchoolGradeKind.YEAR_FINAL, term__isnull=True))
    by = defaultdict(list)
    for g in qs:
        by[g.assignment_id].append(g)
    for a in TeachingAssignment.objects.filter(school_class=enrollment.school_class).select_related("subject"):
        gs = by.get(a.pk, [])
        finals = {g.term_id: g for g in gs if g.kind == SchoolGradeKind.TERM_FINAL}
        yf = next((g for g in gs if g.kind == SchoolGradeKind.YEAR_FINAL), None)
        subjects.append({"assignment": a.pk, "subject": a.subject_id, "subject_name": a.subject.name,
                         "grades": [g for g in gs if g.kind in AVG_KINDS],
                         "average": average(g.value for g in gs if g.kind in AVG_KINDS),
                         "term_finals": list(finals.values()), "year_final": yf})
    arows = SchoolAttendance.objects.filter(student=student, lesson__year=year).exclude(
        lesson__status=JournalLessonStatus.CANCELLED)
    if term:
        arows = arows.filter(lesson__date__gte=term.start_date, lesson__date__lte=term.end_date)
    for a in arows:
        attendance[a.status] += 1
    return {"school_class": enrollment.school_class, "subjects": subjects, "attendance": attendance}
