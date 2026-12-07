import re

from django.db import IntegrityError, transaction
from rest_framework.exceptions import APIException, ValidationError

from apps.audit.services import log_action
from apps.billing import services as billing

from apps.organizations.models import Organization

from .models import (
    OPEN_LEAD_STATUSES,
    Guardian,
    Lead,
    LeadSource,
    LeadStatus,
    Student,
    StudentGuardian,
    StudentStatus,
)

PHONE_RE = re.compile(r"^\+?\d{7,15}$")


class CrmConflict(APIException):
    status_code = 409

    def __init__(self, code, detail):
        super().__init__(detail=detail, code=code)


def normalize_phone(value):
    value = re.sub(r"[\s\-()]", "", value or "")
    if not PHONE_RE.match(value):
        raise ValidationError({"phone": ["Telefon raqamini to'g'ri kiriting."]})
    return value


def count_students(organization):
    """Tarif limitiga hisoblanadigan o'quvchilar (arxivdagilar hisobga olinmaydi)."""
    return Student.objects.filter(organization=organization).exclude(
        status=StudentStatus.ARCHIVED
    ).count()


def _check_student_limit(organization):
    # Avval tashkilot qatori qulflanadi, KEYIN sanaladi: aks holda parallel so'rovlar
    # bir xil eski sonni ko'rib, limitni oshirib yuboradi.
    Organization.objects.select_for_update().get(pk=organization.pk)
    billing.ensure_within_limit(
        organization, kind="students", current=count_students(organization)
    )


def _check_branch(organization, branch):
    if branch is not None and (branch.organization_id != organization.pk or not branch.is_active):
        raise ValidationError({"branch": ["Filial topilmadi."]})


# --- O'quvchilar ---------------------------------------------------------------


@transaction.atomic
def create_student(*, organization, user, data, request=None):
    _check_branch(organization, data.get("branch"))
    _check_student_limit(organization)
    student = Student.objects.create(organization=organization, created_by=user, **data)
    log_action(action="student.created", organization=organization, actor=user,
               target=student, request=request)
    return student


@transaction.atomic
def update_student(*, student, user, data, request=None):
    student = Student.objects.select_for_update().get(pk=student.pk)
    organization = student.organization
    if "branch" in data:
        _check_branch(organization, data["branch"])
    new_status = data.get("status")
    if (
        new_status in (StudentStatus.ACTIVE, StudentStatus.PAUSED)
        and student.status == StudentStatus.ARCHIVED
    ):
        _check_student_limit(organization)  # arxivdan qaytarish ham limitga kiradi
    changes = {
        k: {"old": str(getattr(student, k)), "new": str(v)}
        for k, v in data.items() if getattr(student, k) != v
    }
    for key, value in data.items():
        setattr(student, key, value)
    student.save()
    if changes:
        log_action(action="student.updated", organization=organization, actor=user,
                   target=student, metadata={"changes": changes}, request=request)
    return student


# --- Ota-onalar ----------------------------------------------------------------


@transaction.atomic
def create_guardian(*, organization, user, data, request=None):
    data = dict(data, phone=normalize_phone(data["phone"]))
    try:
        with transaction.atomic():
            guardian = Guardian.objects.create(organization=organization, **data)
    except IntegrityError:
        raise CrmConflict("guardian_exists", "Bu telefon raqami bilan ota-ona allaqachon bor.")
    log_action(action="guardian.created", organization=organization, actor=user,
               target=guardian, request=request)
    return guardian


@transaction.atomic
def update_guardian(*, guardian, user, data, request=None):
    if "phone" in data:
        data = dict(data, phone=normalize_phone(data["phone"]))
    for key, value in data.items():
        setattr(guardian, key, value)
    try:
        with transaction.atomic():
            guardian.save()
    except IntegrityError:
        raise CrmConflict("guardian_exists", "Bu telefon raqami bilan ota-ona allaqachon bor.")
    log_action(action="guardian.updated", organization=guardian.organization, actor=user,
               target=guardian, request=request)
    return guardian


@transaction.atomic
def link_guardian(*, student, guardian, relation, is_primary, user, request=None):
    if student.organization_id != guardian.organization_id:
        raise ValidationError({"guardian": ["Ota-ona topilmadi."]})
    Student.objects.select_for_update().get(pk=student.pk)
    if StudentGuardian.objects.filter(student=student, guardian=guardian).exists():
        raise CrmConflict("already_linked", "Bu ota-ona o'quvchiga allaqachon bog'langan.")
    if is_primary:
        StudentGuardian.objects.filter(student=student, is_primary=True).update(is_primary=False)
    link = StudentGuardian.objects.create(
        student=student, guardian=guardian, relation=relation, is_primary=is_primary
    )
    log_action(action="student.guardian_linked", organization=student.organization, actor=user,
               target=student, metadata={"guardian": guardian.pk}, request=request)
    return link


@transaction.atomic
def unlink_guardian(*, student, guardian_id, user, request=None):
    deleted, _ = StudentGuardian.objects.filter(student=student, guardian_id=guardian_id).delete()
    if deleted:
        log_action(action="student.guardian_unlinked", organization=student.organization,
                   actor=user, target=student, metadata={"guardian": guardian_id}, request=request)
    return bool(deleted)


