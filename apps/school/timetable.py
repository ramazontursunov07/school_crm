"""Maktab dars jadvali: xonalar, qo'ng'iroq jadvali, sinflarning haftalik jadvali va bayram kalendari.

Qoidalar (hammasi tashkilot qatorini qulflab tekshiriladi, shuning uchun parallel so'rovlar ham buzmaydi):
- sinf bir vaqtda (kun + qo'ng'iroq) faqat bitta darsga ega (`class_busy`);
- o'qituvchi bir vaqtda bitta sinfda bo'la oladi (`teacher_busy`), xona ham bitta sinfga (`classroom_busy`);
- fan haftasiga o'quv dasturidagi soatdan ko'p qo'yilmaydi (`hours_exceeded`);
- jadval kuni maktab haftasi (sozlamadagi kunlar soni) ichida bo'lishi kerak.
"""

from collections import defaultdict
from datetime import date, datetime, timedelta

from django.db import IntegrityError, transaction
from rest_framework.exceptions import ValidationError

from apps.audit.services import log_action

from .models import (
    AcademicYear,
    BellPeriod,
    Classroom,
    CurriculumItem,
    Holiday,
    SchoolClass,
    TeachingAssignment,
    TimetableEntry,
)
from .services import SchoolConflict, _changes, _lock_org, get_settings

WEEKDAY_NAMES = ["Dushanba", "Seshanba", "Chorshanba", "Payshanba", "Juma", "Shanba", "Yakshanba"]
MAX_RANGE_DAYS = 62


# --- Xonalar -----------------------------------------------------------------------------


def _check_branch(org, branch):
    if branch is not None and (branch.organization_id != org.pk or not branch.is_active):
        raise ValidationError({"branch": ["Filial topilmadi."]})


@transaction.atomic
def create_classroom(*, organization, user, data, request=None):
    _lock_org(organization)
    _check_branch(organization, data.get("branch"))
    try:
        with transaction.atomic():
            obj = Classroom.objects.create(organization=organization, **data)
    except IntegrityError:
        raise SchoolConflict("classroom_exists", "Bunday nomli xona allaqachon bor.")
    log_action(action="classroom.created", organization=organization, actor=user, target=obj, request=request)
    return obj


@transaction.atomic
def update_classroom(*, classroom, user, data, request=None):
    org = _lock_org(classroom.organization)
    obj = Classroom.objects.get(pk=classroom.pk)
    _check_branch(org, data.get("branch"))
    changes = _changes(obj, data)
    for k, v in data.items():
        setattr(obj, k, v)
    try:
        with transaction.atomic():
            obj.save()
    except IntegrityError:
        raise SchoolConflict("classroom_exists", "Bunday nomli xona allaqachon bor.")
    log_action(action="classroom.updated", organization=org, actor=user, target=obj, metadata=changes,
               request=request)
    return obj


@transaction.atomic
def delete_classroom(*, classroom, user, request=None):
    org = _lock_org(classroom.organization)
    if TimetableEntry.objects.filter(classroom=classroom).exists():
        raise SchoolConflict("classroom_in_use", "Jadvalda ishlatilgan xonani o'chirib bo'lmaydi. Uni nofaol qiling.")
    log_action(action="classroom.deleted", organization=org, actor=user, target=classroom,
               metadata={"name": classroom.name}, request=request)
    classroom.delete()


# --- Qo'ng'iroq jadvali ------------------------------------------------------------------------


