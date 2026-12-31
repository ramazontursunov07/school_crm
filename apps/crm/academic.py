"""Baholar, testlar, uy vazifalari va materiallar: servis qatlami.

Baho/natija yozish tegishli qatorni (test yoki vazifa) qulflab bajariladi. Bahoni faqat
shu sanada guruhda o'qigan o'quvchilarga qo'yish mumkin. Qator yo'q = hali baholanmagan.
"""

from decimal import Decimal

from django.core.files.storage import default_storage
from django.db import transaction
from django.db.models import Avg, Count, F, Max, Min, Q
from rest_framework.exceptions import ValidationError

from apps.audit.services import log_action
from apps.core.uploads import safe_original_name, storage_name, validate_upload

from .models import (
    Assessment,
    Grade,
    GradeChange,
    Homework,
    HomeworkResult,
    Material,
    Student,
)
from .services import CrmConflict

MAX_MATERIALS_PER_GROUP = 200


def roster_between(group_id, start, end):
    """[start, end] oralig'ining istalgan kunida guruhda o'qigan o'quvchilar."""
    return Student.objects.filter(
        enrollments__group_id=group_id, enrollments__joined_at__lte=end,
    ).filter(
        Q(enrollments__left_at__isnull=True) | Q(enrollments__left_at__gte=start)
    ).distinct().order_by("last_name", "first_name", "id")


def _check_ids(records):
    ids = [r["student"] for r in records]
    if len(ids) != len(set(ids)):
        raise ValidationError({"records": ["Bir o'quvchi ikki marta kiritilgan."]})
    return ids


def _check_roster(group_id, start, end, ids):
    allowed = set(roster_between(group_id, start, end).values_list("pk", flat=True))
    unknown = sorted(i for i in ids if i not in allowed)
    if unknown:
        raise ValidationError({"records": [f"Bu o'quvchilar shu guruhda o'qimagan: {unknown}."]})


def _check_score(score, maximum, label="Ball"):
    if score is None:
        return
    if score < 0 or (maximum is not None and score > maximum):
        top = f" 0 dan {maximum.normalize():f} gacha" if maximum is not None else " manfiy bo'lmasligi"
        raise ValidationError({"records": [f"{label}{top} bo'lishi kerak."]})


# --- Testlar va baholar ------------------------------------------------------------


@transaction.atomic
def create_assessment(*, group, user, data, request=None):
    obj = Assessment.objects.create(group=group, created_by=user, **data)
    log_action(action="assessment.created", organization=group.organization, actor=user,
               target=obj, metadata={"group": group.pk}, request=request)
    return obj


@transaction.atomic
def update_assessment(*, assessment, user, data, request=None):
    assessment = Assessment.objects.select_for_update().select_related("group__organization").get(pk=assessment.pk)
    new_max = data.get("max_score")
    if new_max is not None:
        top = assessment.grades.aggregate(m=Max("score"))["m"]
        if top is not None and new_max < top:
            raise CrmConflict("max_score_below_grades",
                              f"Qo'yilgan baholar orasida {top.normalize():f} ball bor: maksimal ball undan kam bo'lmaydi.")
    if "date" in data and data["date"] != assessment.date:
        ids = list(assessment.grades.values_list("student_id", flat=True))
        if ids:
            _check_roster(assessment.group_id, data["date"], data["date"], ids)
    for k, v in data.items():
        setattr(assessment, k, v)
    assessment.save()
    log_action(action="assessment.updated", organization=assessment.group.organization, actor=user,
               target=assessment, request=request)
    return assessment


@transaction.atomic
def delete_assessment(*, assessment, user, request=None):
    assessment = Assessment.objects.select_for_update().select_related("group__organization").get(pk=assessment.pk)
    if assessment.grades.exists():
        raise CrmConflict("has_grades", "Baho qo'yilgan testni o'chirib bo'lmaydi. Avval baholarni tozalang.")
    log_action(action="assessment.deleted", organization=assessment.group.organization, actor=user,
               target=assessment, metadata={"title": assessment.title}, request=request)
    assessment.delete()


