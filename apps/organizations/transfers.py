"""Filiallar orasida o'quvchi va xodimni o'tkazish (nazorat qilinadigan amal).

Filialni oddiy `PATCH` bilan o'zgartirish o'rniga shu servis ishlatiladi: sabab
majburiy, tarix `BranchTransfer` ga va audit jurnaliga yoziladi, faol bog'lanishlar
(guruh, sinf) boshqa filialda qolib ketmasligi tekshiriladi.
"""

from django.db import transaction
from rest_framework.exceptions import APIException, PermissionDenied, ValidationError

from apps.audit.services import log_action

from .models import Branch, BranchTransfer


class TransferConflict(APIException):
    status_code = 409

    def __init__(self, code, detail):
        super().__init__(detail=detail, code=code)


def _touch_fields(obj):
    fields = ["branch"]
    if any(f.name == "updated_at" for f in obj._meta.get_fields()):
        fields.append("updated_at")
    return fields


@transaction.atomic
def transfer_branch(*, kind, obj, to_branch_id, reason, actor_membership, name, request=None, check=None):
    """`obj` (o'quvchi yoki a'zolik) ni `to_branch_id` filialiga o'tkazadi.

    `obj` chaqiruvchi tomonidan filial chegarasi bilan olingan bo'lishi kerak.
    `check(obj, to_branch)` — obyektga xos to'siqlar (409 ko'taradi).
    """
    organization = actor_membership.organization
    reason = (reason or "").strip()
    if not reason:
        raise ValidationError({"reason": ["O'tkazish sababini kiriting."]})
    if len(reason) > 300:
        raise ValidationError({"reason": ["Sabab 300 belgidan oshmasligi kerak."]})

    # Qulf: maqsad filial (parallel faolsizlantirish) va o'tkaziladigan qator.
    to_branch = (
        Branch.objects.select_for_update()
        .filter(pk=to_branch_id, organization=organization, is_active=True)
        .first()
    )
    if to_branch is None:
        raise ValidationError({"to_branch": ["Filial topilmadi."]})
    obj = type(obj).objects.select_for_update().get(pk=obj.pk, organization=organization)

    if obj.branch_id == to_branch.pk:
        raise TransferConflict("same_branch", "Obyekt allaqachon shu filialda.")
    if check is not None:
        check(obj, to_branch)

    from_branch_id = obj.branch_id
    obj.branch = to_branch
    obj.save(update_fields=_touch_fields(obj))

    transfer = BranchTransfer.objects.create(
        organization=organization,
        kind=kind,
        target_id=obj.pk,
        target_name=name[:300],
        from_branch_id=from_branch_id,
        to_branch=to_branch,
        reason=reason,
        performed_by=actor_membership.user,
    )
    log_action(
        action=f"{kind}.branch_transferred",
        organization=organization,
        actor=actor_membership.user,
        target=obj,
        metadata={
            "from_branch": from_branch_id,
            "to_branch": to_branch.pk,
            "reason": reason,
            "transfer": transfer.pk,
        },
        request=request,
    )
    return transfer


def check_member_transfer(actor_membership):
    """Xodimni o'tkazish: o'zi bilan teng yoki yuqori rolli xodimni o'tkazib bo'lmaydi."""
    from .roles import can_assign

    def check(member, to_branch):
        if not can_assign(actor_membership.role, member.role):
            raise PermissionDenied("Bu xodimni o'tkazishga ruxsat yo'q.", code="role_forbidden")

    return check
