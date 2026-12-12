"""Serverga joylashdan oldingi tekshiruv (`python manage.py check_production`).

Har tekshiruv (daraja, xabar) qaytaradi: daraja `OK`, `WARN` yoki `FAIL`.
FAIL — shu holatda ishga tushirmaslik kerak; WARN — bilib qo'yilishi kerak bo'lgan xavf.
Django'ning o'zining `check --deploy` tekshiruviga QO'SHIMCHA: bu yerda loyihaga xos narsalar
(NUM_PROXIES, SMS provayder, Redis, webhook kalitlari, media papkasi, migratsiyalar) tekshiriladi.
Sirlarning qiymati hech qachon chiqarilmaydi, faqat ularning holati.
"""

import os
from pathlib import Path

from django.conf import settings

OK, WARN, FAIL = "OK", "WARN", "FAIL"
WEAK_DB_PASSWORDS = {"postgres", "password", "123456", "admin", "root", "school_crm", "changeme"}


def _writable(path):
    try:
        Path(path).mkdir(parents=True, exist_ok=True)
        return os.access(path, os.W_OK)
    except OSError:
        return False


def run_checks(*, check_database=True):
    out = []

    def add(level, text):
        out.append((level, text))

    # --- Asosiy ---
    add(FAIL, "DJANGO_DEBUG=True: serverda o'chirilishi shart.") if settings.DEBUG else add(OK, "DEBUG o'chiq.")
    key = settings.SECRET_KEY or ""
    if len(key) < 32 or len(set(key)) < 12:
        add(FAIL, "DJANGO_SECRET_KEY qisqa yoki oddiy. Yangisini yarating: python -c \"import secrets; print(secrets.token_urlsafe(50))\"")
    elif key.startswith("django-insecure"):
        add(FAIL, "DJANGO_SECRET_KEY namunaviy (django-insecure...).")
    else:
        add(OK, "SECRET_KEY yetarlicha uzun.")
    hosts = [h for h in settings.ALLOWED_HOSTS if h]
    if not hosts or "*" in hosts:
        add(FAIL, "DJANGO_ALLOWED_HOSTS bo'sh yoki '*': haqiqiy domenni yozing.")
    elif all(h in ("localhost", "127.0.0.1", "testserver") for h in hosts):
        add(WARN, "DJANGO_ALLOWED_HOSTS da faqat lokal manzillar bor.")
    else:
        add(OK, "ALLOWED_HOSTS sozlangan.")

    # --- HTTPS ---
    origins = list(getattr(settings, "CSRF_TRUSTED_ORIGINS", []))
    if not origins:
        add(WARN, "DJANGO_CSRF_TRUSTED_ORIGINS bo'sh: brauzerdan POST (kirish/CSRF) o'tmasligi mumkin.")
    elif any(not o.startswith("https://") for o in origins):
        add(FAIL, "CSRF_TRUSTED_ORIGINS da https:// bo'lmagan manzil bor.")
    else:
        add(OK, "CSRF_TRUSTED_ORIGINS https.")
    if not (settings.SECURE_SSL_REDIRECT and settings.SESSION_COOKIE_SECURE and settings.CSRF_COOKIE_SECURE):
        add(FAIL, "HTTPS yo'naltirish yoki 'secure' cookie yoqilmagan (DEBUG=False bo'lishi kerak).")
    else:
        add(OK, "HTTPS yo'naltirish va secure cookie yoqilgan.")
    if getattr(settings, "SECURE_PROXY_SSL_HEADER", None) is None:
        add(WARN, "DJANGO_BEHIND_PROXY yoqilmagan: nginx ortida bo'lsa HTTPS yo'naltirish cheksiz aylanib qoladi.")
    else:
        add(OK, "Proksi sarlavhasiga (X-Forwarded-Proto) ishoniladi.")
        if int(settings.REST_FRAMEWORK.get("NUM_PROXIES", 0) or 0) < 1:
            add(FAIL, "NUM_PROXIES=0: nginx ortida hamma foydalanuvchi bitta IP bo'lib ko'rinadi, throttle noto'g'ri ishlaydi. NUM_PROXIES=1 qo'ying.")
        else:
            add(OK, "NUM_PROXIES sozlangan.")
    hsts = int(getattr(settings, "SECURE_HSTS_SECONDS", 0) or 0)
    if hsts <= 0:
        add(FAIL, "HSTS o'chiq.")
    elif hsts < 31536000:
        add(WARN, f"HSTS {hsts} soniya (sinov rejimi). Hammasi ishlasa DJANGO_HSTS_SECONDS=31536000 qiling.")
    else:
        add(OK, "HSTS 1 yil.")

    # --- Ma'lumotlar bazasi, kesh, fayllar ---
    db = settings.DATABASES["default"]
    pwd = db.get("PASSWORD") or ""
    if len(pwd) < 12 or pwd.lower() in WEAK_DB_PASSWORDS:
        add(WARN, "DB_PASSWORD qisqa yoki oddiy (kamida 12 belgi tavsiya etiladi).")
    else:
        add(OK, "DB_PASSWORD yetarlicha murakkab.")
    if not getattr(settings, "REDIS_URL", ""):
        add(WARN, "REDIS_URL yo'q: throttle har gunicorn jarayonida alohida (limit ~3 baravar yumshaydi).")
    else:
        add(OK, "Redis sozlangan.")
    if _writable(settings.MEDIA_ROOT):
        add(OK, "MEDIA_ROOT yozish mumkin.")
    else:
        add(FAIL, "MEDIA_ROOT mavjud emas yoki yozib bo'lmaydi: yuklangan fayllar saqlanmaydi.")
    if getattr(settings, "CLAMAV_HOST", ""):
        add(OK, "Antivirus yoqilgan." if getattr(settings, "CLAMAV_REQUIRED", False)
            else "Antivirus yoqilgan, lekin CLAMAV_REQUIRED=False (clamd ishlamasa fayl tekshirilmay o'tadi).")
    else:
        add(WARN, "Antivirus (CLAMAV_HOST) yoqilmagan.")

    # --- Xabarlar va to'lovlar ---
    if not getattr(settings, "SMS_PROVIDER", ""):
        add(WARN, "SMS_PROVIDER yo'q: telefon tasdiqlash kodi va SMS xabarlar yuborilmaydi.")
    else:
        add(OK, "SMS provayder sozlangan.")
    if "console" in (settings.EMAIL_BACKEND or "").lower() or "locmem" in (settings.EMAIL_BACKEND or "").lower():
        add(WARN, "EMAIL_BACKEND konsolga yozadi: email haqiqatan yuborilmaydi.")
    else:
        add(OK, "Email backend haqiqiy.")
    for name in ("BILLING_WEBHOOK_SECRETS", "ADS_WEBHOOK_SECRETS"):
        secrets_map = getattr(settings, name, {}) or {}
        if not secrets_map:
            add(WARN, f"{name} bo'sh: to'lov webhooklari 404 qaytaradi (onlayn to'lov ishlamaydi).")
        elif any(len(v) < 16 for v in secrets_map.values()):
            add(FAIL, f"{name} da 16 belgidan qisqa kalit bor.")
        else:
            add(OK, f"{name} sozlangan.")

    # --- Migratsiyalar ---
    if check_database:
        try:
            from django.db import connection
            from django.db.migrations.executor import MigrationExecutor

            executor = MigrationExecutor(connection)
            pending = executor.migration_plan(executor.loader.graph.leaf_nodes())
            if pending:
                add(FAIL, f"Qo'llanmagan migratsiyalar bor ({len(pending)} ta): python manage.py migrate")
            else:
                add(OK, "Barcha migratsiyalar qo'llangan.")
        except Exception as exc:  # noqa: BLE001
            add(FAIL, f"Bazaga ulanib bo'lmadi: {type(exc).__name__}")
    return out