@transaction.atomic
def save_grades(*, assessment, records, user, request=None):
    """records: [{student, score|None, comment}]. `score=None` bahoni olib tashlaydi."""
    assessment = Assessment.objects.select_for_update().select_related("group__organization").get(pk=assessment.pk)
    ids = _check_ids(records)
    _check_roster(assessment.group_id, assessment.date, assessment.date, ids)
    for r in records:
        _check_score(r.get("score"), assessment.max_score)
    existing = {g.student_id: g for g in Grade.objects.filter(assessment=assessment)}
    for r in records:
        old = existing.get(r["student"])
        if r.get("score") is None:
            if old is None:
                continue
            GradeChange.objects.create(
                assessment=assessment, assessment_title=assessment.title, student_id=r["student"],
                old_score=old.score, new_score=None, old_comment=old.comment, new_comment="", changed_by=user)
            old.delete()
            continue
        comment = r.get("comment", "")
        if old is not None and old.score == r["score"] and old.comment == comment:
            continue
        Grade.objects.update_or_create(
            assessment=assessment, student_id=r["student"],
            defaults={"score": r["score"], "comment": comment, "graded_by": user})
        GradeChange.objects.create(
            assessment=assessment, assessment_title=assessment.title, student_id=r["student"],
            old_score=old.score if old else None, new_score=r["score"],
            old_comment=old.comment if old else "", new_comment=comment, changed_by=user)
    log_action(action="grades.saved", organization=assessment.group.organization, actor=user,
               target=assessment, metadata={"count": len(records)}, request=request)
    return assessment


def assessment_stats(assessment):
    agg = assessment.grades.aggregate(n=Count("id"), avg=Avg("score"), lo=Min("score"), hi=Max("score"))
    total = roster_between(assessment.group_id, assessment.date, assessment.date).count()
    avg = agg["avg"]
    return {
        "students": total, "graded": agg["n"],
        "average": round(avg, 2) if avg is not None else None,
        "average_percent": round(avg / assessment.max_score * 100, 1) if avg is not None else None,
        "min": agg["lo"], "max": agg["hi"],
    }


def gradebook(group, start=None, end=None):
    """Guruh jurnali: har o'quvchi uchun baholar soni va o'rtacha foiz."""
    qs = Grade.objects.filter(assessment__group=group)
    if start:
        qs = qs.filter(assessment__date__gte=start)
    if end:
        qs = qs.filter(assessment__date__lte=end)
    rows = qs.values("student").annotate(
        n=Count("id"), pct=Avg(F("score") * 100 / F("assessment__max_score")))
    by = {r["student"]: r for r in rows}
    names = {s.pk: s for s in Student.objects.filter(pk__in=by.keys())}
    out = [{"student": sid, "name": str(names[sid]), "graded": r["n"],
            "average_percent": round(Decimal(r["pct"]), 1)} for sid, r in by.items()]
    return sorted(out, key=lambda x: (-x["average_percent"], x["name"]))


# --- Uy vazifalari -----------------------------------------------------------------


def _check_lesson(group, lesson):
    if lesson is not None and lesson.group_id != group.pk:
        raise ValidationError({"lesson": ["Dars boshqa guruhga tegishli."]})


@transaction.atomic
def create_homework(*, group, user, data, request=None):
    _check_lesson(group, data.get("lesson"))
    obj = Homework.objects.create(group=group, created_by=user, **data)
    log_action(action="homework.created", organization=group.organization, actor=user,
               target=obj, metadata={"group": group.pk}, request=request)
    return obj


@transaction.atomic
def update_homework(*, homework, user, data, request=None):
    homework = Homework.objects.select_for_update().select_related("group__organization").get(pk=homework.pk)
    _check_lesson(homework.group, data.get("lesson"))
    new_max = data.get("max_score", homework.max_score)
    if "max_score" in data and new_max is not None:
        top = homework.results.aggregate(m=Max("score"))["m"]
        if top is not None and new_max < top:
            raise CrmConflict("max_score_below_grades", "Qo'yilgan ballar maksimaldan oshib ketadi.")
    start = data.get("assigned_date", homework.assigned_date)
    end = data.get("due_date", homework.due_date)
    if end < start:
        raise ValidationError({"due_date": ["Muddat berilgan sanadan oldin bo'lmaydi."]})
    for k, v in data.items():
        setattr(homework, k, v)
    homework.save()
    log_action(action="homework.updated", organization=homework.group.organization, actor=user,
               target=homework, request=request)
    return homework