def _check_period_times(org, number, start, end, exclude_pk=None):
    if end <= start:
        raise ValidationError({"end_time": ["Tugash vaqti boshlanishdan keyin bo'lishi kerak."]})
    others = BellPeriod.objects.filter(organization=org)
    if exclude_pk:
        others = others.exclude(pk=exclude_pk)
    if others.filter(number=number).exists():
        raise SchoolConflict("period_exists", f"{number}-dars allaqachon bor.")
    for o in others:
        if start < o.end_time and o.start_time < end:
            raise SchoolConflict("period_overlap", f"Vaqt {o.number}-dars bilan kesishadi.")
        # raqam tartibi vaqt tartibiga mos bo'lishi kerak
        if (o.number < number and o.start_time >= start) or (o.number > number and o.start_time <= start):
            raise SchoolConflict("period_order", "Dars raqamlari vaqt tartibiga mos bo'lishi kerak.")


@transaction.atomic
def create_period(*, organization, user, data, request=None):
    _lock_org(organization)
    _check_period_times(organization, data["number"], data["start_time"], data["end_time"])
    obj = BellPeriod.objects.create(organization=organization, **data)
    log_action(action="bell_period.created", organization=organization, actor=user, target=obj, request=request)
    return obj


@transaction.atomic
def update_period(*, period, user, data, request=None):
    org = _lock_org(period.organization)
    obj = BellPeriod.objects.get(pk=period.pk)
    number = data.get("number", obj.number)
    start, end = data.get("start_time", obj.start_time), data.get("end_time", obj.end_time)
    _check_period_times(org, number, start, end, exclude_pk=obj.pk)
    if "number" in data and number != obj.number and TimetableEntry.objects.filter(period=obj).exists():
        raise SchoolConflict("period_in_use", "Jadvalda ishlatilgan dars raqamini o'zgartirib bo'lmaydi.")
    changes = _changes(obj, data)
    for k, v in data.items():
        setattr(obj, k, v)
    obj.save()
    log_action(action="bell_period.updated", organization=org, actor=user, target=obj, metadata=changes,
               request=request)
    return obj


@transaction.atomic
def delete_period(*, period, user, request=None):
    org = _lock_org(period.organization)
    if TimetableEntry.objects.filter(period=period).exists() or period.lessons.exists():
        raise SchoolConflict("period_in_use", "Jadvalda yoki jurnalda ishlatilgan darsni o'chirib bo'lmaydi.")
    log_action(action="bell_period.deleted", organization=org, actor=user, target=period,
               metadata={"number": period.number}, request=request)
    period.delete()


@transaction.atomic
def generate_periods(*, organization, user, first_start, count, break_minutes, long_break_after=None,
                     long_break_minutes=None, request=None):
    """Sozlamadagi dars davomiyligi bo'yicha qo'ng'iroq jadvalini yaratadi (faqat jadval bo'sh bo'lsa)."""
    _lock_org(organization)
    if BellPeriod.objects.filter(organization=organization).exists():
        raise SchoolConflict("periods_exist", "Qo'ng'iroq jadvali allaqachon bor. Darslarni alohida o'zgartiring.")
    lesson = get_settings(organization).lesson_minutes
    cur = datetime.combine(date(2000, 1, 1), first_start)
    objs = []
    for n in range(1, count + 1):
        end = cur + timedelta(minutes=lesson)
        if end.date() != cur.date():
            raise ValidationError({"count": ["Darslar bir kunga sig'maydi."]})
        objs.append(BellPeriod(organization=organization, number=n, start_time=cur.time(), end_time=end.time()))
        gap = long_break_minutes if (long_break_after and n == long_break_after and long_break_minutes) else break_minutes
        cur = end + timedelta(minutes=gap)
    BellPeriod.objects.bulk_create(objs)
    log_action(action="bell_periods.generated", organization=organization, actor=user, target=organization,
               metadata={"count": count, "lesson_minutes": lesson}, request=request)
    return list(BellPeriod.objects.filter(organization=organization))


# --- Haftalik jadval -----------------------------------------------------------------------------


def _hours_required(assignment):
    item = CurriculumItem.objects.filter(level_id=assignment.school_class.level_id,
                                         subject_id=assignment.subject_id).first()
    return item.hours_per_week if item else 0


