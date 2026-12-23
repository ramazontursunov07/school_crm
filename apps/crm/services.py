import re

from django.db import IntegrityError, transaction
from django.utils import timezone
from rest_framework.exceptions import APIException, ValidationError

from apps.audit.services import log_action
from apps.billing import services as billing

from apps.organizations.models import Organization

from .models import (
    Guardian,
    Lead,
    LeadSource,
    LeadStatus,
    Student,
    StudentGuardian,
    StudentStatus,
)

_KEEP = object()  # price_monthly berilmasa eski narx saqlanadi (None — «guruh narxi»)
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
    if new_status == StudentStatus.ARCHIVED:
        # Arxivdagi o'quvchi guruhlarda qolmaydi (tarix saqlanadi).
        from .models import Enrollment, EnrollmentStatus
        Enrollment.objects.filter(student=student, status=EnrollmentStatus.ACTIVE).update(
            status=EnrollmentStatus.LEFT, left_at=timezone.localdate(), left_reason="O'quvchi arxivlandi")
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


# --- Kurslar, guruhlar, qabul ----------------------------------------------------

from .models import (  # noqa: E402
    Course,
    Enrollment,
    EnrollmentStatus,
    Group,
    GroupStatus,
)


def _unique_name_error(field, message):
    return CrmConflict(f"{field}_exists", message)


def _check_course_branch(organization, course, branch):
    """Filialga bog'langan kursdan faqat shu filial guruhi ochiladi (NULL kurs — hamma filial uchun)."""
    if course.branch_id is not None and (branch is None or branch.pk != course.branch_id):
        raise ValidationError({"course": ["Bu kurs boshqa filialga tegishli."]})


@transaction.atomic
def create_course(*, organization, user, data, request=None):
    _check_branch(organization, data.get("branch"))
    try:
        with transaction.atomic():
            course = Course.objects.create(organization=organization, **data)
    except IntegrityError:
        raise _unique_name_error("course", "Bu nomli kurs allaqachon bor.")
    log_action(action="course.created", organization=organization, actor=user,
               target=course, request=request)
    return course


@transaction.atomic
def update_course(*, course, user, data, request=None):
    if "branch" in data:
        _check_branch(course.organization, data["branch"])
        new_id = data["branch"].pk if data["branch"] is not None else None
        if new_id != course.branch_id and new_id is not None:
            # Kursni filialga bog'lashdan oldin boshqa filial (yoki filialsiz) guruhlari qolmasligi kerak.
            clash = Group.objects.filter(course=course).exclude(branch_id=new_id).count()
            if clash:
                raise ValidationError({"branch": [
                    f"Bu kursdan boshqa filialda (yoki filialsiz) {clash} ta guruh ochilgan."]})
    changes = {k: {"old": str(getattr(course, k)), "new": str(v)}
               for k, v in data.items() if getattr(course, k) != v}
    for key, value in data.items():
        setattr(course, key, value)
    try:
        with transaction.atomic():
            course.save()
    except IntegrityError:
        raise _unique_name_error("course", "Bu nomli kurs allaqachon bor.")
    if changes:
        log_action(action="course.updated", organization=course.organization, actor=user,
                   target=course, metadata={"changes": changes}, request=request)
    return course


def _check_teacher(organization, teacher):
    from apps.organizations.models import Membership

    if teacher is not None and not Membership.objects.filter(
            user=teacher, organization=organization, is_active=True
    ).exists():
        raise ValidationError({"teacher": ["Bu foydalanuvchi tashkilot xodimi emas."]})


def _check_course(organization, course):
    if course.organization_id != organization.pk:
        raise ValidationError({"course": ["Kurs topilmadi."]})