@transaction.atomic
def delete_homework(*, homework, user, request=None):
    homework = Homework.objects.select_for_update().select_related("group__organization").get(pk=homework.pk)
    if homework.results.exists():
        raise CrmConflict("has_results", "Natija belgilangan vazifani o'chirib bo'lmaydi.")
    log_action(action="homework.deleted", organization=homework.group.organization, actor=user,
               target=homework, metadata={"title": homework.title}, request=request)
    homework.delete()


@transaction.atomic
def save_homework_results(*, homework, records, user, request=None):
    homework = Homework.objects.select_for_update().select_related("group__organization").get(pk=homework.pk)
    ids = _check_ids(records)
    _check_roster(homework.group_id, homework.assigned_date, homework.due_date, ids)
    for r in records:
        if r.get("score") is not None and homework.max_score is None:
            raise ValidationError({"records": ["Bu vazifaga ball qo'yilmaydi (maksimal ball berilmagan)."]})
        _check_score(r.get("score"), homework.max_score)
    for r in records:
        HomeworkResult.objects.update_or_create(
            homework=homework, student_id=r["student"],
            defaults={"status": r["status"], "score": r.get("score"),
                      "comment": r.get("comment", ""), "checked_by": user})
    log_action(action="homework.checked", organization=homework.group.organization, actor=user,
               target=homework, metadata={"count": len(records)}, request=request)
    return homework


# --- Materiallar -------------------------------------------------------------------


@transaction.atomic
def create_material(*, group, user, data, file=None, request=None):
    # Guruh qatorini qulflab, sonni tekshiramiz (parallel yuklashlar chegaradan oshira olmaydi).
    type(group).objects.select_for_update().get(pk=group.pk)
    if Material.objects.filter(group=group).count() >= MAX_MATERIALS_PER_GROUP:
        raise CrmConflict("material_limit", f"Bir guruhga {MAX_MATERIALS_PER_GROUP} tadan ortiq material qo'shib bo'lmaydi.")
    fields = dict(data)
    saved = None
    if file is not None:
        validate_upload(file, kinds=("image", "document"))
        saved = default_storage.save(storage_name(file.name, f"crm/org_{group.organization_id}/materials"), file)
        fields.update(file_path=saved, file_name=safe_original_name(file.name), file_size=file.size)
    try:
        obj = Material.objects.create(group=group, created_by=user, **fields)
        log_action(action="material.created", organization=group.organization, actor=user,
                   target=obj, metadata={"group": group.pk, "file": bool(saved)}, request=request)
    except Exception:
        # Yozuv saqlanmasa fayl diskda yetim qolmasin.
        if saved:
            default_storage.delete(saved)
        raise
    return obj


@transaction.atomic
def update_material(*, material, user, data, request=None):
    material = Material.objects.select_for_update().select_related("group__organization").get(pk=material.pk)
    link = data.get("link", material.link)
    if not link and not material.file_path:
        raise ValidationError({"link": ["Havola yoki fayl bo'lishi kerak."]})
    for k, v in data.items():
        setattr(material, k, v)
    material.save()
    log_action(action="material.updated", organization=material.group.organization, actor=user,
               target=material, request=request)
    return material


@transaction.atomic
def delete_material(*, material, user, request=None):
    material = Material.objects.select_for_update().select_related("group__organization").get(pk=material.pk)
    path = material.file_path
    log_action(action="material.deleted", organization=material.group.organization, actor=user,
               target=material, metadata={"title": material.title}, request=request)
    material.delete()
    if path:
        transaction.on_commit(lambda: default_storage.delete(path))
