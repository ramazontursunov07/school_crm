from datetime import timedelta

from django.contrib.auth import get_user_model
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.utils import timezone
from rest_framework.exceptions import NotFound, PermissionDenied, ValidationError

from apps.audit.services import log_action

from . import roles
from apps.billing import services as billing

from .models import Branch, Invitation, Membership, Organization, hash_token
from .roles import Role

User = get_user_model()

INVITATION_LIFETIME = timedelta(days=7)
DEFAULT_BRANCH_NAME = "Asosiy filial"
INVALID_INVITATION = "Taklif topilmadi yoki yaroqsiz."


@transaction.atomic
def create_organization(*, user, name, type, country="UZ", request=None):
    organization = Organization.objects.create(name=name, type=type, country=country)
    Branch.objects.create(organization=organization, name=DEFAULT_BRANCH_NAME)
    Membership.objects.create(user=user, organization=organization, role=Role.OWNER)
    log_action(
        action="organization.created",
        organization=organization,
        actor=user,
        target=organization,
        metadata={"type": type},
        request=request,
    )
    return organization


def _already_invited(pending):
    if pending is not None:
        until = timezone.localtime(pending.expires_at).strftime("%d.%m.%Y")
        message = (
            f"Bu odamga taklif allaqachon yuborilgan va {until} gacha amal qiladi. "
            "Yangi taklif yuborish uchun avval eskisini bekor qiling."
        )
    else:
        message = (
            "Bu odamga taklif allaqachon yuborilgan. "
            "Yangi taklif yuborish uchun avval eskisini bekor qiling."
        )
    return ValidationError({"detail": [message]})


def _inviter_still_authorized(invitation):
    """Taklif yuborgan xodim hozir ham shu tashkilotda faol va bu rolni berish
    huquqiga egami? Aks holda kechagi taklif orqali bugun yuqori rol olinishi
    mumkin bo'lib qolardi (masalan, ishdan ketgan direktor yuborgan taklif)."""
    if invitation.invited_by_id is None:
        return False
    inviter = Membership.objects.filter(
        user_id=invitation.invited_by_id,
        organization_id=invitation.organization_id,
        is_active=True,
    ).first()
    return inviter is not None and roles.can_assign(inviter.role, invitation.role)


def _contact_q(email, phone):
    query = Q(pk__in=[])
    if email:
        query |= Q(email=email)
    if phone:
        query |= Q(phone=phone)
    return query


@transaction.atomic
def create_invitation(
    *, organization, inviter_membership, email, phone, role, branch, request=None
):
    if not roles.can_assign(inviter_membership.role, role):
        raise PermissionDenied("Bu rolni berishga ruxsat yo'q.")
    # Kutilayotgan takliflar ham o'rin band qiladi. Qulf ostida sanaladi.
    billing.ensure_within_limit(
        organization,
        kind="staff",
        current=lambda: Membership.objects.filter(organization=organization, is_active=True).count()
        + Invitation.objects.filter(
            organization=organization,
            status=Invitation.Status.PENDING,
            expires_at__gt=timezone.now(),
        ).count(),
    )

    already_member = Membership.objects.filter(
        organization=organization,
        is_active=True,
        user__in=User.objects.filter(_contact_q(email, phone)),
    )
    if already_member.exists():
        raise ValidationError({"detail": ["Bu odam allaqachon shu tashkilot xodimi."]})

    # Muddati o'tgan kutilayotgan takliflar qayta taklif qilishga to'sqinlik
    # qilmasligi uchun yopiladi.
    Invitation.objects.filter(
        organization=organization,
        status=Invitation.Status.PENDING,
        expires_at__lte=timezone.now(),
    ).filter(_contact_q(email, phone)).update(status=Invitation.Status.EXPIRED)

    pending = (
        Invitation.objects.filter(
            organization=organization, status=Invitation.Status.PENDING
        )
        .filter(_contact_q(email, phone))
        .order_by("-created_at")
        .first()
    )
    if pending is not None:
        raise _already_invited(pending)

    try:
        with transaction.atomic():
            invitation, raw_token = Invitation.create_with_token(
                organization=organization,
                branch=branch,
                email=email,
                phone=phone,
                role=role,
                invited_by=inviter_membership.user,
                expires_at=timezone.now() + INVITATION_LIFETIME,
            )
    except IntegrityError:
        # Ikki so'rov bir vaqtda kelganda ma'lumotlar bazasi cheklovi ikkinchisini
        # to'xtatadi; foydalanuvchi 500 emas, tushunarli xabar ko'radi.
        raise _already_invited(None)
    log_action(
        action="invitation.created",
        organization=organization,
        actor=inviter_membership.user,
        target=invitation,
        metadata={"role": role, "email": email, "phone": phone},
        request=request,
    )
    return invitation, raw_token


