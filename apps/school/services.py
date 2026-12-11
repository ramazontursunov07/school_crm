"""Maktab tuzilmasi: sozlamalar, o'quv yili, davrlar (chorak/semestr), sinf darajalari va sinflar.

Bir tashkilot ichidagi tuzilma o'zgarishlari tashkilot qatorini qulflab bajariladi (sanalar kesishmasligi,
yagona "joriy yil" va noyob sinflar parallel so'rovlarda buzilmaydi).
"""

from datetime import timedelta
from decimal import Decimal

from django.db import IntegrityError, transaction
from rest_framework.exceptions import APIException, ValidationError

from apps.audit.services import log_action
from apps.organizations.models import Membership, Organization
from apps.organizations.roles import Role

from . import presets
from .models import (
    AcademicYear,
    Admission,
    ClassEnrollment,
    CurriculumItem,
    GradeLevel,
    SchoolClass,
    SchoolSettings,
    Subject,
    TeachingAssignment,
    Term,
    TimetableEntry,
)

MAX_YEAR_DAYS = 400


class SchoolConflict(APIException):
    status_code = 409

    def __init__(self, code, detail):
        super().__init__(detail=detail, code=code)


def _lock_org(org):
    return Organization.objects.select_for_update().get(pk=org.pk)


def _changes(instance, data):
    return {k: {"old": str(getattr(instance, k)), "new": str(v)} for k, v in data.items() if getattr(instance, k) != v}


# --- Sozlamalar ------------------------------------------------------------------


def get_settings(org):
    obj, _ = SchoolSettings.objects.get_or_create(
        organization=org, defaults={k: v for k, v in presets.PRESETS["uz"].items() if k != "label"} | {"country": "uz"})
    return obj


def validate_pass_score(scale, score):
    spec = presets.SCALES[scale]
    score = Decimal(score)
    if spec["kind"] == "numeric":
        if not Decimal(spec["min"]) <= score <= Decimal(spec["max"]):
            raise ValidationError({"pass_score": [f"O'tish bali {spec['min']} dan {spec['max']} gacha bo'lishi kerak."]})
    elif not Decimal("0") <= score <= Decimal("4"):
        raise ValidationError({"pass_score": ["Harfli shkalada o'tish bali (GPA) 0 dan 4 gacha bo'lishi kerak."]})


@transaction.atomic
def update_settings(*, organization, user, data, apply_preset=False, request=None):
    _lock_org(organization)
    obj = get_settings(organization)
    data = dict(data)
    if apply_preset:
        country = data.get("country", obj.country)
        preset = {k: v for k, v in presets.PRESETS[country].items() if k != "label"}
        for k, v in preset.items():
            data.setdefault(k, v)  # aniq berilgan qiymat andozadan ustun
        data["country"] = country
    scale = data.get("grading_scale", obj.grading_scale)
    if "grading_scale" in data and "pass_score" not in data and data["grading_scale"] != obj.grading_scale:
        data["pass_score"] = presets.SCALES[scale]["default_pass"]
    validate_pass_score(scale, data.get("pass_score", obj.pass_score))
    for k, v in data.items():
        setattr(obj, k, v)
    obj.save()
    log_action(action="school_settings.updated", organization=organization, actor=user, target=obj,
               metadata={k: str(v) for k, v in data.items()}, request=request)
    return obj


# --- O'quv yili ------------------------------------------------------------------


def _check_year_dates(org, start, end, exclude_pk=None):
    if end <= start:
        raise ValidationError({"end_date": ["Tugash sanasi boshlanishdan keyin bo'lishi kerak."]})
    if (end - start).days > MAX_YEAR_DAYS:
        raise ValidationError({"end_date": [f"O'quv yili {MAX_YEAR_DAYS} kundan uzun bo'lmaydi."]})
    qs = AcademicYear.objects.filter(organization=org, start_date__lte=end, end_date__gte=start)
    if exclude_pk:
        qs = qs.exclude(pk=exclude_pk)
    clash = qs.first()
    if clash:
        raise SchoolConflict("year_overlap", f"Sanalar \"{clash.name}\" o'quv yili bilan kesishadi.")


@transaction.atomic
def create_year(*, organization, user, data, request=None):
    _lock_org(organization)
    _check_year_dates(organization, data["start_date"], data["end_date"])
    first = not AcademicYear.objects.filter(organization=organization).exists()
    try:
        with transaction.atomic():
            obj = AcademicYear.objects.create(organization=organization, is_current=first, **data)
    except IntegrityError:
        raise SchoolConflict("year_exists", "Bunday nomli o'quv yili allaqachon bor.")
    log_action(action="academic_year.created", organization=organization, actor=user, target=obj, request=request)
    return obj


