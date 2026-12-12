"""Yuklangan fayllarni ClamAV (clamd) bilan tekshirish.

Qo'shimcha kutubxona kerak emas: clamd'ning `INSTREAM` protokoli to'g'ridan-to'g'ri TCP orqali ishlatiladi.
Yoqish: `CLAMAV_HOST` (masalan `clamav`) va `CLAMAV_PORT` (3310). Bo'sh bo'lsa tekshiruv o'chiq.

Xatti-harakat:
- Virus topilsa — fayl rad etiladi (400, `file` maydonida xato).
- clamd ishlamasa yoki javob bermasa: `CLAMAV_REQUIRED=False` (standart) bo'lsa fayl qabul qilinadi, lekin
  `ERROR` log yoziladi; `CLAMAV_REQUIRED=True` bo'lsa yuklash `503 antivirus_unavailable` bilan to'xtaydi
  (fayl tekshirilmasdan o'tmasligi muhim bo'lgan serverlar uchun).
Fayl hajmi clamd'ning `StreamMaxLength` chegarasidan (standart 25 MB) kichik bo'lishi kerak; bizda 5 MB.
"""

import logging
import socket
import struct

from django.conf import settings
from rest_framework.exceptions import APIException, ValidationError

logger = logging.getLogger(__name__)
CHUNK = 64 * 1024


class AntivirusUnavailable(APIException):
    status_code = 503
    default_code = "antivirus_unavailable"
    default_detail = "Fayl tekshiruvi vaqtincha ishlamayapti. Keyinroq urinib ko'ring."


class ScanError(Exception):
    """clamd bilan ulanish yoki protokol xatosi."""


def enabled():
    return bool(getattr(settings, "CLAMAV_HOST", ""))


def _scan_stream(file, host, port, timeout):
    """Qaytaradi: None (toza) yoki virus nomi. Xatoda ScanError."""
    try:
        with socket.create_connection((host, port), timeout=timeout) as sock:
            sock.settimeout(timeout)
            sock.sendall(b"zINSTREAM\0")
            file.seek(0)
            while True:
                chunk = file.read(CHUNK)
                if not chunk:
                    break
                sock.sendall(struct.pack("!I", len(chunk)) + chunk)
            sock.sendall(struct.pack("!I", 0))
            reply = b""
            while not reply.endswith(b"\0") and len(reply) < 1024:
                part = sock.recv(1024)
                if not part:
                    break
                reply += part
    except OSError as exc:  # ulanish, timeout, uzilish
        raise ScanError(type(exc).__name__) from exc
    finally:
        file.seek(0)
    text = reply.rstrip(b"\0").decode("utf-8", "replace").strip()
    if text.endswith("OK"):
        return None
    if text.endswith("FOUND"):
        return text.split(":", 1)[-1].replace("FOUND", "").strip() or "virus"
    raise ScanError("noto'g'ri javob")  # ERROR (masalan hajm limiti) yoki bo'sh javob


def scan_upload(file):
    """Faylni tekshiradi. Virus bo'lsa ValidationError, clamd yo'q bo'lsa sozlamaga qarab o'tkazadi yoki 503."""
    if not enabled():
        return
    try:
        virus = _scan_stream(file, settings.CLAMAV_HOST, int(settings.CLAMAV_PORT), float(settings.CLAMAV_TIMEOUT))
    except ScanError as exc:
        logger.error("Antivirus tekshiruvi bajarilmadi: %s", exc)  # fayl nomi/ichidagi narsa logga chiqmaydi
        if getattr(settings, "CLAMAV_REQUIRED", False):
            raise AntivirusUnavailable() from exc
        return
    if virus:
        logger.warning("Antivirus virus topdi: %s", virus[:80])
        raise ValidationError({"file": ["Faylda zararli dastur topildi. Fayl qabul qilinmadi."]})


def ping():
    """clamd tirikligini tekshiradi (check_antivirus buyrug'i uchun). Qaytaradi: True/False."""
    try:
        with socket.create_connection((settings.CLAMAV_HOST, int(settings.CLAMAV_PORT)),
                                      timeout=float(settings.CLAMAV_TIMEOUT)) as sock:
            sock.sendall(b"zPING\0")
            return sock.recv(64).strip(b"\0 \n") == b"PONG"
    except OSError:
        return False
    