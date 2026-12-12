"""Marketplace arizasi <-> maktab qabul arizasi (8-bosqich, 4-qadam).

Marketplace arizasida faqat ota-ona ismi, telefoni va xabar bor; bola ma'lumoti (ism, tug'ilgan sana, sinf,
o'quv yili) qabul xodimi tomonidan kiritiladi. Holatlar bir-biriga mos yuritiladi:
qabul arizasi rad etilsa -> marketplace arizasi "rad etildi", o'quvchi bo'lsa -> "qabul qilindi".
"""

import logging

from django.db import transaction

from apps.crm.models import LeadSource
from apps.marketplace.applications import ApplicationConflict, change_status
from apps.marketplace.models import Application, ApplicationStatus

from . import registry
from .models import Admission
from .services import SchoolConflict, _lock_org as _lock

logger = logging.getLogger(__name__)

CLOSED = (ApplicationStatus.WITHDRAWN, ApplicationStatus.REJECTED)


def admission_from_application(*, application, data, user, request=None):
    """Arizadan qabul arizasi yaratadi. Qaytadi: `(ariza, yangimi)`. Takrorlanmaydi."""
    with transaction.atomic():
        organization = application.organization
        _lock(organization)
        application = Application.objects.select_for_update().select_related("listing").get(pk=application.pk)
        existing = Admission.objects.filter(application=application).first()
        if existing is not None:
            return existing, False
        if application.status in CLOSED:
            raise SchoolConflict("application_closed", "Qaytarib olingan yoki rad etilgan arizadan qabul ochib bo'lmaydi.")
        payload = dict(data)
        if not payload.get("guardian_name"):
            payload["guardian_name"] = application.name
        payload.update(guardian_phone=application.phone, source=LeadSource.MARKETPLACE,
                       note=(application.message or "")[:2000], application=application)
        admission = registry.create_admission(organization=organization, user=user, data=payload, request=request)
        # Ariza ko'rib chiqila boshlandi: "yangi" bo'lsa "bog'lanildi" ga o'tadi (boshqa holat o'zgarmaydi).
        if application.status == ApplicationStatus.NEW:
            sync_application(admission, ApplicationStatus.CONTACTED, user=user, request=request)
    return admission, True


def sync_application(admission, new_status, *, user, request=None):
    """Marketplace arizasi holatini mos yuritadi. Ariza foydalanuvchi tomonidan qaytarib olingan yoki
    allaqachon yakuniy holatda bo'lsa, jim o'tkazib yuboriladi (qabul jarayonini to'xtatmaydi)."""
    if not admission.application_id:
        return
    try:
        with transaction.atomic():
            change_status(application=admission.application, new_status=new_status, user=user, request=request)
    except ApplicationConflict:
        logger.info("Marketplace arizasi holati o'zgarmadi (%s -> %s).", admission.application_id, new_status)