@transaction.atomic
def revoke_invitation(*, invitation, actor_membership, request=None):
    if not roles.can_assign(actor_membership.role, invitation.role):
        raise PermissionDenied("Bu taklifni bekor qilishga ruxsat yo'q.")
    # Holatni qulflab qayta o'qiymiz: shu orada taklif qabul qilingan bo'lsa,
    # eskirgan nusxa orqali uni "bekor qilingan" deb ustidan yozib yubormaymiz.
    invitation = Invitation.objects.select_for_update(of=("self",)).select_related(
        "organization"
    ).get(pk=invitation.pk)
    if invitation.status != Invitation.Status.PENDING:
        raise ValidationError({"detail": ["Bu taklif allaqachon yopilgan."]})
    if invitation.is_expired:
        raise ValidationError({"detail": ["Bu taklifning muddati allaqachon tugagan."]})
    invitation.status = Invitation.Status.REVOKED
    invitation.save(update_fields=["status"])
    log_action(
        action="invitation.revoked",
        organization=invitation.organization,
        actor=actor_membership.user,
        target=invitation,
        request=request,
    )
    return invitation


@transaction.atomic
def accept_invitation(*, user, raw_token, request=None):
    invitation = (
        Invitation.objects.select_for_update(of=("self",))
        .select_related("organization", "branch")
        .filter(token_hash=hash_token(raw_token))
        .first()
    )
    if (
        invitation is None
        or invitation.status != Invitation.Status.PENDING
        or invitation.is_expired
        or not invitation.organization.is_active
    ):
        raise ValidationError({"token": [INVALID_INVITATION]})

    # Faqat TASDIQLANGAN email/telefon hisobga olinadi: aks holda boshqa
    # odamning emailini kiritib ro'yxatdan o'tgan kishi taklifni olib qo'yardi.
    matches = (
        invitation.email and user.verified_email == invitation.email
    ) or (invitation.phone and user.verified_phone == invitation.phone)
    if not matches:
        raise ValidationError(
            {
                "token": [
                    "Taklif sizning akkauntingizga mos kelmaydi yoki "
                    "email/telefoningiz tasdiqlanmagan."
                ]
            }
        )

    if not _inviter_still_authorized(invitation):
        raise ValidationError({"token": [INVALID_INVITATION]})
    # Filial faolsizlantirilgan bo'lsa, qabul qilib bo'lmaydi. Aks holda xodim
    # "filialsiz", ya'ni BARCHA filiallarga ruxsati bor holda qo'shilib qolardi.
    branch = invitation.branch
    if branch is not None and not branch.is_active:
        raise ValidationError(
            {
                "token": [
                    "Taklif yuborilgan filial hozir faol emas. "
                    "Taklif yuborgan xodimdan yangi taklif so'rang."
                ]
            }
        )
    # Qulf tartibi: avval tashkilot, keyin a'zolik qatori (update_membership ham shunday).
    # Aks holda qayta qo'shilayotgan xodim va uni qayta faollashtirayotgan administrator
    # bir-birini kutib, deadlock'ga tushardi.
    Organization.objects.select_for_update().get(pk=invitation.organization_id)
    membership = (
        Membership.objects.select_for_update()
        .filter(user=user, organization=invitation.organization)
        .first()
    )
    if membership is not None and membership.is_active:
        raise ValidationError({"token": ["Siz allaqachon shu tashkilot xodimisiz."]})
    billing.ensure_within_limit(
        invitation.organization,
        kind="staff",
        current=lambda: Membership.objects.filter(
            organization=invitation.organization, is_active=True
        ).count(),
    )
    if membership is None:
        membership = Membership.objects.create(
            user=user,
            organization=invitation.organization,
            branch=branch,
            role=invitation.role,
        )
    else:
        membership.role = invitation.role
        membership.branch = branch
        membership.is_active = True
        membership.save()

    invitation.status = Invitation.Status.ACCEPTED
    invitation.accepted_by = user
    invitation.accepted_at = timezone.now()
    invitation.save(update_fields=["status", "accepted_by", "accepted_at"])

    log_action(
        action="invitation.accepted",
        organization=invitation.organization,
        actor=user,
        target=invitation,
        metadata={"role": invitation.role},
        request=request,
    )
    return membership


def _lock_membership_rows(target, actor_membership):
    """So'rovga aloqador qatorlarni (nishon, so'rov yuboruvchi va tashkilotning
    barcha faol egalari) BITTA so'rovda, id tartibida qulflaydi. Tartib doim
    bir xil bo'lgani uchun parallel so'rovlar bir-birini deadlock'ga tushirmaydi
    va keyingi so'rov birinchisining natijasini ko'rib turib qaror qiladi."""
    rows = (
        Membership.objects.select_for_update()
        .filter(
            Q(pk__in=[target.pk, actor_membership.pk])
            | Q(organization_id=target.organization_id, role=Role.OWNER, is_active=True)
        )
        .order_by("pk")
    )
    return {row.pk: row for row in rows}