def _validate_slot(org, school_class, assignment, weekday, period, classroom, exclude_pk=None):
    """Kun/qo'ng'iroq/xona va to'qnashuvlarni tekshiradi (org qatori qulflangan bo'lishi shart)."""
    if not school_class.is_active:
        raise SchoolConflict("class_inactive", "Nofaol sinf uchun jadval tuzib bo'lmaydi.")
    if assignment.school_class_id != school_class.pk:
        raise ValidationError({"assignment": ["Bu fan bu sinfga biriktirilmagan."]})
    if weekday >= get_settings(org).school_week_days:
        raise ValidationError({"weekday": ["Bu kun maktab haftasiga kirmaydi."]})
    if period.organization_id != org.pk:
        raise ValidationError({"period": ["Dars vaqti topilmadi."]})
    if classroom is not None:
        if classroom.organization_id != org.pk:
            raise ValidationError({"classroom": ["Xona topilmadi."]})
        if not classroom.is_active:
            raise SchoolConflict("classroom_inactive", "Bu xona faol emas.")
        if classroom.branch_id and school_class.branch_id and classroom.branch_id != school_class.branch_id:
            raise ValidationError({"classroom": ["Xona sinfning filialida emas."]})
    same = TimetableEntry.objects.filter(year_id=school_class.year_id, weekday=weekday, period=period)
    if exclude_pk:
        same = same.exclude(pk=exclude_pk)
    if same.filter(school_class=school_class).exists():
        raise SchoolConflict("class_busy", "Sinfda bu vaqtda boshqa dars bor.")
    busy = same.filter(assignment__teacher_id=assignment.teacher_id).select_related("school_class").first()
    if busy:
        raise SchoolConflict("teacher_busy", f"O'qituvchi bu vaqtda {busy.school_class.name} sinfida dars beradi.")
    if classroom is not None and same.filter(classroom=classroom).exists():
        raise SchoolConflict("classroom_busy", "Xona bu vaqtda band.")


def _get_assignment(org, pk):
    a = TeachingAssignment.objects.select_related("school_class__level", "subject").filter(
        organization=org, pk=getattr(pk, "pk", pk)).first()
    if a is None:
        raise ValidationError({"assignment": ["Biriktirish topilmadi."]})
    return a


@transaction.atomic
def add_entry(*, organization, user, assignment, weekday, period, classroom=None, request=None):
    org = _lock_org(organization)
    assignment = _get_assignment(org, assignment)
    school_class = SchoolClass.objects.get(pk=assignment.school_class_id)
    _validate_slot(org, school_class, assignment, weekday, period, classroom)
    if TimetableEntry.objects.filter(assignment=assignment).count() >= _hours_required(assignment):
        raise SchoolConflict("hours_exceeded", "Fan uchun o'quv dasturidagi haftalik soat to'lgan.")
    try:
        with transaction.atomic():
            obj = TimetableEntry.objects.create(
                organization=org, year_id=school_class.year_id, school_class=school_class, assignment=assignment,
                weekday=weekday, period=period, classroom=classroom)
    except IntegrityError:
        raise SchoolConflict("slot_busy", "Bu vaqt yoki xona band.")
    log_action(action="timetable.added", organization=org, actor=user, target=obj,
               metadata={"class": school_class.name, "subject": assignment.subject.name, "weekday": weekday,
                         "period": period.number}, request=request)
    return obj