@transaction.atomic
def update_year(*, year, user, data, request=None):
    _lock_org(year.organization)
    year = AcademicYear.objects.select_related("organization").get(pk=year.pk)
    start, end = data.get("start_date", year.start_date), data.get("end_date", year.end_date)
    _check_year_dates(year.organization, start, end, exclude_pk=year.pk)
    out = year.terms.filter(start_date__lt=start) | year.terms.filter(end_date__gt=end)
    if out.exists():
        raise SchoolConflict("terms_outside_year", "Ba'zi choraklar yangi sanalardan tashqarida qoladi. Avval ularni to'g'rilang.")
    for k, v in data.items():
        setattr(year, k, v)
    try:
        with transaction.atomic():
            year.save()
    except IntegrityError:
        raise SchoolConflict("year_exists", "Bunday nomli o'quv yili allaqachon bor.")
    log_action(action="academic_year.updated", organization=year.organization, actor=user, target=year, request=request)
    return year


@transaction.atomic
def set_current_year(*, year, user, request=None):
    _lock_org(year.organization)
    AcademicYear.objects.filter(organization=year.organization, is_current=True).exclude(pk=year.pk).update(is_current=False)
    AcademicYear.objects.filter(pk=year.pk).update(is_current=True)
    year.refresh_from_db()
    log_action(action="academic_year.current_set", organization=year.organization, actor=user, target=year, request=request)
    return year


@transaction.atomic
def delete_year(*, year, user, request=None):
    _lock_org(year.organization)
    year = AcademicYear.objects.select_related("organization").get(pk=year.pk)
    if year.classes.exists():
        raise SchoolConflict("year_has_classes", "Sinflari bor o'quv yilini o'chirib bo'lmaydi.")
    if Admission.objects.filter(year=year).exists():
        raise SchoolConflict("year_has_admissions", "Qabul arizalari bor o'quv yilini o'chirib bo'lmaydi.")
    log_action(action="academic_year.deleted", organization=year.organization, actor=user, target=year,
               metadata={"name": year.name}, request=request)
    year.terms.all().delete()
    year.delete()


# --- Davrlar -----------------------------------------------------------------------


def _check_term(year, number, start, end, exclude_pk=None):
    if end < start:
        raise ValidationError({"end_date": ["Tugash sanasi boshlanishdan oldin bo'lmaydi."]})
    if start < year.start_date or end > year.end_date:
        raise ValidationError({"start_date": ["Davr o'quv yili ichida bo'lishi kerak."]})
    others = Term.objects.filter(year=year)
    if exclude_pk:
        others = others.exclude(pk=exclude_pk)
    if others.filter(number=number).exists():
        raise SchoolConflict("term_number_exists", "Bu tartib raqamli davr allaqachon bor.")
    if others.filter(start_date__lte=end, end_date__gte=start).exists():
        raise SchoolConflict("term_overlap", "Davr boshqa davr bilan kesishadi.")


@transaction.atomic
def create_term(*, year, user, data, request=None):
    org = _lock_org(year.organization)
    year = AcademicYear.objects.get(pk=year.pk)
    _check_term(year, data["number"], data["start_date"], data["end_date"])
    obj = Term.objects.create(year=year, **data)
    log_action(action="term.created", organization=org, actor=user, target=obj, request=request)
    return obj


@transaction.atomic
def update_term(*, term, user, data, request=None):
    org = _lock_org(term.year.organization)
    term = Term.objects.select_related("year").get(pk=term.pk)
    number = data.get("number", term.number)
    start, end = data.get("start_date", term.start_date), data.get("end_date", term.end_date)
    _check_term(term.year, number, start, end, exclude_pk=term.pk)
    for k, v in data.items():
        setattr(term, k, v)
    term.save()
    log_action(action="term.updated", organization=org, actor=user, target=term, request=request)
    return term


@transaction.atomic
def delete_term(*, term, user, request=None):
    org = _lock_org(term.year.organization)
    log_action(action="term.deleted", organization=org, actor=user, target=term, metadata={"name": term.name}, request=request)
    term.delete()