@transaction.atomic
def create_group(*, organization, user, data, request=None):
    _check_course(organization, data["course"])
    if not data["course"].is_active:
        raise ValidationError({"course": ["Kurs faol emas."]})
    _check_branch(organization, data.get("branch"))
    _check_course_branch(organization, data["course"], data.get("branch"))
    _check_teacher(organization, data.get("teacher"))
    try:
        with transaction.atomic():
            group = Group.objects.create(organization=organization, created_by=user, **data)
    except IntegrityError:
        raise _unique_name_error("group", "Bu nomli guruh allaqachon bor.")
    log_action(action="group.created", organization=organization, actor=user,
               target=group, request=request)
    return group


def _close_enrollments(group_id=None, student_id=None, *, status, reason=""):
    qs = Enrollment.objects.filter(status=EnrollmentStatus.ACTIVE)
    if group_id is not None:
        qs = qs.filter(group_id=group_id)
    if student_id is not None:
        qs = qs.filter(student_id=student_id)
    return qs.update(status=status, left_at=timezone.localdate(), left_reason=reason)


@transaction.atomic
def update_group(*, group, user, data, request=None):
    group = Group.objects.select_for_update().select_related("course").get(pk=group.pk)
    organization = group.organization
    if "course" in data and data["course"] != group.course:
        raise ValidationError({"course": ["Guruh kursini o'zgartirib bo'lmaydi."]})
    if "branch" in data:
        _check_branch(organization, data["branch"])
        _check_course_branch(organization, group.course, data["branch"])
    if "teacher" in data:
        _check_teacher(organization, data["teacher"])
        if data["teacher"] is not None and data["teacher"].pk != group.teacher_id:
            # Yangi o'qituvchining boshqa guruhdagi darslari bilan to'qnashmasligi kerak.
            from . import schedule

            Organization.objects.select_for_update().get(pk=organization.pk)
            schedule.check_group_teacher_free(group, data["teacher"].pk)
    if group.status in (GroupStatus.FINISHED, GroupStatus.ARCHIVED) and data.get(
            "status", group.status
    ) in (GroupStatus.PLANNED, GroupStatus.ACTIVE):
        raise CrmConflict("group_closed", "Tugagan guruhni qayta ochib bo'lmaydi.")
    if data.get("capacity") is not None:
        active = group.enrollments.filter(status=EnrollmentStatus.ACTIVE).count()
        if data["capacity"] < active:
            raise ValidationError(
                {"capacity": [f"Guruhda hozir {active} o'quvchi bor, sig'im bundan kam bo'lmaydi."]})
    start = data.get("start_date", group.start_date)
    end = data.get("end_date", group.end_date)
    if start and end and end < start:
        raise ValidationError({"end_date": ["Tugash sanasi boshlanishdan oldin bo'lmaydi."]})
    old_status = group.status
    changes = {k: {"old": str(getattr(group, k)), "new": str(v)}
               for k, v in data.items() if getattr(group, k) != v}
    for key, value in data.items():
        setattr(group, key, value)
    try:
        with transaction.atomic():
            group.save()
    except IntegrityError:
        raise _unique_name_error("group", "Bu nomli guruh allaqachon bor.")
    if group.status in (GroupStatus.FINISHED, GroupStatus.ARCHIVED) and old_status != group.status:
        _close_enrollments(group_id=group.pk, status=EnrollmentStatus.FINISHED, reason="Guruh tugadi")
    if changes:
        log_action(action="group.updated", organization=organization, actor=user,
                   target=group, metadata={"changes": changes}, request=request)
    return group