@transaction.atomic
def move_entry(*, entry, user, data, request=None):
    """Darsni boshqa kun/qo'ng'iroq/xonaga ko'chirish (fan va sinf o'zgarmaydi)."""
    org = _lock_org(entry.organization)
    obj = TimetableEntry.objects.select_related("assignment__school_class__level", "assignment__subject",
                                                "school_class").get(pk=entry.pk)
    weekday = data.get("weekday", obj.weekday)
    period = data.get("period", obj.period)
    classroom = data["classroom"] if "classroom" in data else obj.classroom
    _validate_slot(org, obj.school_class, obj.assignment, weekday, period, classroom, exclude_pk=obj.pk)
    old = {"weekday": obj.weekday, "period": obj.period.number}
    obj.weekday, obj.period, obj.classroom = weekday, period, classroom
    try:
        with transaction.atomic():
            obj.save()
    except IntegrityError:
        raise SchoolConflict("slot_busy", "Bu vaqt yoki xona band.")
    log_action(action="timetable.moved", organization=org, actor=user, target=obj,
               metadata={"from": old, "to": {"weekday": weekday, "period": period.number}}, request=request)
    return obj


@transaction.atomic
def remove_entry(*, entry, user, request=None):
    org = _lock_org(entry.organization)
    log_action(action="timetable.removed", organization=org, actor=user, target=entry,
               metadata={"class": entry.school_class_id, "weekday": entry.weekday}, request=request)
    entry.delete()


def check_teacher_change(org, assignment, new_teacher):
    """O'qituvchi almashtirilganda yangi o'qituvchining jadvali bilan to'qnashuvni tekshiradi (qulf ostida chaqiriladi)."""
    for e in TimetableEntry.objects.filter(assignment=assignment).select_related("period"):
        clash = TimetableEntry.objects.filter(year_id=e.year_id, weekday=e.weekday, period=e.period,
                                              assignment__teacher=new_teacher).exclude(assignment=assignment)
        clash = clash.select_related("school_class").first()
        if clash:
            raise SchoolConflict("teacher_busy",
                                 f"Yangi o'qituvchi {WEEKDAY_NAMES[e.weekday]}, {e.period.number}-darsda "
                                 f"{clash.school_class.name} sinfida band.")


# --- Bayram va ta'tillar ---------------------------------------------------------------------------


@transaction.atomic
def create_holiday(*, organization, user, data, request=None):
    _lock_org(organization)
    try:
        with transaction.atomic():
            obj = Holiday.objects.create(organization=organization, **data)
    except IntegrityError:
        raise SchoolConflict("holiday_exists", "Shu sanada bunday nomli dam olish kuni allaqachon bor.")
    log_action(action="holiday.created", organization=organization, actor=user, target=obj, request=request)
    return obj


@transaction.atomic
def update_holiday(*, holiday, user, data, request=None):
    org = _lock_org(holiday.organization)
    obj = Holiday.objects.get(pk=holiday.pk)
    start, end = data.get("start_date", obj.start_date), data.get("end_date", obj.end_date)
    if end < start:
        raise ValidationError({"end_date": ["Tugash sanasi boshlanishdan oldin bo'lmaydi."]})
    changes = _changes(obj, data)
    for k, v in data.items():
        setattr(obj, k, v)
    try:
        with transaction.atomic():
            obj.save()
    except IntegrityError:
        raise SchoolConflict("holiday_exists", "Shu sanada bunday nomli dam olish kuni allaqachon bor.")
    log_action(action="holiday.updated", organization=org, actor=user, target=obj, metadata=changes, request=request)
    return obj


@transaction.atomic
def delete_holiday(*, holiday, user, request=None):
    org = _lock_org(holiday.organization)
    log_action(action="holiday.deleted", organization=org, actor=user, target=holiday,
               metadata={"name": holiday.name}, request=request)
    holiday.delete()


# --- O'qish (jadval ko'rinishlari) ------------------------------------------------------------------


def entries_qs(org):
    return TimetableEntry.objects.filter(organization=org).select_related(
        "school_class__level", "assignment__subject", "assignment__teacher", "period", "classroom")


def resolve_year(org, year_id=None):
    years = AcademicYear.objects.filter(organization=org)
    return years.filter(pk=year_id).first() if year_id else years.filter(is_current=True).first()