@transaction.atomic
def generate_terms(*, year, user, request=None):
    """Sozlamadagi davr turiga ko'ra yilni teng bo'laklarga bo'ladi (4 chorak / 3 trimestr / 2 semestr)."""
    org = _lock_org(year.organization)
    year = AcademicYear.objects.get(pk=year.pk)
    if Term.objects.filter(year=year).exists():
        raise SchoolConflict("terms_exist", "Bu o'quv yilida davrlar allaqachon bor.")
    conf = get_settings(org)
    n = presets.PERIOD_COUNTS[conf.period_type]
    total = (year.end_date - year.start_date).days + 1
    label = {"quarter": "chorak", "trimester": "trimestr", "semester": "semestr"}[conf.period_type]
    terms, cursor = [], year.start_date
    for i in range(1, n + 1):
        length = total // n + (1 if i <= total % n else 0)
        end = cursor + timedelta(days=length - 1)
        terms.append(Term(year=year, number=i, name=f"{i}-{label}", start_date=cursor, end_date=end))
        cursor = end + timedelta(days=1)
    Term.objects.bulk_create(terms)
    log_action(action="terms.generated", organization=org, actor=user, target=year,
               metadata={"count": n, "type": conf.period_type}, request=request)
    return list(Term.objects.filter(year=year))


# --- Sinf darajalari -------------------------------------------------------------------


@transaction.atomic
def create_level(*, organization, user, data, request=None):
    _lock_org(organization)
    try:
        with transaction.atomic():
            obj = GradeLevel.objects.create(organization=organization, **data)
    except IntegrityError:
        raise SchoolConflict("level_exists", "Bunday nom yoki tartib raqamli sinf darajasi allaqachon bor.")
    log_action(action="grade_level.created", organization=organization, actor=user, target=obj, request=request)
    return obj


@transaction.atomic
def update_level(*, level, user, data, request=None):
    _lock_org(level.organization)
    level = GradeLevel.objects.select_related("organization").get(pk=level.pk)
    for k, v in data.items():
        setattr(level, k, v)
    try:
        with transaction.atomic():
            level.save()
    except IntegrityError:
        raise SchoolConflict("level_exists", "Bunday nom yoki tartib raqamli sinf darajasi allaqachon bor.")
    log_action(action="grade_level.updated", organization=level.organization, actor=user, target=level, request=request)
    return level


@transaction.atomic
def delete_level(*, level, user, request=None):
    _lock_org(level.organization)
    level = GradeLevel.objects.select_related("organization").get(pk=level.pk)
    if level.classes.exists():
        raise SchoolConflict("level_has_classes", "Sinflari bor sinf darajasini o'chirib bo'lmaydi.")
    if level.admissions.exists():
        raise SchoolConflict("level_has_admissions", "Qabul arizalari bor sinf darajasini o'chirib bo'lmaydi.")
    log_action(action="grade_level.deleted", organization=level.organization, actor=user, target=level,
               metadata={"name": level.name}, request=request)
    level.delete()


# --- Sinflar ---------------------------------------------------------------------------


def _check_class_refs(org, data):
    year, level = data.get("year"), data.get("level")
    if year is not None and year.organization_id != org.pk:
        raise ValidationError({"year": ["O'quv yili topilmadi."]})
    if level is not None and level.organization_id != org.pk:
        raise ValidationError({"level": ["Sinf darajasi topilmadi."]})
    branch = data.get("branch")
    if branch is not None and (branch.organization_id != org.pk or not branch.is_active):
        raise ValidationError({"branch": ["Filial topilmadi."]})
    teacher = data.get("homeroom_teacher")
    if teacher is not None and not Membership.objects.filter(
            user=teacher, organization=org, is_active=True).exists():
        raise ValidationError({"homeroom_teacher": ["Bu foydalanuvchi tashkilot xodimi emas."]})


@transaction.atomic
def create_class(*, organization, user, data, request=None):
    _lock_org(organization)
    _check_class_refs(organization, data)
    try:
        with transaction.atomic():
            obj = SchoolClass.objects.create(organization=organization, **data)
    except IntegrityError:
        raise SchoolConflict("class_exists", "Bu o'quv yilida bunday sinf (daraja va harf) allaqachon bor.")
    log_action(action="school_class.created", organization=organization, actor=user, target=obj, request=request)
    return obj


