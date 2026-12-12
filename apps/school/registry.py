"""Maktab o'quvchilari, ota-onalar, sinfga joylash va qabul arizalari (7-bosqich, 3-qadam).

Hamma o'zgartirish avval tashkilot qatori qulfini oladi (`services._lock_org`): shuning uchun sinf
sig'imi, tarif limiti va "bir yilda bitta sinf" qoidasi parallel so'rovlarda ham buzilmaydi.
"""

import re
from datetime import timedelta

from django.db import IntegrityError, transaction
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from apps.audit.services import log_action
from apps.billing import services as billing
from apps.crm.models import Guardian, LeadSource, Relation
from apps.organizations.models import Branch, Membership

from .models import (
    OPEN_ADMISSION_STATUSES,
    Admission,
    AdmissionStatus,
    ClassEnrollment,
    EnrollmentStatus,
    SchoolClass,
    SchoolStudent,
    SchoolStudentGuardian,
    SchoolStudentStatus,
)
from .services import SchoolConflict, _changes, _lock_org as _lock

PHONE_RE = re.compile(r"^\+?\d{7,15}$")
MAX_AGE_YEARS = 25


def _phone(value, field="phone"):
    value = re.sub(r"[\s\-()]", "", value or "")
    if not PHONE_RE.match(value):
        raise ValidationError({field: ["Telefon raqamini to'g'ri kiriting."]})
    return value


def _check_birth_date(value):
    today = timezone.localdate()
    if value > today:
        raise ValidationError({"birth_date": ["Tug'ilgan sana kelajakda bo'lishi mumkin emas."]})
    if value < today - timedelta(days=365 * MAX_AGE_YEARS):
        raise ValidationError({"birth_date": ["Tug'ilgan sana noto'g'ri."]})


def _check_branch(organization, branch):
    if branch is not None and not Branch.objects.filter(pk=branch.pk, organization=organization, is_active=True).exists():
        raise ValidationError({"branch": ["Filial topilmadi yoki faol emas."]})


def _check_choice(value, choices, field):
    if value not in choices:
        raise ValidationError({field: ["Noto'g'ri qiymat."]})


def count_students(organization):
    """Tarif limitiga hisoblanadigan o'quvchilar: hozir o'qiyotganlar."""
    return SchoolStudent.objects.filter(organization=organization, status=SchoolStudentStatus.ACTIVE).count()


def _check_student_limit(organization):
    billing.ensure_within_limit(organization, kind="students", current=lambda: count_students(organization))


# --- Sinfga joylash ---------------------------------------------------------------


def _active_count(school_class):
    return ClassEnrollment.objects.filter(school_class=school_class, status=EnrollmentStatus.ACTIVE).count()


def _place(student, school_class, on, *, user, request, action="school.student_enrolled", extra=None):
    """O'quvchini sinfga joylaydi. Tashkilot qulfi ostida chaqirilishi shart."""
    organization = student.organization
    if school_class.organization_id != organization.pk:
        raise ValidationError({"school_class": ["Sinf topilmadi."]})
    # Qulf ichida qayta o'qiymiz: sig'im/faollik so'rov boshlanganidan keyin o'zgargan bo'lishi mumkin.
    school_class = SchoolClass.objects.select_related("level", "year").get(pk=school_class.pk)
    if not school_class.is_active:
        raise SchoolConflict("class_inactive", "Bu sinf faol emas.")
    if student.status != SchoolStudentStatus.ACTIVE:
        raise SchoolConflict("student_not_active", "Faqat o'qiyotgan o'quvchi sinfga joylanadi.")
    if school_class.capacity is not None and _active_count(school_class) >= school_class.capacity:
        raise SchoolConflict("class_full", f"Sinf to'lgan (sig'im: {school_class.capacity}).")
    try:
        with transaction.atomic():
            enrollment = ClassEnrollment.objects.create(
                student=student, school_class=school_class, year_id=school_class.year_id,
                joined_on=on or timezone.localdate(),
            )
    except IntegrityError:
        raise SchoolConflict("already_in_class", "O'quvchi shu o'quv yilida allaqachon sinfda. Ko'chirish uchun `transfer` ishlating.")
    log_action(action=action, organization=organization, actor=user, target=student,
               metadata={"class": school_class.name, "year": school_class.year.name, **(extra or {})},
               request=request)
    return enrollment


