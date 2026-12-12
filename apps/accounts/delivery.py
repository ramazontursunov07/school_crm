"""Kodlarni yuborish. Email Django orqali; SMS — `apps.notifications.sms` provayderi (SMS_PROVIDER)."""

import logging

from django.conf import settings
from django.core.mail import send_mail

from apps.notifications import sms

logger = logging.getLogger(__name__)

SUBJECT = "School CRM: tasdiqlash kodi"


def _message(code):
    return (
        f"School CRM tasdiqlash kodi: {code}\n"
        "Kod 10 daqiqa amal qiladi. Uni hech kimga aytmang. "
        "Agar kodni siz so'ramagan bo'lsangiz, bu xabarni e'tiborsiz qoldiring."
    )


def send_code(*, target, code):
    """Kodni yuboradi. Yuborilgan bo'lsa True, bo'lmasa False qaytaradi."""
    if "@" in target:
        return _send_email(target, code)
    return _send_sms(target, code)


def _send_email(email, code):
    try:
        send_mail(SUBJECT, _message(code), None, [email])
    except Exception:
        logger.exception("Tasdiqlash emailini yuborib bo'lmadi (%s)", _mask(email))
        return False
    return True


def _mask(target):
    """Log uchun: telefon/emailning faqat oxiri ko'rinadi."""
    return f"***{str(target)[-3:]}"


def _send_sms(phone, code):
    if settings.DEBUG and getattr(settings, "SHOW_CODES_IN_CONSOLE", False):
        # Faqat lokal ishlab chiqish va faqat .env'da SHOW_CODES_IN_CONSOLE=True bo'lsa.
        # Kod logga (logger) emas, to'g'ridan-to'g'ri konsolga chiqadi: log fayllariga tushmaydi.
        print(f"[SMS sinov] {phone}: {_message(code)}", flush=True)  # noqa: T201
        return True
    # Kod hech qachon logga yozilmaydi (faqat maskalangan telefon va xato turi).
    try:
        sms.send_sms(phone, _message(code))
    except sms.SmsDisabled:
        logger.error("SMS provayderi ulanmagan, kod yuborilmadi (%s).", _mask(phone))
        return False
    except sms.SmsError:
        logger.error("SMS kodini yuborib bo'lmadi (%s).", _mask(phone))
        return False
    return True