@transaction.atomic
def update_class(*, school_class, user, data, request=None):
    org = _lock_org(school_class.organization)
    obj = SchoolClass.objects.get(pk=school_class.pk)
    _check_class_refs(org, data)
    enrolled = ClassEnrollment.objects.filter(school_class=obj, status="active").count()
    if data.get("capacity") is not None and data["capacity"] < enrolled:
        raise SchoolConflict("capacity_below_students",
                             f"Sinfda {enrolled} ta o'quvchi bor, sig'im bundan kam bo'lmasin.")
    if "year" in data and data["year"].pk != obj.year_id and (obj.lessons.exists() or obj.homework.exists() or obj.exams.exists()):
        raise SchoolConflict("class_has_lessons", "Jurnal darslari bor sinfning o'quv yilini o'zgartirib bo'lmaydi.")
    if "year" in data and data["year"].pk != obj.year_id and TimetableEntry.objects.filter(school_class=obj).exists():
        raise SchoolConflict("class_has_timetable", "Dars jadvali bor sinfning o'quv yilini o'zgartirib bo'lmaydi.")
    if "year" in data and data["year"].pk != obj.year_id and ClassEnrollment.objects.filter(school_class=obj).exists():
        raise SchoolConflict("class_has_students", "O'quvchilari bor sinfning o'quv yilini o'zgartirib bo'lmaydi.")
    for k, v in data.items():
        setattr(obj, k, v)
    try:
        with transaction.atomic():
            obj.save()
    except IntegrityError:
        raise SchoolConflict("class_exists", "Bu o'quv yilida bunday sinf (daraja va harf) allaqachon bor.")
    log_action(action="school_class.updated", organization=org, actor=user, target=obj, request=request)
    return obj


@transaction.atomic
def delete_class(*, school_class, user, request=None):
    org = _lock_org(school_class.organization)
    if ClassEnrollment.objects.filter(school_class=school_class).exists():
        raise SchoolConflict("class_has_students", "O'quvchilar tarixi bor sinfni o'chirib bo'lmaydi. Uni nofaol qiling.")
    log_action(action="school_class.deleted", organization=org, actor=user, target=school_class,
               metadata={"name": school_class.name}, request=request)
    if school_class.lessons.exists() or school_class.homework.exists() or school_class.exams.exists():
        raise SchoolConflict("class_has_lessons", "Jurnal darslari bor sinfni o'chirib bo'lmaydi. Uni nofaol qiling.")
    TimetableEntry.objects.filter(school_class=school_class).delete()
    school_class.delete()


# --- Fanlar ----------------------------------------------------------------------------


@transaction.atomic
def create_subject(*, organization, user, data, request=None):
    _lock_org(organization)
    try:
        with transaction.atomic():
            obj = Subject.objects.create(organization=organization, **data)
    except IntegrityError:
        raise SchoolConflict("subject_exists", "Bunday nomli fan allaqachon bor.")
    log_action(action="subject.created", organization=organization, actor=user, target=obj, request=request)
    return obj


@transaction.atomic
def update_subject(*, subject, user, data, request=None):
    _lock_org(subject.organization)
    subject = Subject.objects.select_related("organization").get(pk=subject.pk)
    for k, v in data.items():
        setattr(subject, k, v)
    try:
        with transaction.atomic():
            subject.save()
    except IntegrityError:
        raise SchoolConflict("subject_exists", "Bunday nomli fan allaqachon bor.")
    log_action(action="subject.updated", organization=subject.organization, actor=user, target=subject, request=request)
    return subject


@transaction.atomic
def delete_subject(*, subject, user, request=None):
    _lock_org(subject.organization)
    subject = Subject.objects.select_related("organization").get(pk=subject.pk)
    if subject.curriculum.exists() or subject.assignments.exists():
        raise SchoolConflict("subject_in_use", "O'quv dasturi yoki o'qituvchi biriktirilgan fanni o'chirib bo'lmaydi. "
                                               "Uni nofaol qilishingiz mumkin.")
    log_action(action="subject.deleted", organization=subject.organization, actor=user, target=subject,
               metadata={"name": subject.name}, request=request)
    subject.delete()


# --- O'quv dasturi -----------------------------------------------------------------------


def _check_subject_usable(org, subject):
    if subject.organization_id != org.pk:
        raise ValidationError({"subject": ["Fan topilmadi."]})
    if not subject.is_active:
        raise SchoolConflict("subject_inactive", "Nofaol fanni ishlatib bo'lmaydi.")


@transaction.atomic
def add_curriculum_item(*, level, user, subject, hours_per_week, request=None):
    org = _lock_org(level.organization)
    _check_subject_usable(org, subject)
    try:
        with transaction.atomic():
            obj = CurriculumItem.objects.create(organization=org, level=level, subject=subject,
                                                hours_per_week=hours_per_week)
    except IntegrityError:
        raise SchoolConflict("curriculum_exists", "Bu fan shu sinf darajasining dasturida allaqachon bor.")
    log_action(action="curriculum.added", organization=org, actor=user, target=obj,
               metadata={"level": level.name, "subject": subject.name, "hours": hours_per_week}, request=request)
    return obj