def _close(enrollment, on, reason):
    enrollment.status = EnrollmentStatus.LEFT
    enrollment.left_on = on or timezone.localdate()
    enrollment.left_reason = reason
    enrollment.save(update_fields=["status", "left_on", "left_reason"])


def enroll_student(*, student, school_class, joined_on, user, request=None):
    with transaction.atomic():
        _lock(student.organization)
        student = SchoolStudent.objects.select_for_update().select_related("organization").get(pk=student.pk)
        return _place(student, school_class, joined_on, user=user, request=request)


def transfer_student(*, student, school_class, on, user, request=None):
    with transaction.atomic():
        _lock(student.organization)
        student = SchoolStudent.objects.select_for_update().select_related("organization").get(pk=student.pk)
        current = ClassEnrollment.objects.select_related("school_class").filter(
            student=student, year_id=school_class.year_id, status=EnrollmentStatus.ACTIVE
        ).first()
        if current is None:
            raise SchoolConflict("not_in_class", "O'quvchi shu o'quv yilida hech qaysi sinfda emas. Avval sinfga joylang.")
        if current.school_class_id == school_class.pk:
            raise SchoolConflict("same_class", "O'quvchi allaqachon shu sinfda.")
        previous = current.school_class.name
        _close(current, on, "transfer")
        return _place(student, school_class, on, user=user, request=request,
                      action="school.student_transferred", extra={"from": previous})


# --- O'quvchilar ------------------------------------------------------------------


def create_student(*, organization, user, data, request=None):
    data = dict(data)
    school_class = data.pop("school_class", None)
    joined_on = data.pop("joined_on", None) or timezone.localdate()
    with transaction.atomic():
        _lock(organization)
        _check_branch(organization, data.get("branch"))
        _check_birth_date(data["birth_date"])
        if data.get("phone"):
            data["phone"] = _phone(data["phone"])
        _check_student_limit(organization)
        student = SchoolStudent.objects.create(
            organization=organization, created_by=user, joined_on=joined_on, **data)
        log_action(action="school.student_created", organization=organization, actor=user,
                   target=student, metadata={"name": student.full_name}, request=request)
        if school_class is not None:
            _place(student, school_class, joined_on, user=user, request=request)
    return student


def update_student(*, student, user, data, request=None):
    data = dict(data)
    with transaction.atomic():
        organization = student.organization
        _lock(organization)
        student = SchoolStudent.objects.select_for_update().select_related("organization").get(pk=student.pk)
        if "branch" in data:
            _check_branch(organization, data["branch"])
        if "birth_date" in data:
            _check_birth_date(data["birth_date"])
        if data.get("phone"):
            data["phone"] = _phone(data["phone"])
        new_status = data.get("status")
        if new_status and new_status != student.status:
            if new_status == SchoolStudentStatus.ACTIVE:
                _check_student_limit(organization)  # qaytish ham limitga kiradi
            else:
                for enrollment in student.enrollments.filter(status=EnrollmentStatus.ACTIVE):
                    _close(enrollment, None, f"student_{new_status}")
        changes = _changes(student, data)
        for key, value in data.items():
            setattr(student, key, value)
        student.save()
        if changes:
            log_action(action="school.student_updated", organization=organization, actor=user,
                       target=student, metadata={"changes": changes}, request=request)
    return student


# --- Ota-onalar ---------------------------------------------------------------------