def schedule_range(*, organization, start, end, school_class=None, teacher=None, classroom=None, branch_id=None):
    """Sanalar oralig'idagi dars rejasi: haftalik jadval + o'quv yili chegarasi + bayramlar. Bazaga yozilmaydi."""
    if end < start:
        raise ValidationError({"to": ["Tugash sanasi boshlanishdan oldin bo'lmasin."]})
    if (end - start).days + 1 > MAX_RANGE_DAYS:
        raise ValidationError({"to": [f"Oraliq {MAX_RANGE_DAYS} kundan oshmasin."]})
    years = list(AcademicYear.objects.filter(organization=organization, start_date__lte=end, end_date__gte=start))
    holidays = list(Holiday.objects.filter(organization=organization, start_date__lte=end, end_date__gte=start))
    qs = entries_qs(organization).filter(year__in=years)
    if branch_id:  # filialga biriktirilgan xodim faqat o'z filiali sinflari jadvalini ko'radi
        qs = qs.filter(school_class__branch_id=branch_id)
    if school_class:
        qs = qs.filter(school_class=school_class)
    if teacher:
        qs = qs.filter(assignment__teacher=teacher)
    if classroom:
        qs = qs.filter(classroom=classroom)
    by_year_day = defaultdict(list)
    for e in qs:
        by_year_day[(e.year_id, e.weekday)].append(e)
    out, day = [], start
    while day <= end:
        year = next((y for y in years if y.start_date <= day <= y.end_date), None)
        hol = next((h for h in holidays if h.start_date <= day <= h.end_date), None)
        lessons = [] if (hol or not year) else by_year_day.get((year.pk, day.weekday()), [])
        reason = "holiday" if hol else ("no_academic_year" if not year else None)
        if lessons or hol or reason:
            out.append({"date": day, "weekday": day.weekday(), "holiday": hol, "off_reason": reason,
                        "lessons": lessons})
        day += timedelta(days=1)
    return out


def coverage(*, organization, year, school_class=None, branch_id=None):
    """Har sinf bo'yicha: dasturdagi soat va jadvalga qo'yilgani (jadval to'liqligini nazorat qilish)."""
    classes = SchoolClass.objects.filter(organization=organization, year=year, is_active=True).select_related("level")
    if branch_id:
        classes = classes.filter(branch_id=branch_id)
    if school_class:
        classes = classes.filter(pk=school_class.pk)
    placed = defaultdict(int)
    for aid in TimetableEntry.objects.filter(organization=organization, year=year).values_list(
            "assignment_id", flat=True):
        placed[aid] += 1
    hours = {(i.level_id, i.subject_id): i.hours_per_week for i in CurriculumItem.objects.filter(
        organization=organization)}
    assigns = defaultdict(list)
    for a in TeachingAssignment.objects.filter(organization=organization, school_class__in=classes).select_related(
            "subject", "teacher"):
        assigns[a.school_class_id].append(a)
    out = []
    for c in classes:
        subjects, required, scheduled = [], 0, 0
        for a in assigns[c.pk]:
            req = hours.get((c.level_id, a.subject_id), 0)
            got = placed[a.pk]
            subjects.append({"assignment": a.pk, "subject": a.subject_id, "subject_name": a.subject.name,
                             "required_hours": req, "scheduled_hours": got, "missing_hours": max(req - got, 0)})
            required += req
            scheduled += got
        # dasturda bor-u, o'qituvchisi yo'q fanlar ham "yetishmayotgan" soatga kiradi
        planned = {a.subject_id for a in assigns[c.pk]}
        unassigned = sum(h for (lv, sj), h in hours.items() if lv == c.level_id and sj not in planned)
        out.append({"school_class": c.pk, "class_name": c.name, "required_hours": required,
                    "scheduled_hours": scheduled, "missing_hours": max(required - scheduled, 0),
                    "unassigned_hours": unassigned, "complete": required > 0 and scheduled == required
                    and unassigned == 0, "subjects": subjects})
    return out