@transaction.atomic
def update_curriculum_item(*, item, user, hours_per_week, request=None):
    org = _lock_org(item.organization)
    item = CurriculumItem.objects.select_related("level", "subject").get(pk=item.pk)
    placed = max((TimetableEntry.objects.filter(assignment=a).count() for a in TeachingAssignment.objects.filter(
        subject=item.subject, school_class__level=item.level)), default=0)
    if hours_per_week < placed:
        raise SchoolConflict("hours_below_timetable",
                             f"Jadvalda shu fan {placed} soat qo'yilgan; avval jadvaldan kamaytiring.")
    item.hours_per_week = hours_per_week
    item.save(update_fields=["hours_per_week"])
    log_action(action="curriculum.updated", organization=org, actor=user, target=item,
               metadata={"hours": hours_per_week}, request=request)
    return item


@transaction.atomic
def delete_curriculum_item(*, item, user, request=None):
    org = _lock_org(item.organization)
    item = CurriculumItem.objects.select_related("level", "subject").get(pk=item.pk)
    if TeachingAssignment.objects.filter(subject=item.subject, school_class__level=item.level).exists():
        raise SchoolConflict("curriculum_has_assignments",
                             "Bu fan uchun sinflarda o'qituvchi biriktirilgan. Avval biriktirishni olib tashlang.")
    log_action(action="curriculum.removed", organization=org, actor=user, target=item,
               metadata={"level": item.level.name, "subject": item.subject.name}, request=request)
    item.delete()


# --- O'qituvchi biriktirish ------------------------------------------------------------------

TEACHING_ROLES = (Role.TEACHER, Role.DIRECTOR, Role.OWNER)


def _check_teacher(org, teacher):
    ok = Membership.objects.filter(user=teacher, organization=org, is_active=True, role__in=TEACHING_ROLES).exists()
    if not ok:
        raise ValidationError({"teacher": ["Bu foydalanuvchi tashkilotning faol o'qituvchisi emas."]})


@transaction.atomic
def assign_teacher(*, school_class, user, subject, teacher, request=None):
    org = _lock_org(school_class.organization)
    school_class = SchoolClass.objects.select_related("level", "year").get(pk=school_class.pk)
    _check_subject_usable(org, subject)
    _check_teacher(org, teacher)
    if not CurriculumItem.objects.filter(level=school_class.level, subject=subject).exists():
        raise SchoolConflict("subject_not_in_curriculum",
                             f"\"{subject.name}\" fani {school_class.level.name} o'quv dasturida yo'q.")
    try:
        with transaction.atomic():
            obj = TeachingAssignment.objects.create(organization=org, school_class=school_class,
                                                    subject=subject, teacher=teacher)
    except IntegrityError:
        raise SchoolConflict("assignment_exists", "Bu sinfda bu fanga o'qituvchi allaqachon biriktirilgan.")
    log_action(action="assignment.created", organization=org, actor=user, target=obj,
               metadata={"class": school_class.name, "subject": subject.name, "teacher": teacher.pk}, request=request)
    return obj


@transaction.atomic
def change_teacher(*, assignment, user, teacher, request=None):
    org = _lock_org(assignment.organization)
    assignment = TeachingAssignment.objects.select_related("school_class", "subject").get(pk=assignment.pk)
    _check_teacher(org, teacher)
    if teacher.pk != assignment.teacher_id:
        from .timetable import check_teacher_change

        check_teacher_change(org, assignment, teacher)
    assignment.teacher = teacher
    assignment.save(update_fields=["teacher"])
    log_action(action="assignment.updated", organization=org, actor=user, target=assignment,
               metadata={"teacher": teacher.pk}, request=request)
    return assignment


@transaction.atomic
def remove_assignment(*, assignment, user, request=None):
    org = _lock_org(assignment.organization)
    assignment = TeachingAssignment.objects.select_related("school_class", "subject").get(pk=assignment.pk)
    if TimetableEntry.objects.filter(assignment=assignment).exists():
        raise SchoolConflict("assignment_has_timetable", "Fan dars jadvalida turibdi. Avval jadvaldan olib tashlang.")
    if assignment.lessons.exists() or assignment.grades.exists() or assignment.homework.exists() or assignment.exams.exists():
        raise SchoolConflict("assignment_has_journal", "Jurnalda darslari yoki baholari bor biriktirishni olib tashlab bo'lmaydi.")
    log_action(action="assignment.removed", organization=org, actor=user, target=assignment,
               metadata={"class": assignment.school_class.name, "subject": assignment.subject.name}, request=request)
    assignment.delete()