def link_guardian(*, student, full_name, phone, relation, is_primary, user, request=None):
    phone = _phone(phone)
    _check_choice(relation, Relation.values, "relation")
    with transaction.atomic():
        organization = student.organization
        _lock(organization)
        student = SchoolStudent.objects.select_for_update().get(pk=student.pk)
        guardian, _ = Guardian.objects.get_or_create(
            organization=organization, phone=phone, defaults={"full_name": full_name})
        first = not student.guardian_links.exists()
        if SchoolStudentGuardian.objects.filter(student=student, guardian=guardian).exists():
            raise SchoolConflict("guardian_linked", "Bu ota-ona allaqachon bog'langan.")
        make_primary = is_primary or first
        if make_primary:
            student.guardian_links.filter(is_primary=True).update(is_primary=False)
        link = SchoolStudentGuardian.objects.create(
            student=student, guardian=guardian, relation=relation, is_primary=make_primary)
        log_action(action="school.guardian_linked", organization=organization, actor=user, target=student,
                   metadata={"guardian": guardian.pk, "relation": relation}, request=request)
    return link


def unlink_guardian(*, student, guardian_id, user, request=None):
    with transaction.atomic():
        _lock(student.organization)
        link = SchoolStudentGuardian.objects.select_for_update().filter(
            student=student, guardian_id=guardian_id).first()
        if link is None:
            raise ValidationError({"guardian": ["Bu ota-ona o'quvchiga bog'lanmagan."]})
        was_primary = link.is_primary
        link.delete()
        if was_primary:  # asosiy aloqa shaxsi qolmasa, eng birinchisi asosiy bo'ladi
            nxt = student.guardian_links.order_by("id").first()
            if nxt:
                nxt.is_primary = True
                nxt.save(update_fields=["is_primary"])
        log_action(action="school.guardian_unlinked", organization=student.organization, actor=user,
                   target=student, metadata={"guardian": guardian_id}, request=request)


# --- Qabul arizalari --------------------------------------------------------------


TRANSITIONS = {
    AdmissionStatus.NEW: {AdmissionStatus.INTERVIEW, AdmissionStatus.ACCEPTED, AdmissionStatus.REJECTED, AdmissionStatus.WITHDRAWN},
    AdmissionStatus.INTERVIEW: {AdmissionStatus.ACCEPTED, AdmissionStatus.REJECTED, AdmissionStatus.WITHDRAWN},
    AdmissionStatus.ACCEPTED: {AdmissionStatus.REJECTED, AdmissionStatus.WITHDRAWN},
    AdmissionStatus.REJECTED: {AdmissionStatus.NEW},
    AdmissionStatus.WITHDRAWN: {AdmissionStatus.NEW},
    AdmissionStatus.ENROLLED: set(),
}


def _duplicate():
    return SchoolConflict("duplicate_admission", "Bu bola uchun shu o'quv yilida ochiq ariza allaqachon bor.")


def _check_admission_data(organization, data):
    if "year" in data and data["year"].organization_id != organization.pk:
        raise ValidationError({"year": ["O'quv yili topilmadi."]})
    if "level" in data and data["level"].organization_id != organization.pk:
        raise ValidationError({"level": ["Sinf darajasi topilmadi."]})
    if "birth_date" in data:
        _check_birth_date(data["birth_date"])
    if data.get("guardian_phone"):
        data["guardian_phone"] = _phone(data["guardian_phone"], "guardian_phone")
    if "guardian_relation" in data:
        _check_choice(data["guardian_relation"], Relation.values, "guardian_relation")
    if "source" in data:
        _check_choice(data["source"], LeadSource.values, "source")
    teacher = data.get("assigned_to")
    if teacher is not None and not Membership.objects.filter(user=teacher, organization=organization, is_active=True).exists():
        raise ValidationError({"assigned_to": ["Bu foydalanuvchi tashkilot xodimi emas."]})


def _sync_application(admission, new_status, user, request):
    if admission.application_id:
        from .marketplace_link import sync_application  # aylanma import bo'lmasligi uchun

        sync_application(admission, new_status, user=user, request=request)


def create_admission(*, organization, user, data, request=None):
    data = dict(data)
    with transaction.atomic():
        _lock(organization)
        _check_admission_data(organization, data)
        try:
            with transaction.atomic():
                admission = Admission.objects.create(organization=organization, created_by=user, **data)
        except IntegrityError:
            raise _duplicate()
        log_action(action="school.admission_created", organization=organization, actor=user,
                   target=admission, metadata={"name": str(admission)}, request=request)
    return admission