@transaction.atomic
def update_membership(*, target, actor_membership, changes, request=None):
    """`changes`: role, branch, is_active kalitlaridan ba'zilari.

    Berilgan `target` va `actor_membership` faqat kimligini bildiradi: qarorlar
    qulflangandan keyin bazadan qayta o'qilgan YANGI holat asosida qilinadi
    (so'rov o'qilgandan beri ma'lumot o'zgargan bo'lishi mumkin)."""
    if target.organization_id != actor_membership.organization_id:
        raise PermissionDenied("Bu xodimni boshqarishga ruxsat yo'q.")
    # Obuna tugagan bo'lsa ham xodimning kirishini yopish mumkin (ishdan ketganda);
    # boshqa o'zgarishlar faqat faol obunada.
    if dict(changes) != {"is_active": False}:
        billing.ensure_can_write(target.organization)
    if changes.get("is_active") is True:
        # Qulf tartibi: avval tashkilot, keyin a'zolik qatorlari.
        Organization.objects.select_for_update().get(pk=target.organization_id)

    locked = _lock_membership_rows(target, actor_membership)
    target = locked.get(target.pk)
    if target is None:
        raise NotFound("Xodim topilmadi.")
    actor = locked.get(actor_membership.pk)
    if (
        actor is None
        or not actor.is_active
        or not roles.has_org_permission(actor, roles.MEMBERS_MANAGE)
    ):
        raise PermissionDenied("Sizning huquqlaringiz o'zgargan. Qayta urinib ko'ring.")

    organization = target.organization
    if target.user_id == actor.user_id:
        raise PermissionDenied("O'zingizning huquqlaringizni o'zgartira olmaysiz.")
    if not roles.can_assign(actor.role, target.role):
        raise PermissionDenied("Bu xodimni boshqarishga ruxsat yo'q.")
    from .permissions import forced_branch_id

    actor_branch = forced_branch_id(actor)
    if actor_branch and target.branch_id != actor_branch:
        raise PermissionDenied(
            "Siz faqat o'z filialingiz xodimlari bilan ishlay olasiz.", code="branch_forbidden"
        )

    if changes.get("is_active") is True and not target.is_active:
        billing.ensure_within_limit(
            target.organization,
            kind="staff",
            current=Membership.objects.filter(
                organization=target.organization, is_active=True
            ).count(),
        )

    new_role = changes.get("role", target.role)
    if new_role not in Role.values:
        raise ValidationError({"role": ["Bunday rol mavjud emas."]})
    if "role" in changes and not roles.can_assign(actor.role, new_role):
        raise PermissionDenied("Bu rolni berishga ruxsat yo'q.")

    new_branch = changes.get("branch", target.branch)
    if "branch" in changes:
        new_branch_id = new_branch.pk if new_branch is not None else None
        if new_branch_id != target.branch_id and not roles.has_org_permission(
            actor, roles.BRANCH_TRANSFER
        ):
            raise PermissionDenied(
                "Xodimni filialga biriktirish yoki ko'chirish faqat egasi va direktorga ruxsat etiladi.",
                code="branch_forbidden",
            )
    if "branch" in changes and new_branch is not None:
        # Filial tekshiruvdan keyin faolsizlantirilgan yoki boshqa tashkilotniki
        # bo'lishi mumkin: saqlashdan oldin yana tekshiramiz.
        if not Branch.objects.filter(
            pk=new_branch.pk, organization_id=target.organization_id, is_active=True
        ).exists():
            raise ValidationError({"branch": ["Bunday filial topilmadi."]})

    new_active = changes.get("is_active", target.is_active)
    loses_ownership = target.role == Role.OWNER and target.is_active and (
        new_role != Role.OWNER or not new_active
    )
    if loses_ownership:
        active_owners = [row for row in locked.values() if row.role == Role.OWNER and row.is_active]
        if len(active_owners) <= 1:
            raise ValidationError(
                {"detail": ["Tashkilotda kamida bitta faol ega qolishi kerak."]}
            )

    before = {
        "role": target.role,
        "branch": target.branch_id,
        "is_active": target.is_active,
    }
    target.role = new_role
    target.is_active = new_active
    target.branch = new_branch
    after = {
        "role": target.role,
        "branch": target.branch_id,
        "is_active": target.is_active,
    }
    diff = {
        key: {"old": before[key], "new": after[key]}
        for key in before
        if before[key] != after[key]
    }
    if diff:
        # Faqat o'zgargan ustunlar yoziladi: boshqa ustunlarni eskirgan
        # qiymat bilan ustidan yozib yubormaymiz.
        fields = {"branch": "branch", "role": "role", "is_active": "is_active"}
        target.save(update_fields=[fields[key] for key in diff])
        log_action(
            action="membership.updated",
            organization=organization,
            actor=actor.user,
            target=target,
            metadata={"user_id": target.user_id, "changes": diff},
            request=request,
        )
    return target
