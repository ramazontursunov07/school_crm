from rest_framework.exceptions import NotFound, PermissionDenied
from rest_framework.permissions import SAFE_METHODS, BasePermission, IsAuthenticated

from apps.billing.services import ensure_can_write

from . import roles
from .models import Membership


class OrganizationPermission(BasePermission):
    """Tashkilot ichidagi har bir so'rovni tekshiradi.

    1. Foydalanuvchi shu tashkilotning faol a'zosimi? Yo'q bo'lsa 404
       (tashkilot mavjudligi ham sirli qoladi).
    2. Tashkilot faolmi?
    3. Rolida shu so'rov uchun ruxsat bormi? `view.permission_map` da
       ko'rsatilmagan usul rad etiladi.
    4. O'zgartiruvchi so'rov uchun obuna faolmi? (`allow_without_subscription`
       yoki `subscription_exempt_methods` bilan istisno qilinadi.)

    Muvaffaqiyatli bo'lsa `request.organization` va `request.membership`
    o'rnatiladi.
    """

    def has_permission(self, request, view):
        membership = (
            Membership.objects.select_related("organization", "branch")
            .filter(
                user=request.user,
                organization_id=view.kwargs.get("org_id"),
                is_active=True,
            )
            .first()
        )
        if membership is None:
            raise NotFound("Tashkilot topilmadi.")

        organization = membership.organization
        if not organization.is_active and not (
            getattr(view, "allow_inactive_org", False)
            and request.method in SAFE_METHODS
        ):
            raise PermissionDenied("Tashkilot faol emas.")

        request.organization = organization
        request.membership = membership

        if request.method == "OPTIONS" or request.method not in view.allowed_methods:
            # Ruxsat etilmagan usul uchun 405 ni DRF o'zi qaytaradi.
            return True
        method = "GET" if request.method == "HEAD" else request.method
        permission = getattr(view, "permission_map", {}).get(method)
        if permission is None or not roles.has_permission(membership.role, permission):
            raise PermissionDenied("Bu amalni bajarishga ruxsat yo'q.")
        if (
            method not in SAFE_METHODS
            and not getattr(view, "allow_without_subscription", False)
            and method not in getattr(view, "subscription_exempt_methods", ())
        ):
            # Obuna (yoki sinov) faol bo'lmasa, tashkilot faqat ko'rish rejimida.
            ensure_can_write(organization)
        return True


def forced_branch_id(membership):
    """Filialga biriktirilgan (egasi/direktor bo'lmagan) xodimning filiali, aks holda None."""
    if membership.branch_id and membership.role not in (roles.Role.OWNER, roles.Role.DIRECTOR):
        return membership.branch_id
    return None


class OrganizationScopedMixin:
    """Tashkilotga tegishli view'lar uchun. `org_id` URL'dan olinadi.

    Ma'lumotni har doim `self.organization` bo'yicha filtrlang."""

    permission_classes = [IsAuthenticated, OrganizationPermission]
    permission_map = {}
    allow_inactive_org = False
    allow_without_subscription = False
    subscription_exempt_methods = ()

    @property
    def organization(self):
        return self.request.organization

    @property
    def membership(self):
        return self.request.membership

    # --- Filial chegarasi -------------------------------------------------------
    # Filialga biriktirilgan (`membership.branch`) va egasi/direktor bo'lmagan xodim
    # faqat o'z filiali ma'lumotini ko'radi va o'zgartiradi. Filialga biriktirilmagan
    # xodim butun tashkilot bilan ishlaydi (avvalgidek).

    @property
    def forced_branch_id(self):
        return forced_branch_id(self.membership)

    def branch_scope(self, qs, path="branch_id"):
        """Queryset'ni xodimning filiali bilan cheklaydi (`path` — filial ustuni yo'li)."""
        branch_id = self.forced_branch_id
        return qs.filter(**{path: branch_id}) if branch_id else qs

    def branch_staff_ids(self):
        """Filialga biriktirilgan xodim ko'ra oladigan xodimlar (o'z filialidagilar); aks holda None."""
        branch_id = self.forced_branch_id
        if not branch_id:
            return None
        return set(Membership.objects.filter(
            organization=self.organization, branch_id=branch_id).values_list("user_id", flat=True))

    def staff_scope(self, qs, field="user"):
        """Xodimga bog'langan yozuvlarni (ish haqi va h.k.) filial xodimlari bilan cheklaydi."""
        ids = self.branch_staff_ids()
        return qs if ids is None else qs.filter(**{f"{field}__in": ids})

    def check_staff(self, user_or_id):
        ids = self.branch_staff_ids()
        uid = getattr(user_or_id, "pk", user_or_id)
        if ids is not None and uid not in ids:
            from rest_framework.exceptions import ValidationError

            raise ValidationError({"user": ["Bu foydalanuvchi tashkilot xodimi emas."]})

    def enforce_branch(self, data, current=None):
        """Yozishda: filialga biriktirilgan xodim boshqa filialga yoza olmaydi.

        `data["branch"]` — Branch yoki None. Yaratishda (current=None) ko'rsatilmasa
        o'z filiali qo'yiladi. Yangilashda (current — mavjud yozuvning filiali) boshqa
        filialga ko'chirish taqiqlanadi."""
        branch_id = self.forced_branch_id
        if not branch_id:
            return data
        if "branch" in data and data["branch"] is not None and data["branch"].pk != branch_id:
            raise PermissionDenied("Siz faqat o'z filialingiz bilan ishlay olasiz.", code="branch_forbidden")
        if current is None and data.get("branch") is None:
            from .models import Branch

            data["branch"] = Branch.objects.filter(pk=branch_id).first()
        if current is not None and "branch" in data and data["branch"] is None:
            raise PermissionDenied("Siz faqat o'z filialingiz bilan ishlay olasiz.", code="branch_forbidden")
        return data

    def reject_branch_change(self, data, current):
        """Mavjud yozuvning filialini oddiy `PATCH` bilan o'zgartirib bo'lmaydi: faqat
        `transfer-branch` amali orqali (sabab, tarix va audit bilan)."""
        if "branch" in data:
            new_id = data["branch"].pk if data["branch"] is not None else None
            if new_id != current.branch_id:
                from rest_framework.exceptions import ValidationError

                raise ValidationError(
                    {"branch": ["Filialni o'zgartirish uchun transfer-branch amalidan foydalaning."]},
                    code="use_transfer",
                )
        return data

    def get_serializer_context(self):
        context = super().get_serializer_context()
        if hasattr(self.request, "organization"):
            context["organization"] = self.request.organization
            context["membership"] = self.request.membership
        return context