def update_admission(*, admission, user, data, request=None):
    data = dict(data)
    with transaction.atomic():
        organization = admission.organization
        _lock(organization)
        admission = Admission.objects.select_for_update().get(pk=admission.pk)
        if admission.status not in OPEN_ADMISSION_STATUSES:
            raise SchoolConflict("admission_closed", "Yopilgan arizani o'zgartirib bo'lmaydi.")
        _check_admission_data(organization, data)
        changes = _changes(admission, data)
        for key, value in data.items():
            setattr(admission, key, value)
        try:
            with transaction.atomic():
                admission.save()
        except IntegrityError:
            raise _duplicate()
        if changes:
            log_action(action="school.admission_updated", organization=organization, actor=user,
                       target=admission, metadata={"changes": changes}, request=request)
    return admission


def change_admission_status(*, admission, status, note, interview_at, user, request=None):
    note = (note or "").strip()
    with transaction.atomic():
        organization = admission.organization
        _lock(organization)
        admission = Admission.objects.select_for_update().get(pk=admission.pk)
        if status == AdmissionStatus.ENROLLED:
            raise SchoolConflict("use_enroll", "O'quvchi qilish uchun `enroll` ishlating.")
        if status not in TRANSITIONS[admission.status]:
            raise SchoolConflict("bad_transition", "Bu holatga o'tib bo'lmaydi.")
        if status == AdmissionStatus.REJECTED and not note:
            raise ValidationError({"note": ["Rad etishda sabab yozish shart."]})
        if status == AdmissionStatus.INTERVIEW and interview_at is None:
            raise ValidationError({"interview_at": ["Suhbat vaqtini kiriting."]})
        old = admission.status
        admission.status = status
        admission.decision_note = "" if status == AdmissionStatus.NEW else note[:500]
        if status == AdmissionStatus.INTERVIEW:
            admission.interview_at = interview_at
        try:
            with transaction.atomic():
                admission.save()
        except IntegrityError:  # qayta ochishda boshqa ochiq ariza paydo bo'lgan
            raise _duplicate()
        log_action(action="school.admission_status", organization=organization, actor=user, target=admission,
                   metadata={"from": old, "to": status}, request=request)
        if status == AdmissionStatus.REJECTED:
            _sync_application(admission, "rejected", user, request)
    return admission


def enroll_admission(*, admission, school_class, joined_on, user, request=None):
    """Qabul qilingan nomzodni o'quvchi qiladi va sinfga joylaydi. Xato bo'lsa hech narsa o'zgarmaydi."""
    with transaction.atomic():
        organization = admission.organization
        _lock(organization)
        admission = Admission.objects.select_for_update().select_related("year").get(pk=admission.pk)
        if admission.status != AdmissionStatus.ACCEPTED:
            raise SchoolConflict("not_accepted", "Faqat qabul qilingan ariza o'quvchiga aylantiriladi.")
        if school_class.organization_id != organization.pk:
            raise ValidationError({"school_class": ["Sinf topilmadi."]})
        if school_class.year_id != admission.year_id:
            raise ValidationError({"school_class": ["Sinf arizadagi o'quv yiliga tegishli bo'lishi kerak."]})
        _check_student_limit(organization)
        on = joined_on or timezone.localdate()
        student = SchoolStudent.objects.create(
            organization=organization, created_by=user, joined_on=on,
            first_name=admission.first_name, last_name=admission.last_name, middle_name=admission.middle_name,
            birth_date=admission.birth_date, gender=admission.gender)
        guardian, _ = Guardian.objects.get_or_create(
            organization=organization, phone=admission.guardian_phone, defaults={"full_name": admission.guardian_name})
        SchoolStudentGuardian.objects.create(
            student=student, guardian=guardian, relation=admission.guardian_relation, is_primary=True)
        _place(student, school_class, on, user=user, request=request)
        admission.status = AdmissionStatus.ENROLLED
        admission.student = student
        admission.save(update_fields=["status", "student", "updated_at"])
        log_action(action="school.admission_enrolled", organization=organization, actor=user, target=admission,
                   metadata={"student": student.pk, "class": school_class.name}, request=request)
        _sync_application(admission, "accepted", user, request)
    return admission