@transaction.atomic
def enroll_student(*, group, student, user, joined_at=None, price_monthly=None, request=None):
    # Qulf tartibi: guruh qatori (sig'im poygasi uchun).
    group = Group.objects.select_for_update().get(pk=group.pk)
    if student.organization_id != group.organization_id:
        raise ValidationError({"student": ["O'quvchi topilmadi."]})
    if group.status not in (GroupStatus.PLANNED, GroupStatus.ACTIVE):
        raise CrmConflict("group_closed", "Tugagan yoki arxivdagi guruhga qabul qilib bo'lmaydi.")
    student = Student.objects.select_for_update().get(pk=student.pk)
    if student.status != StudentStatus.ACTIVE:
        raise CrmConflict("student_not_active", "Faqat faol o'quvchini guruhga qabul qilish mumkin.")
    if Enrollment.objects.filter(group=group, student=student, status=EnrollmentStatus.ACTIVE).exists():
        raise CrmConflict("already_enrolled", "O'quvchi bu guruhda allaqachon o'qiydi.")
    if group.capacity is not None:
        active = Enrollment.objects.filter(group=group, status=EnrollmentStatus.ACTIVE).count()
        if active >= group.capacity:
            raise CrmConflict("group_full", "Guruhda bo'sh joy yo'q.")
    enrollment = Enrollment.objects.create(
        group=group, student=student, joined_at=joined_at or timezone.localdate(),
        price_monthly=price_monthly, created_by=user,
    )
    log_action(action="enrollment.created", organization=group.organization, actor=user,
               target=enrollment, metadata={"group": group.pk, "student": student.pk}, request=request)
    return enrollment


@transaction.atomic
def transfer_student(*, enrollment, to_group, user, reason="", joined_at=None, price_monthly=_KEEP, request=None):
    """O'quvchini guruhdan guruhga o'tkazadi: eski qabul yopiladi (davomat va to'lovlar eski guruhda qoladi),
    yangi qabul `transferred_from` bilan eskisiga bog'lanadi. Hammasi bitta tranzaksiyada."""
    if enrollment.group_id == to_group.pk:
        raise ValidationError({"to_group": ["O'quvchi allaqachon shu guruhda."]})
    # Qulf tartibi: guruhlar id bo'yicha (ikki tomonlama o'tkazishda tiqilib qolmaslik uchun).
    groups = {g.pk: g for g in Group.objects.select_for_update().filter(
        pk__in=[enrollment.group_id, to_group.pk]).order_by("pk")}
    old = Enrollment.objects.select_for_update().get(pk=enrollment.pk)
    if old.status != EnrollmentStatus.ACTIVE:
        raise CrmConflict("not_active", "Bu qabul allaqachon yopilgan.")
    target = groups[to_group.pk]
    if target.organization_id != groups[old.group_id].organization_id:
        raise ValidationError({"to_group": ["Guruh topilmadi."]})
    today = timezone.localdate()
    price = old.price_monthly if price_monthly is _KEEP else price_monthly
    old.status = EnrollmentStatus.LEFT
    old.left_at = joined_at or today
    old.left_reason = (reason or f"Boshqa guruhga o'tkazildi: {target.name}")[:300]
    old.save(update_fields=["status", "left_at", "left_reason"])
    new = enroll_student(group=target, student=old.student, user=user, joined_at=joined_at or today,
                         price_monthly=price, request=request)
    new.transferred_from = old
    new.save(update_fields=["transferred_from"])
    log_action(action="enrollment.transferred", organization=target.organization, actor=user, target=new,
               metadata={"student": old.student_id, "from_group": old.group_id, "to_group": target.pk,
                         "reason": reason}, request=request)
    return new


@transaction.atomic
def leave_group(*, enrollment, user, reason="", request=None):
    enrollment = Enrollment.objects.select_for_update().select_related("group").get(pk=enrollment.pk)
    if enrollment.status != EnrollmentStatus.ACTIVE:
        raise CrmConflict("not_active", "Bu qabul allaqachon yopilgan.")
    enrollment.status = EnrollmentStatus.LEFT
    enrollment.left_at = timezone.localdate()
    enrollment.left_reason = reason
    enrollment.save(update_fields=["status", "left_at", "left_reason"])
    log_action(action="enrollment.left", organization=enrollment.group.organization, actor=user,
               target=enrollment, metadata={"reason": reason}, request=request)
    return enrollment
