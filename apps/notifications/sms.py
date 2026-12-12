"""SMS yuborish: provayder (Eskiz) va xatolar. Xabar matni va to'liq telefon logga yozilmaydi."""

import json
import logging
import re
import urllib.error
import urllib.parse
import urllib.request

from django.conf import settings
from django.core.cache import cache

logger = logging.getLogger(__name__)

ESKIZ_BASE = "https://notify.eskiz.uz/api"
TOKEN_KEY = "sms:eskiz:token"
TOKEN_TTL = 60 * 60 * 24 * 25  # Eskiz tokeni ~30 kun yashaydi; oldinroq yangilaymiz
MAX_TEXT = 640


class SmsError(Exception):
    """Yuborib bo'lmadi. `retryable=True` — keyinroq qayta urinish mantiqli (tarmoq, 5xx, 429)."""

    def __init__(self, message, retryable=False):
        super().__init__(message)
        self.retryable = retryable


class SmsDisabled(SmsError):
    """SMS provayderi sozlanmagan."""

    def __init__(self):
        super().__init__("SMS provayderi sozlanmagan.", retryable=False)


def mask(phone):
    return f"***{str(phone)[-3:]}"


def normalize_phone(raw):
    """Faqat raqamlar, mamlakat kodi bilan (998901234567). Noto'g'ri bo'lsa SmsError."""
    digits = re.sub(r"\D", "", str(raw or ""))
    code = getattr(settings, "SMS_DEFAULT_COUNTRY_CODE", "998")
    if code and len(digits) == 9:
        digits = code + digits
    if not 11 <= len(digits) <= 15:
        raise SmsError("Telefon raqami noto'g'ri.")
    return digits


# --- HTTP (testlarda almashtiriladi) ---------------------------------------------------


def _post(url, fields, headers=None):
    """(status, json) qaytaradi. Tarmoq xatosi — SmsError(retryable)."""
    request = urllib.request.Request(
        url, data=urllib.parse.urlencode(fields).encode(), headers=headers or {}, method="POST")
    timeout = getattr(settings, "SMS_TIMEOUT", 10)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:  # noqa: S310
            status, raw = response.status, response.read()
    except urllib.error.HTTPError as error:
        status, raw = error.code, error.read()
    except (urllib.error.URLError, TimeoutError, OSError):
        raise SmsError("SMS provayderiga ulanib bo'lmadi.", retryable=True)
    try:
        return status, json.loads(raw or b"{}")
    except ValueError:
        return status, {}


# --- Provayderlar --------------------------------------------------------------------


class EskizProvider:
    def _login(self):
        status, body = _post(f"{ESKIZ_BASE}/auth/login", {
            "email": settings.ESKIZ_EMAIL, "password": settings.ESKIZ_PASSWORD})
        token = (body.get("data") or {}).get("token") if status == 200 else None
        if not token:
            logger.error("Eskiz: kirish rad etildi (status %s). ESKIZ_EMAIL/ESKIZ_PASSWORD ni tekshiring.", status)
            raise SmsError("SMS provayderiga kirib bo'lmadi.", retryable=status >= 500)
        cache.set(TOKEN_KEY, token, TOKEN_TTL)
        return token

    def _send(self, token, phone, text):
        return _post(f"{ESKIZ_BASE}/message/sms/send", {
            "mobile_phone": phone, "message": text, "from": settings.ESKIZ_FROM},
            {"Authorization": f"Bearer {token}"})

    def send(self, phone, text):
        token = cache.get(TOKEN_KEY) or self._login()
        status, body = self._send(token, phone, text)
        if status == 401:  # token eskirgan: bir marta yangilab qayta urinamiz
            cache.delete(TOKEN_KEY)
            status, body = self._send(self._login(), phone, text)
        if status == 200:
            return
        logger.warning("Eskiz: yuborilmadi (status %s, %s).", status, mask(phone))
        raise SmsError("SMS yuborilmadi.", retryable=status == 429 or status >= 500)


PROVIDERS = {"eskiz": EskizProvider}


def get_provider():
    cls = PROVIDERS.get(getattr(settings, "SMS_PROVIDER", ""))
    return cls() if cls else None


def send_sms(phone, text):
    """SMS yuboradi. Muvaffaqiyatsiz bo'lsa SmsError (provayder yo'q bo'lsa SmsDisabled)."""
    provider = get_provider()
    if provider is None:
        raise SmsDisabled()
    text = (text or "").strip()
    if not text:
        raise SmsError("Xabar matni bo'sh.")
    provider.send(normalize_phone(phone), text[:MAX_TEXT])
    