"""Xonalar, haftalik jadval, konkret darslar va davomat: servis qatlami.

Jadval to'qnashuvi (bir xona, bir o'qituvchi yoki bir guruh bir vaqtda ikki joyda)
tashkilot qatorini qulflab tekshiriladi: parallel so'rovlar to'qnashuv hosil qila olmaydi.
Guruhlarning boshlanish/tugash sanalari to'qnashuvda hisobga olinmaydi (ehtiyotkor tomondan).
"""

from datetime import timedelta

from django.db import IntegrityError, transaction
from django.db.models import Count, Q
from django.utils import timezone
from rest_framework.exceptions import APIException, ValidationError

from apps.audit.services import log_action
from apps.organizations.models import Organization

from .models import (
    Attendance,
    AttendanceChange,
    AttendanceStatus,
    Group,
    GroupStatus,
    Lesson,
    LessonStatus,
    Room,
    ScheduleSlot,
    Student,
)
from .services import CrmConflict, _check_branch

MAX_GENERATE_DAYS = 92
TEACHER_EDIT_WINDOW_DAYS = 3
LIVE_GROUP_STATUSES = (GroupStatus.PLANNED, GroupStatus.ACTIVE)


class ScheduleConflict(APIException):
    status_code = 409

    def __init__(self, detail):
        super().__init__(detail=detail, code="schedule_conflict")


def _lock_org(organization):
    Organization.objects.select_for_update().get(pk=organization.pk)


# --- Xonalar -------------------------------------------------------------------


@transaction.atomic
def create_room(*, organization, user, data, request=None):
    _check_branch(organization, data.get("branch"))
    try:
        with transaction.atomic():
            room = Room.objects.create(organization=organization, **data)
    except IntegrityError:
        raise CrmConflict("room_exists", "Bu nomli xona allaqachon bor.")
    log_action(action="room.created", organization=organization, actor=user, target=room, request=request)
    return room


@transaction.atomic
def update_room(*, room, user, data, request=None):
    if "branch" in data:
        _check_branch(room.organization, data["branch"])
    for key, value in data.items():
        setattr(room, key, value)
    try:
        with transaction.atomic():
            room.save()
    except IntegrityError:
        raise CrmConflict("room_exists", "Bu nomli xona allaqachon bor.")
    log_action(action="room.updated", organization=room.organization, actor=user, target=room, request=request)
    return room


# --- To'qnashuvlar -------------------------------------------------------------


def _fmt(t):
    return t.strftime("%H:%M")


def _slot_conflicts(organization, weekday, start, end, *, room, group, exclude_slot=None):
    """Shu vaqtda band bo'lgan boshqa faol jadval qatori (xona / o'qituvchi / guruh bo'yicha)."""
    qs = ScheduleSlot.objects.filter(
        group__organization=organization, group__status__in=LIVE_GROUP_STATUSES, is_active=True,
        weekday=weekday, start_time__lt=end, end_time__gt=start,
    ).select_related("group__branch", "room")
    if exclude_slot is not None:
        qs = qs.exclude(pk=exclude_slot)
    who = Q(group=group)
    if room is not None:
        who |= Q(room=room)
    if group.teacher_id is not None:
        who |= Q(group__teacher_id=group.teacher_id)
    for other in qs.filter(who):
        yield other


def _group_label(other_group, group):
    """Boshqa filial guruhining nomi sizib chiqmasin: faqat filial nomi ko'rsatiladi."""
    if other_group.pk == group.pk or other_group.branch_id == group.branch_id:
        return f"'{other_group.name}' guruhi"
    b = other_group.branch.name if other_group.branch_id else "boshqa"
    return f"boshqa filialdagi ({b}) guruh"


def _describe(other_group, other_room, other_start, other_end, group, room):
    if other_group.pk == group.pk:
        reason = "bu guruhning o'zi"
    elif room is not None and other_room is not None and other_room.pk == room.pk:
        reason = f"'{room.name}' xonasi"
    else:
        reason = "o'qituvchi"
    return f"{reason} band: {_group_label(other_group, group)} {_fmt(other_start)}–{_fmt(other_end)}"


