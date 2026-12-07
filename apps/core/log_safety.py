"""Loglarda tasdiqlash kodlari oshkor bo'lmasligi uchun himoya qatlami.

1) `RedactCodesFilter`: log xabarida "kod: 123456" ko'rinishi uchrasa, raqamlar yashiriladi.
   Asosiy himoya kodni umuman logga yozmaslik (`apps/accounts/delivery.py`); bu filtr
   kelajakda tasodifan yozilib qolgan holatlar uchun.
2) `SafeConsoleEmailBackend`: `DEBUG=False` da xat matni konsolga/docker logiga chiqmaydi
   (aks holda kod serverning logiga tushib qoladi). `DEBUG=True` da oddiy console backend.
"""

import logging
import re

from django.conf import settings
from django.core.mail.backends.console import EmailBackend as ConsoleEmailBackend

_CODE = re.compile(r"(kod[a-z']*\s*[:=]?\s*)(\d{4,8})", re.IGNORECASE)


def redact(text):
    return _CODE.sub(lambda m: m.group(1) + "*" * len(m.group(2)), text)


class RedactCodesFilter(logging.Filter):
    def filter(self, record):
        try:
            message = record.getMessage()
        except Exception:
            return True
        cleaned = redact(message)
        if cleaned != message:
            record.msg, record.args = cleaned, ()
        if record.exc_text:
            record.exc_text = redact(record.exc_text)
        return True


class SafeConsoleEmailBackend(ConsoleEmailBackend):
    def write_message(self, message):
        if settings.DEBUG:
            return super().write_message(message)
        self.stream.write(
            f"[email yashirildi] kimga: {', '.join(message.to)}; mavzu: {message.subject}\n"
        )
