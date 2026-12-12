"""O'quvchi va ota-ona kirishi.

Maktab o'quvchi uchun bir martalik kod beradi (o'quvchining o'zi yoki ota-ona uchun). Shaxs o'z akkauntida kodni
kiritadi va faqat o'sha o'quvchining ma'lumotlarini (jadval, baho, davomat, uy vazifasi; ota-ona — to'lov ham) ko'ra oladi.
`apps.family` bog'lanishi ham hisobga olinadi: o'quvchi akkauntiga bog'langan ota-ona shu o'quvchini ko'radi.
Bu akkauntlar tashkilot a'zosi EMAS: xodim huquqlari (CRM, jurnalni tahrirlash) ularga berilmaydi.
Kod xato bo'lsa javob har doim bir xil (kodni tanlab topish qiyinlashadi, urinishlar throttle bilan cheklangan).
"""

import secrets
from datetime import timedelta

from django.db import IntegrityError, transaction
from django.utils import timezone
from django.utils.crypto import salted_hmac
from rest_framework.exceptions import ValidationError

from apps.audit.services import log_action
from apps.family.models import ParentChildLink

from .models import (
    SchoolAccessCode,
    SchoolAccessKind,
    SchoolAccountLink,
    SchoolStudent,
    SchoolStudentStatus,
)
from .services import SchoolConflict

CODE_LIFETIME = timedelta(days=7)
MAX_ACTIVE_CODES = 5
ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"
CODE_LENGTH = 8
INVALID_CODE = "Kod noto'g'ri yoki muddati o'tgan."
FAMILY = "family"  # `apps.family` orqali (o'quvchi akkauntining ota-onasi)


def _hash(code):
    norm = "".join(ch for ch in str(code).upper() if ch.isalnum())
    return salted_hmac("school.access-code", norm, algorithm="sha256").hexdigest()


def _active_codes(student):
    return SchoolAccessCode.objects.filter(student=student, used_at__isnull=True, cancelled_at__isnull=True,
                                           expires_at__gt=timezone.now())


def active_links(student):
    return SchoolAccountLink.objects.filter(student=student, revoked_at__isnull=True).select_related("user")


@transaction.atomic
def issue_code(*, student, user, kind, request=None):
    """Qaytaradi (yozuv, xom_kod). Kod faqat shu yerda ko'rinadi."""
    locked = SchoolStudent.objects.select_for_update().select_related("organization").get(pk=student.pk)
    if locked.status != SchoolStudentStatus.ACTIVE:
        raise ValidationError({"detail": ["Faqat o'qiyotgan o'quvchi uchun kod beriladi."]})
    if kind == SchoolAccessKind.STUDENT and active_links(locked).filter(kind=SchoolAccessKind.STUDENT).exists():
        raise SchoolConflict("student_account_exists", "Bu o'quvchining akkaunti allaqachon bog'langan.")
    if _active_codes(locked).count() >= MAX_ACTIVE_CODES:
        raise SchoolConflict("too_many_codes", "Faol kodlar ko'p. Keraksizini bekor qiling yoki kuting.")
    code = "".join(secrets.choice(ALPHABET) for _ in range(CODE_LENGTH))
    obj = SchoolAccessCode.objects.create(
        organization=locked.organization, student=locked, kind=kind, code_hash=_hash(code),
        expires_at=timezone.now() + CODE_LIFETIME, created_by=user)
    log_action(action="school_access.code_issued", organization=locked.organization, actor=user, target=obj,
               metadata={"student": locked.pk, "kind": kind}, request=request)
    return obj, code


@transaction.atomic
def cancel_code(*, code, user, request=None):
    locked = SchoolAccessCode.objects.select_for_update().select_related("organization").get(pk=code.pk)
    if locked.used_at is not None or locked.cancelled_at is not None:
        raise SchoolConflict("code_not_active", "Bu kod allaqachon ishlatilgan yoki bekor qilingan.")
    locked.cancelled_at = timezone.now()
    locked.save(update_fields=["cancelled_at"])
    log_action(action="school_access.code_cancelled", organization=locked.organization, actor=user, target=locked,
               metadata={"student": locked.student_id}, request=request)


@transaction.atomic
def claim(*, user, code, request=None):
    """Kodni qabul qilib bog'lanish yaratadi. Qaytaradi: SchoolAccountLink."""
    obj = (SchoolAccessCode.objects.select_for_update(of=("self",)).select_related("student", "organization")
           .filter(code_hash=_hash(code)).first())
    if (obj is None or obj.used_at is not None or obj.cancelled_at is not None or obj.expires_at <= timezone.now()
            or obj.student.status != SchoolStudentStatus.ACTIVE):
        raise ValidationError({"code": [INVALID_CODE]})
    if SchoolAccountLink.objects.filter(student=obj.student, user=user, revoked_at__isnull=True).exists():
        raise SchoolConflict("already_linked", "Bu o'quvchi sizga allaqachon bog'langan.")
    if obj.kind == SchoolAccessKind.STUDENT and SchoolAccountLink.objects.filter(
            student=obj.student, kind=SchoolAccessKind.STUDENT, revoked_at__isnull=True).exists():
        raise SchoolConflict("student_account_exists", "Bu o'quvchining akkaunti allaqachon bog'langan.")
    try:
        with transaction.atomic():
            link = SchoolAccountLink.objects.create(organization=obj.organization, student=obj.student, user=user,
                                                    kind=obj.kind)
    except IntegrityError:
        raise SchoolConflict("already_linked", "Bu o'quvchi allaqachon bog'langan.")
    obj.used_at, obj.used_by = timezone.now(), user
    obj.save(update_fields=["used_at", "used_by"])
    log_action(action="school_access.linked", organization=obj.organization, actor=user, target=link,
               metadata={"student": obj.student_id, "kind": obj.kind}, request=request)
    return link


@transaction.atomic
def revoke_link(*, link, user, request=None):
    locked = SchoolAccountLink.objects.select_for_update().select_related("organization").get(pk=link.pk)
    if locked.revoked_at is not None:
        raise SchoolConflict("link_not_active", "Bog'lanish allaqachon bekor qilingan.")
    locked.revoked_at, locked.revoked_by = timezone.now(), user
    locked.save(update_fields=["revoked_at", "revoked_by"])
    log_action(action="school_access.revoked", organization=locked.organization, actor=user, target=locked,
               metadata={"student": locked.student_id, "user": locked.user_id, "kind": locked.kind}, request=request)


# --- Foydalanuvchi nuqtai nazaridan ---------------------------------------------------------


def accessible(user):
    """[(o'quvchi, kirish_turi)] — to'g'ridan-to'g'ri (student/guardian) va oila (family) orqali. To'g'ridan-to'g'ri ustun."""
    out = {}
    for link in SchoolAccountLink.objects.filter(user=user, revoked_at__isnull=True).select_related(
            "student", "student__organization"):
        out[link.student_id] = (link.student, link.kind)
    child_ids = list(ParentChildLink.objects.filter(parent=user, revoked_at__isnull=True).values_list(
        "child_id", flat=True))
    if child_ids:
        for link in SchoolAccountLink.objects.filter(
                user_id__in=child_ids, kind=SchoolAccessKind.STUDENT, revoked_at__isnull=True).select_related(
                "student", "student__organization"):
            out.setdefault(link.student_id, (link.student, FAMILY))
    return sorted(out.values(), key=lambda t: (t[0].last_name, t[0].first_name, t[0].pk))


def access_for(user, student_id):
    """(o'quvchi, tur) yoki None."""
    for student, kind in accessible(user):
        if student.pk == student_id:
            return student, kind
    return None