def _check_slot_free(organization, weekday, start, end, *, room, group, exclude_slot=None):
    for other in _slot_conflicts(organization, weekday, start, end, room=room, group=group,
                                 exclude_slot=exclude_slot):
        raise ScheduleConflict(_describe(other.group, other.room, other.start_time, other.end_time, group, room))


def _check_lesson_free(organization, date, start, end, *, room, group, exclude_lesson=None):
    qs = Lesson.objects.filter(
        group__organization=organization, date=date, start_time__lt=end, end_time__gt=start,
    ).exclude(status=LessonStatus.CANCELLED).select_related("group__branch", "room")
    if exclude_lesson is not None:
        qs = qs.exclude(pk=exclude_lesson)
    who = Q(group=group)
    if room is not None:
        who |= Q(room=room)
    if group.teacher_id is not None:
        who |= Q(group__teacher_id=group.teacher_id)
    for other in qs.filter(who):
        raise ScheduleConflict(_describe(other.group, other.room, other.start_time, other.end_time, group, room))


def _check_room(organization, room):
    if room is not None and (room.organization_id != organization.pk or not room.is_active):
        raise ValidationError({"room": ["Xona topilmadi."]})


def _check_times(start, end):
    if end <= start:
        raise ValidationError({"end_time": ["Tugash vaqti boshlanishdan keyin bo'lishi kerak."]})


def check_group_teacher_free(group, new_teacher_id):
    """O'qituvchi almashtirilganda guruhning mavjud jadvali yangi o'qituvchiga to'qnashmasligi kerak."""
    probe = Group(pk=group.pk, organization=group.organization, teacher_id=new_teacher_id,
                  branch_id=group.branch_id)
    probe.name = group.name
    for slot in ScheduleSlot.objects.filter(group=group, is_active=True).select_related("room"):
        _check_slot_free(group.organization, slot.weekday, slot.start_time, slot.end_time,
                         room=slot.room, group=probe, exclude_slot=slot.pk)


# --- Haftalik jadval -------------------------------------------------------------


@transaction.atomic
def create_slot(*, group, user, data, request=None):
    organization = group.organization
    _lock_org(organization)
    group = Group.objects.select_related("teacher").get(pk=group.pk)
    if group.status not in LIVE_GROUP_STATUSES:
        raise CrmConflict("group_closed", "Tugagan yoki arxivdagi guruhga jadval qo'shib bo'lmaydi.")
    _check_times(data["start_time"], data["end_time"])
    _check_room(organization, data.get("room"))
    _check_slot_free(organization, data["weekday"], data["start_time"], data["end_time"],
                     room=data.get("room"), group=group)
    slot = ScheduleSlot.objects.create(group=group, **data)
    log_action(action="slot.created", organization=organization, actor=user, target=slot,
               metadata={"group": group.pk}, request=request)
    return slot


@transaction.atomic
def update_slot(*, slot, user, data, request=None):
    group = slot.group
    organization = group.organization
    _lock_org(organization)
    slot = ScheduleSlot.objects.select_related("group__teacher", "room").get(pk=slot.pk)
    merged = {k: data.get(k, getattr(slot, k)) for k in ("weekday", "start_time", "end_time", "room", "is_active")}
    _check_times(merged["start_time"], merged["end_time"])
    _check_room(organization, merged["room"])
    if merged["is_active"]:
        if slot.group.status not in LIVE_GROUP_STATUSES:
            raise CrmConflict("group_closed", "Tugagan guruh jadvalini faollashtirib bo'lmaydi.")
        _check_slot_free(organization, merged["weekday"], merged["start_time"], merged["end_time"],
                         room=merged["room"], group=slot.group, exclude_slot=slot.pk)
    for key, value in data.items():
        setattr(slot, key, value)
    slot.save()
    log_action(action="slot.updated", organization=organization, actor=user, target=slot,
               metadata={"group": slot.group_id}, request=request)
    return slot


# --- Konkret darslar -------------------------------------------------------------