# --- Mijozlar (lid) ------------------------------------------------------------

LEAD_TRANSITIONS = {
    LeadStatus.NEW: {LeadStatus.CONTACTED, LeadStatus.TRIAL, LeadStatus.LOST},
    LeadStatus.CONTACTED: {LeadStatus.NEW, LeadStatus.TRIAL, LeadStatus.LOST},
    LeadStatus.TRIAL: {LeadStatus.CONTACTED, LeadStatus.LOST},
    LeadStatus.LOST: {LeadStatus.NEW},  # qayta ochish
}


def _check_assignee(organization, assignee):
    from apps.organizations.models import Membership

    if assignee is not None and not Membership.objects.filter(
        user=assignee, organization=organization, is_active=True
    ).exists():
        raise ValidationError({"assigned_to": ["Bu foydalanuvchi tashkilot xodimi emas."]})


def _save_lead(lead):
    try:
        with transaction.atomic():
            lead.save()
    except IntegrityError:
        raise CrmConflict("duplicate_lead", "Bu telefon raqami bilan ochiq mijoz allaqachon bor.")


@transaction.atomic
def create_lead(*, organization, user, data, request=None):
    data = dict(data, phone=normalize_phone(data["phone"]))
    _check_branch(organization, data.get("branch"))
    _check_assignee(organization, data.get("assigned_to"))
    lead = Lead(organization=organization, created_by=user, **data)
    _save_lead(lead)
    log_action(action="lead.created", organization=organization, actor=user,
               target=lead, request=request)
    return lead


@transaction.atomic
def update_lead(*, lead, user, data, request=None):
    lead = Lead.objects.select_for_update().get(pk=lead.pk)
    if lead.status == LeadStatus.CONVERTED:
        raise CrmConflict("lead_converted", "O'quvchiga aylangan mijozni o'zgartirib bo'lmaydi.")
    if "phone" in data:
        data = dict(data, phone=normalize_phone(data["phone"]))
    if "branch" in data:
        _check_branch(lead.organization, data["branch"])
    if "assigned_to" in data:
        _check_assignee(lead.organization, data["assigned_to"])
    new_status = data.get("status")
    if new_status is not None and new_status != lead.status:
        if new_status == LeadStatus.CONVERTED or new_status not in LEAD_TRANSITIONS.get(lead.status, set()):
            raise ValidationError(
                {"status": [f"'{lead.status}' holatidan '{new_status}' ga o'tib bo'lmaydi."]}
            )
        if new_status == LeadStatus.LOST and not (data.get("lost_reason") or lead.lost_reason):
            raise ValidationError({"lost_reason": ["Yo'qotilish sababini yozing."]})
    old_status = lead.status
    for key, value in data.items():
        setattr(lead, key, value)
    _save_lead(lead)
    if lead.status != old_status:
        log_action(action="lead.status_changed", organization=lead.organization, actor=user,
                   target=lead, metadata={"old": old_status, "new": lead.status}, request=request)
    else:
        log_action(action="lead.updated", organization=lead.organization, actor=user,
                   target=lead, request=request)
    return lead


@transaction.atomic
def convert_lead(*, lead, user, data, request=None):
    """Mijozni o'quvchiga aylantiradi (tarif limiti tekshiriladi)."""
    lead = Lead.objects.select_for_update().select_related("organization").get(pk=lead.pk)
    if lead.status == LeadStatus.CONVERTED:
        raise CrmConflict("lead_converted", "Mijoz allaqachon o'quvchiga aylangan.")
    if lead.status == LeadStatus.LOST:
        raise CrmConflict("lead_lost", "Yo'qotilgan mijozni avval qayta oching.")
    organization = lead.organization
    branch = data.get("branch", lead.branch)
    _check_branch(organization, branch)
    first = data.get("first_name")
    last = data.get("last_name")
    if not first:
        parts = lead.name.split(None, 1)
        first, last = parts[0], (parts[1] if len(parts) > 1 else "")
    student = create_student(
        organization=organization, user=user, request=request,
        data={"first_name": first, "last_name": last or "", "branch": branch, "phone": lead.phone,
              "note": lead.note},
    )
    lead.status = LeadStatus.CONVERTED
    lead.student = student
    lead.save(update_fields=["status", "student", "updated_at"])
    log_action(action="lead.converted", organization=organization, actor=user, target=lead,
               metadata={"student": student.pk}, request=request)
    return lead, student


@transaction.atomic
def lead_from_application(*, application, user, request=None):
    """Marketplace arizasini CRM mijozi qiladi. Qaytadi: `(mijoz, yangimi)`. Takrorlanmaydi."""
    from apps.marketplace.models import Application

    application = Application.objects.select_for_update().select_related("listing").get(
        pk=application.pk
    )
    existing = Lead.objects.filter(application=application).first()
    if existing is not None:
        return existing, False
    lead = Lead(
        organization_id=application.organization_id,
        name=application.name,
        phone=normalize_phone(application.phone),
        source=LeadSource.MARKETPLACE,
        interest=application.listing.title[:200],
        note=application.message,
        application=application,
        created_by=user,
    )
    _save_lead(lead)
    log_action(action="lead.created_from_application", organization=lead.organization,
               actor=user, target=lead, metadata={"application": application.pk}, request=request)
    return lead, True
