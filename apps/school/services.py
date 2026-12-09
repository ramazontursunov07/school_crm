"""Xususiy maktab: o'quv yili, chorak/semestr, sinflar.

Hamma o'zgartirish tashkilot qatori qulfi ostida (parallel so'rovlar yil/chorak sanalarini
bir-biriga kesishtirib yubormasligi uchun) va tarixga (audit) yoziladi.
"""

from django.db import IntegrityError, transaction
from rest_framework.exceptions import APIException, ValidationError

from apps.audit.services import log_action
from apps.organizations.models import Branch, Membership, Organization

from .models import AcademicYear, SchoolClass, Term

MIN_YEAR_DAYS = 60
MAX_YEAR_DAYS = 400


class SchoolConflict(APIException):
    status_code = 409

    def __init__(self, code, detail):
        super().__init__(detail=detail, code=code)


def _lock(organization):
    Organization.objects.select_for_update().get(pk=organization.pk)


def _changes(instance, data):
    return {k: {"old": str(getattr(instance, k)), "new": str(v)} for k, v in data.items() if getattr(instance, k) != v}


# --- O'quv yili -----------------------------------------------------------------


def _check_year_dates(organization, starts_on, ends_on, *, exclude_pk=None):
    if ends_on <= starts_on:
        raise ValidationError({"ends_on": ["Tugash sanasi boshlanishdan keyin bo'lishi kerak."]})
    days = (ends_on - starts_on).days
    if not MIN_YEAR_DAYS <= days <= MAX_YEAR_DAYS:
        raise ValidationError(
            {"ends_on": [f"O'quv yili {MIN_YEAR_DAYS} kundan {MAX_YEAR_DAYS} kungacha bo'lishi kerak."]}
        )
    overlapping = AcademicYear.objects.filter(
        organization=organization, starts_on__lt=ends_on, ends_on__gt=starts_on
    )
    if exclude_pk:
        overlapping = overlapping.exclude(pk=exclude_pk)
    other = overlapping.first()
    if other:
        raise SchoolConflict("year_overlap", f"Sanalar \"{other.name}\" o'quv yili bilan kesishadi.")


def _name_taken():
    return SchoolConflict("year_exists", "Bu nomli o'quv yili allaqachon bor.")


def create_year(*, organization, user, data, request=None):
    with transaction.atomic():
        _lock(organization)
        _check_year_dates(organization, data["starts_on"], data["ends_on"])
        is_first = not AcademicYear.objects.filter(organization=organization).exists()
        try:
            with transaction.atomic():
                year = AcademicYear.objects.create(organization=organization, is_current=is_first, **data)
        except IntegrityError:
            raise _name_taken()
        log_action(action="school.year_created", organization=organization, actor=user, target=year,
                   metadata={"name": year.name}, request=request)
    return year


def update_year(*, year, user, data, request=None):
    with transaction.atomic():
        organization = year.organization
        _lock(organization)
        year = AcademicYear.objects.select_for_update().get(pk=year.pk)
        starts_on = data.get("starts_on", year.starts_on)
        ends_on = data.get("ends_on", year.ends_on)
        if "starts_on" in data or "ends_on" in data:
            _check_year_dates(organization, starts_on, ends_on, exclude_pk=year.pk)
            outside = year.terms.filter(starts_on__lt=starts_on) | year.terms.filter(ends_on__gt=ends_on)
            if outside.exists():
                raise SchoolConflict("terms_outside_year", "Choraklar yangi sanalardan tashqarida qoladi.")
        changes = _changes(year, data)
        for key, value in data.items():
            setattr(year, key, value)
        try:
            with transaction.atomic():
                year.save()
        except IntegrityError:
            raise _name_taken()
        if changes:
            log_action(action="school.year_updated", organization=organization, actor=user, target=year,
                       metadata={"changes": changes}, request=request)
    return year


def make_current(*, year, user, request=None):
    with transaction.atomic():
        organization = year.organization
        _lock(organization)
        year = AcademicYear.objects.select_for_update().get(pk=year.pk)
        if not year.is_current:
            AcademicYear.objects.filter(organization=organization, is_current=True).update(is_current=False)
            year.is_current = True
            year.save(update_fields=["is_current"])
            log_action(action="school.year_made_current", organization=organization, actor=user,
                       target=year, metadata={"name": year.name}, request=request)
    return year


# --- Chorak / semestr -----------------------------------------------------------