@transaction.atomic
def generate_lessons(*, group, user, date_from, date_to, request=None):
    """Faol jadval qatorlaridan [date_from, date_to] oralig'ida darslar yaratadi.
    Mavjudlari qayta yaratilmaydi; to'qnashuvchilari o'tkazib yuboriladi va ro'yxatda qaytadi."""
    organization = group.organization
    _lock_org(organization)
    group = Group.objects.select_related("teacher", "organization").get(pk=group.pk)
    if group.status not in LIVE_GROUP_STATUSES:
        raise CrmConflict("group_closed", "Tugagan yoki arxivdagi guruhga dars yaratib bo'lmaydi.")
    if date_to < date_from:
        raise ValidationError({"to": ["Oxirgi sana boshidan oldin bo'lmaydi."]})
    if (date_to - date_from).days + 1 > MAX_GENERATE_DAYS:
        raise ValidationError({"to": [f"Oraliq {MAX_GENERATE_DAYS} kundan oshmasligi kerak."]})
    if group.start_date and date_from < group.start_date:
        date_from = group.start_date
    if group.end_date and date_to > group.end_date:
        date_to = group.end_date
    slots = list(ScheduleSlot.objects.filter(group=group, is_active=True).select_related("room"))
    if not slots:
        raise CrmConflict("no_slots", "Guruhda faol jadval yo'q.")
    created = existing = 0
    conflicts = []
    day = date_from
    while day <= date_to:
        for slot in slots:
            if slot.weekday != day.weekday():
                continue
            if Lesson.objects.filter(slot=slot, date=day).exists():
                existing += 1
                continue
            try:
                _check_lesson_free(organization, day, slot.start_time, slot.end_time,
                                   room=slot.room, group=group)
            except ScheduleConflict as error:
                conflicts.append({"date": day.isoformat(), "reason": str(error.detail)})
                continue
            Lesson.objects.create(group=group, slot=slot, date=day, start_time=slot.start_time,
                                  end_time=slot.end_time, room=slot.room, created_by=user)
            created += 1
        day += timedelta(days=1)
    log_action(action="lesson.generated", organization=organization, actor=user, target=group,
               metadata={"created": created, "from": str(date_from), "to": str(date_to)}, request=request)
    return {"created": created, "existing": existing, "conflicts": conflicts}


@transaction.atomic
def create_lesson(*, group, user, data, request=None):
    organization = group.organization
    _lock_org(organization)
    group = Group.objects.select_related("teacher", "organization").get(pk=group.pk)
    if group.status not in LIVE_GROUP_STATUSES:
        raise CrmConflict("group_closed", "Tugagan yoki arxivdagi guruhga dars yaratib bo'lmaydi.")
    _check_times(data["start_time"], data["end_time"])
    _check_room(organization, data.get("room"))
    _check_lesson_free(organization, data["date"], data["start_time"], data["end_time"],
                       room=data.get("room"), group=group)
    lesson = Lesson.objects.create(group=group, created_by=user, **data)
    log_action(action="lesson.created", organization=organization, actor=user, target=lesson,
               metadata={"group": group.pk}, request=request)
    return lesson


@transaction.atomic
def update_lesson(*, lesson, user, data, request=None):
    organization = lesson.group.organization
    _lock_org(organization)
    lesson = Lesson.objects.select_related("group__teacher", "group__organization").get(pk=lesson.pk)
    if lesson.status == LessonStatus.CANCELLED:
        raise CrmConflict("lesson_cancelled", "Bekor qilingan darsni o'zgartirib bo'lmaydi.")
    moving = {"date", "start_time", "end_time", "room"} & set(data)
    if moving and lesson.status == LessonStatus.HELD:
        raise CrmConflict("lesson_held", "O'tkazilgan darsning vaqtini o'zgartirib bo'lmaydi.")
    if moving:
        merged = {k: data.get(k, getattr(lesson, k)) for k in ("date", "start_time", "end_time", "room")}
        _check_times(merged["start_time"], merged["end_time"])
        _check_room(organization, merged["room"])
        _check_lesson_free(organization, merged["date"], merged["start_time"], merged["end_time"],
                           room=merged["room"], group=lesson.group, exclude_lesson=lesson.pk)
    for key, value in data.items():
        setattr(lesson, key, value)
    try:
        with transaction.atomic():
            lesson.save()
    except IntegrityError:
        raise CrmConflict("lesson_exists", "Bu jadval qatori uchun shu sanada dars allaqachon bor.")
    log_action(action="lesson.updated", organization=organization, actor=user, target=lesson, request=request)
    return lesson