def _check_term(year, number, starts_on, ends_on, *, exclude_pk=None):
    if ends_on <= starts_on:
        raise ValidationError({"ends_on": ["Tugash sanasi boshlanishdan keyin bo'lishi kerak."]})
    if starts_on < year.starts_on or ends_on > year.ends_on:
        raise ValidationError({"starts_on": ["Chorak o'quv yili sanalari ichida bo'lishi kerak."]})
    others = year.terms.all()
    if exclude_pk:
        others = others.exclude(pk=exclude_pk)
    for other in others:
        # Tartib raqami sanalar tartibiga mos bo'lishi shart (va kesishmasligi).
        if other.number < number and other.ends_on >= starts_on:
            raise SchoolConflict("term_overlap", f"\"{other.name}\" tugamasdan oldin boshlanmaydi.")
        if other.number > number and other.starts_on <= ends_on:
            raise SchoolConflict("term_overlap", f"\"{other.name}\" dan oldin tugashi kerak.")


def create_term(*, year, user, data, request=None):
    with transaction.atomic():
        organization = year.organization
        _lock(organization)
        year = AcademicYear.objects.get(pk=year.pk)
        _check_term(year, data["number"], data["starts_on"], data["ends_on"])
        try:
            with transaction.atomic():
                term = Term.objects.create(academic_year=year, **data)
        except IntegrityError:
            raise SchoolConflict("term_exists", "Bu tartib raqamli chorak allaqachon bor.")
        log_action(action="school.term_created", organization=organization, actor=user, target=term,
                   metadata={"year": year.name, "number": term.number}, request=request)
    return term


def update_term(*, term, user, data, request=None):
    with transaction.atomic():
        year = term.academic_year
        organization = year.organization
        _lock(organization)
        term = Term.objects.select_for_update().select_related("academic_year").get(pk=term.pk)
        starts_on = data.get("starts_on", term.starts_on)
        ends_on = data.get("ends_on", term.ends_on)
        _check_term(term.academic_year, term.number, starts_on, ends_on, exclude_pk=term.pk)
        changes = _changes(term, data)
        for key, value in data.items():
            setattr(term, key, value)
        term.save()
        if changes:
            log_action(action="school.term_updated", organization=organization, actor=user, target=term,
                       metadata={"changes": changes}, request=request)
    return term


# --- Sinflar ----------------------------------------------------------------------


def _check_class_refs(organization, data):
    if "academic_year" in data and data["academic_year"].organization_id != organization.pk:
        raise ValidationError({"academic_year": ["O'quv yili topilmadi."]})
    branch = data.get("branch")
    if branch is not None and not Branch.objects.filter(pk=branch.pk, organization=organization, is_active=True).exists():
        raise ValidationError({"branch": ["Filial topilmadi yoki faol emas."]})
    teacher = data.get("homeroom_teacher")
    if teacher is not None and not Membership.objects.filter(
        user=teacher, organization=organization, is_active=True
    ).exists():
        raise ValidationError({"homeroom_teacher": ["Bu foydalanuvchi tashkilot xodimi emas."]})


def _class_conflict(error):
    text = str(error)
    if "one_active_homeroom" in text:
        return SchoolConflict("homeroom_busy", "Bu xodim shu o'quv yilida boshqa sinfga rahbar.")
    return SchoolConflict("class_exists", "Bu sinf (raqam va harf) shu o'quv yilida allaqachon bor.")


def create_class(*, organization, user, data, request=None):
    with transaction.atomic():
        _lock(organization)
        _check_class_refs(organization, data)
        try:
            with transaction.atomic():
                school_class = SchoolClass.objects.create(organization=organization, **data)
        except IntegrityError as error:
            raise _class_conflict(error)
        log_action(action="school.class_created", organization=organization, actor=user,
                   target=school_class, metadata={"title": school_class.title}, request=request)
    return school_class


def update_class(*, school_class, user, data, request=None):
    with transaction.atomic():
        organization = school_class.organization
        _lock(organization)
        school_class = SchoolClass.objects.select_for_update().get(pk=school_class.pk)
        _check_class_refs(organization, data)
        changes = _changes(school_class, data)
        for key, value in data.items():
            setattr(school_class, key, value)
        try:
            with transaction.atomic():
                school_class.save()
        except IntegrityError as error:
            raise _class_conflict(error)
        if changes:
            log_action(action="school.class_updated", organization=organization, actor=user,
                       target=school_class, metadata={"changes": changes}, request=request)
    return school_class