@transaction.atomic
def cancel_lesson(*, lesson, user, reason="", request=None):
    lesson = Lesson.objects.select_for_update().select_related("group__organization").get(pk=lesson.pk)
    if lesson.status == LessonStatus.CANCELLED:
        raise CrmConflict("lesson_cancelled", "Dars allaqachon bekor qilingan.")
    if lesson.status == LessonStatus.HELD:
        raise CrmConflict("lesson_held", "Davomat olingan darsni bekor qilib bo'lmaydi.")
    lesson.status = LessonStatus.CANCELLED
    lesson.cancel_reason = reason
    lesson.save(update_fields=["status", "cancel_reason", "updated_at"])
    log_action(action="lesson.cancelled", organization=lesson.group.organization, actor=user,
               target=lesson, metadata={"reason": reason}, request=request)
    return lesson


# --- Davomat -------------------------------------------------------------------


def roster(lesson):
    """Dars sanasida guruhda o'qigan o'quvchilar (qabul sanalari bo'yicha)."""
    return Student.objects.filter(
        enrollments__group_id=lesson.group_id, enrollments__joined_at__lte=lesson.date,
    ).filter(
        Q(enrollments__left_at__isnull=True) | Q(enrollments__left_at__gte=lesson.date)
    ).distinct().order_by("last_name", "first_name", "id")


@transaction.atomic
def mark_attendance(*, lesson, records, user, is_teacher, request=None):
    lesson = Lesson.objects.select_for_update().select_related("group__organization").get(pk=lesson.pk)
    today = timezone.localdate()
    if lesson.status == LessonStatus.CANCELLED:
        raise CrmConflict("lesson_cancelled", "Bekor qilingan darsga davomat yozib bo'lmaydi.")
    if lesson.date > today:
        raise CrmConflict("lesson_in_future", "Kelajakdagi dars uchun davomat olib bo'lmaydi.")
    if is_teacher and (today - lesson.date).days > TEACHER_EDIT_WINDOW_DAYS:
        raise CrmConflict(
            "edit_window_closed",
            f"O'qituvchi davomatni dars kunidan keyin {TEACHER_EDIT_WINDOW_DAYS} kungacha o'zgartira oladi. "
            "Administratorga murojaat qiling.")
    ids = [r["student"] for r in records]
    if len(ids) != len(set(ids)):
        raise ValidationError({"records": ["Bir o'quvchi ikki marta kiritilgan."]})
    allowed = set(roster(lesson).values_list("pk", flat=True))
    unknown = [i for i in ids if i not in allowed]
    if unknown:
        raise ValidationError({"records": [f"Bu o'quvchilar shu darsda o'qimagan: {sorted(unknown)}."]})
    existing = {a.student_id: a for a in Attendance.objects.filter(lesson=lesson, student_id__in=ids)}
    changed = 0
    for r in records:
        old = existing.get(r["student"])
        note = r.get("note", "")
        if old is None or old.status != r["status"] or old.note != note:
            # Tarix: kim, qachon, nimadan nimaga o'zgartirgan (yangi belgi ham yoziladi).
            AttendanceChange.objects.create(
                lesson=lesson, student_id=r["student"], changed_by=user,
                old_status=old.status if old else "", new_status=r["status"],
                old_note=old.note if old else "", new_note=note)
            changed += 1
        Attendance.objects.update_or_create(
            lesson=lesson, student_id=r["student"],
            defaults={"status": r["status"], "note": note, "marked_by": user},
        )
    if records and lesson.status == LessonStatus.SCHEDULED:
        lesson.status = LessonStatus.HELD
        lesson.save(update_fields=["status", "updated_at"])
    log_action(action="attendance.marked", organization=lesson.group.organization, actor=user,
               target=lesson, metadata={"count": len(records), "changed": changed}, request=request)
    return lesson


def summarize(queryset):
    """Davomat qatorlari bo'yicha sonlar. `rate` = (keldi+kechikdi) / (keldi+kechikdi+kelmadi);
    sababli (excused) maxrajga kirmaydi. Hech narsa belgilanmagan bo'lsa `None`."""
    counts = {s: 0 for s in AttendanceStatus.values}
    for row in queryset.values("status").annotate(n=Count("id")):
        counts[row["status"]] = row["n"]
    attended = counts["present"] + counts["late"]
    denominator = attended + counts["absent"]
    return dict(counts, rate=round(attended / denominator * 100, 1) if denominator else None)
