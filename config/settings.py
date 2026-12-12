import os
import sys
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")

SECRET_KEY = os.environ["DJANGO_SECRET_KEY"]
DEBUG = os.getenv("DJANGO_DEBUG", "False") == "True"
ALLOWED_HOSTS = [
    host.strip()
    for host in os.getenv("DJANGO_ALLOWED_HOSTS", "").split(",")
    if host.strip()
]

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",

    "apps.accounts",
    "rest_framework",
    "drf_spectacular",
    "apps.core",
    "apps.organizations",
    "apps.audit",
    "apps.family",
    "apps.billing",
    "apps.marketplace",
    "apps.crm",
    "apps.notifications",
    "apps.school",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",  # admin/DRF statik fayllari
    "apps.core.middleware.RequestSizeLimitMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]

WSGI_APPLICATION = "config.wsgi.application"

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": os.environ["DB_NAME"],
        "USER": os.environ["DB_USER"],
        "PASSWORD": os.environ["DB_PASSWORD"],
        "HOST": os.getenv("DB_HOST", "localhost"),
        "PORT": os.getenv("DB_PORT", "5432"),
    }
}

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

LANGUAGE_CODE = "uz"
TIME_ZONE = "Asia/Tashkent"
USE_I18N = True
USE_TZ = True

STATIC_URL = "static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
# Yuklangan fayllar (CRM materiallari). Serverda tashqi hajmga ko'rsating: MEDIA_ROOT=/var/lib/school_crm/media
MEDIA_ROOT = Path(os.getenv("MEDIA_ROOT", str(BASE_DIR / "media")))

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

AUTH_USER_MODEL = "accounts.User"

if "test" in sys.argv:
    # Testlar tez ishlashi uchun (parol xeshlash sekin). Faqat `manage.py test`.
    PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]

REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": [
        # Sessiya birinchi: kirmagan foydalanuvchiga 403 (mavjud xatti-harakat).
        # Mobil ilova `Authorization: Bearer <token>` bilan kiradi.
        "rest_framework.authentication.SessionAuthentication",
        "apps.accounts.authentication.DeviceTokenAuthentication",
    ],
    # Faqat JSON. Fayl yuklaydigan view'lar MultiPartParser'ni o'zi qo'shadi.
    "DEFAULT_PARSER_CLASSES": ["rest_framework.parsers.JSONParser"],
    "DEFAULT_PERMISSION_CLASSES": [
        "rest_framework.permissions.IsAuthenticated",
    ],
    "DEFAULT_PAGINATION_CLASS": "rest_framework.pagination.PageNumberPagination",
    "PAGE_SIZE": 20,
    "DEFAULT_SCHEMA_CLASS": "drf_spectacular.openapi.AutoSchema",
    "EXCEPTION_HANDLER": "apps.core.exceptions.api_exception_handler",
    "TEST_REQUEST_DEFAULT_FORMAT": "json",
    # X-Forwarded-For soxtalashtirilishi mumkin. Proksi ortida bu qiymat
    # serverga joylashda .env dagi NUM_PROXIES bilan o'zgartiriladi.
    "NUM_PROXIES": int(os.getenv("NUM_PROXIES", "0")),
    "DEFAULT_THROTTLE_RATES": {
        "login_ip": "20/min",
        "login_identifier": "10/hour",
        "register_ip": "5/hour",
        "code_request_ip": "10/hour",
        "password_reset_ip": "10/hour",
        "password_reset_identifier": "10/hour",
        "invitation_accept": "10/hour",
        "family_accept": "10/hour",
        "family_invite": "20/hour",
        "school_claim": "10/hour",
        "export": "30/hour",
        "public_catalog": "120/min",
        "review_write": "30/hour",
        "saved_write": "120/hour",
        "application_create": "10/hour",
        "report_create": "20/hour",
        "invoice_create": "20/hour",
        "billing_webhook": "120/min",
        "promotion_create": "20/hour",
        "ads_webhook": "120/min",
        "admin_login_ip": "10/min",
        "admin_login_user": "20/hour",
    },
}

SPECTACULAR_SETTINGS = {
    "TITLE": "School CRM API",
    "VERSION": "1.0.0",
    "SERVE_INCLUDE_SCHEMA": False,
    # Bir xil nomli (role, status) turli enumlar to'qnashmasligi uchun nomlar.
    "ENUM_NAME_OVERRIDES": {
        "BillingIntervalEnum": "apps.billing.models.Subscription.Interval",
        "MemberRoleEnum": "apps.organizations.roles.Role",
        "FamilyRoleEnum": "apps.family.models.FamilyRole",
        "InvitationStatusEnum": "apps.organizations.models.InvitationStatus",
        "SubscriptionStatusEnum": "apps.billing.models.SubscriptionStatus",
        "ListingStatusEnum": "apps.marketplace.models.ListingStatus",
        "ReviewStatusEnum": "apps.marketplace.models.ReviewStatus",
        "ApplicationStatusEnum": "apps.marketplace.models.ApplicationStatus",
        "GuardianRelationEnum": "apps.crm.models.Relation",
        "StudentStatusEnum": "apps.crm.models.StudentStatus",
        "LeadStatusEnum": "apps.crm.models.LeadStatus",
        "LeadSourceEnum": "apps.crm.models.LeadSource",
        "GroupStatusEnum": "apps.crm.models.GroupStatus",
        "EnrollmentStatusEnum": "apps.crm.models.EnrollmentStatus",
        "LessonStatusEnum": "apps.crm.models.LessonStatus",
        "AttendanceStatusEnum": "apps.crm.models.AttendanceStatus",
        "ListingKindEnum": "apps.marketplace.models.ListingKind",
        "PayMethodEnum": "apps.crm.models.PayMethod",
        "RecordStatusEnum": "apps.crm.models.RecordStatus",
        "ExpenseCategoryEnum": "apps.crm.models.ExpenseCategory",
        "SalaryKindEnum": "apps.crm.models.SalaryKind",
        "SheetStatusEnum": "apps.crm.models.SheetStatus",
        "SalaryPaymentKindEnum": "apps.crm.models.SalaryPaymentKind",
        "AssessmentKindEnum": "apps.crm.models.AssessmentKind",
        "HomeworkStatusEnum": "apps.crm.models.HomeworkStatus",
        "ReportStatusEnum": "apps.marketplace.models.ReportStatus",
        "ReportReasonEnum": "apps.marketplace.models.ReportReason",
        "PromotionStatusEnum": "apps.marketplace.models.PromotionStatus",
        "PromotionInvoiceStatusEnum": "apps.marketplace.models.PromotionInvoice.Status",
        "SchoolStudentStatusEnum": "apps.school.models.SchoolStudentStatus",
        "SchoolEnrollmentStatusEnum": "apps.school.models.EnrollmentStatus",
        "AdmissionStatusEnum": "apps.school.models.AdmissionStatus",
        "GenderEnum": "apps.school.models.Gender",
        "ClassroomKindEnum": "apps.school.models.ClassroomKind",
        "HolidayKindEnum": "apps.school.models.HolidayKind",
        "SchoolGradeKindEnum": "apps.school.models.SchoolGradeKind",
        "SchoolExamKindEnum": "apps.school.models.SchoolExamKind",
        "SchoolHomeworkStatusEnum": "apps.school.models.SchoolHomeworkStatus",
        "SchoolExamResultStatusEnum": "apps.school.models.SchoolExamResultStatus",
    },
    "SERVE_PERMISSIONS": [
        "rest_framework.permissions.AllowAny"
        if DEBUG
        else "rest_framework.permissions.IsAdminUser"
    ],
}

# Email: lokalda kodlar konsolga chiqadi. Serverda SMTP sozlamalari .env'dan.
EMAIL_BACKEND = os.getenv("EMAIL_BACKEND", "apps.core.log_safety.SafeConsoleEmailBackend")
# Faqat lokal ishlab chiqishda (DEBUG=True) SMS kodini konsolga chiqarish.
SHOW_CODES_IN_CONSOLE = os.getenv("SHOW_CODES_IN_CONSOLE", "False") == "True"
# SMS provayderi: "eskiz" yoki bo'sh (o'chiq). Bo'sh bo'lsa telefonga kod yuborilmaydi (503).
SMS_PROVIDER = os.getenv("SMS_PROVIDER", "")
ESKIZ_EMAIL = os.getenv("ESKIZ_EMAIL", "")
ESKIZ_PASSWORD = os.getenv("ESKIZ_PASSWORD", "")
ESKIZ_FROM = os.getenv("ESKIZ_FROM", "4546")
SMS_TIMEOUT = int(os.getenv("SMS_TIMEOUT", "10"))
SMS_DEFAULT_COUNTRY_CODE = os.getenv("SMS_DEFAULT_COUNTRY_CODE", "998")
EMAIL_HOST = os.getenv("EMAIL_HOST", "localhost")
EMAIL_PORT = int(os.getenv("EMAIL_PORT", "25"))
EMAIL_HOST_USER = os.getenv("EMAIL_HOST_USER", "")
EMAIL_HOST_PASSWORD = os.getenv("EMAIL_HOST_PASSWORD", "")
EMAIL_USE_TLS = os.getenv("EMAIL_USE_TLS", "False") == "True"
DEFAULT_FROM_EMAIL = os.getenv("DEFAULT_FROM_EMAIL", "School CRM <no-reply@localhost>")

# Keshlash va so'rovlar sonini cheklash (throttle) hisoblagichlari. Gunicorn'da bir necha
# worker bor: har birining xotirasi alohida bo'lgani uchun cheklov ular orasida bo'linib
# ketardi. Shu sababli serverda Redis (REDIS_URL) ishlatiladi. REDIS_URL yo'q bo'lsa yoki
# testlar ishlayotgan bo'lsa, oddiy xotira keshi (testlar `cache.clear()` ishlatadi).
REDIS_URL = os.getenv("REDIS_URL", "")
if REDIS_URL and "test" not in sys.argv:
    CACHES = {
        "default": {
            "BACKEND": "apps.core.cache.ResilientRedisCache",  # Redis o'chsa jarayon xotirasiga o'tadi
            "LOCATION": REDIS_URL,
            "KEY_PREFIX": "school_crm",
            "OPTIONS": {"socket_connect_timeout": 2, "socket_timeout": 2},
        }
    }
else:
    CACHES = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}

LOG_DIR = BASE_DIR / "logs"
LOG_DIR.mkdir(exist_ok=True)

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "filters": {"redact_codes": {"()": "apps.core.log_safety.RedactCodesFilter"}},
    "formatters": {
        "standard": {"format": "{asctime} {levelname} {name}: {message}", "style": "{"},
    },
    "handlers": {
        "console": {
            "class": "logging.StreamHandler",
            "formatter": "standard",
            "filters": ["redact_codes"],
        },
        "error_file": {
            "class": "logging.handlers.RotatingFileHandler",
            "filename": LOG_DIR / "errors.log",
            "maxBytes": 5 * 1024 * 1024,
            "backupCount": 5,
            "encoding": "utf-8",
            "level": "ERROR",
            "formatter": "standard",
            "filters": ["redact_codes"],
            "delay": True,
        },
    },
    "root": {"handlers": ["console", "error_file"], "level": "INFO"},
    "loggers": {
        "django": {
            "handlers": ["console", "error_file"],
            "level": "INFO",
            "propagate": False,
        },
    },
}

# So'rov hajmi: `RequestSizeLimitMiddleware` (JSON 1 MB, fayl so'rovi 12 MB).
# Fayllar bunga kirmaydi, ular `apps/core/uploads.py` da tekshiriladi.
DATA_UPLOAD_MAX_MEMORY_SIZE = 1 * 1024 * 1024
DATA_UPLOAD_MAX_NUMBER_FIELDS = 200
API_MAX_JSON_BODY = 1 * 1024 * 1024
API_MAX_UPLOAD_BODY = 12 * 1024 * 1024  # 5 MB fayl + zaxira

# Antivirus (ClamAV, clamd). `CLAMAV_HOST` bo'sh bo'lsa tekshiruv o'chiq. `CLAMAV_REQUIRED=True` bo'lsa clamd ishlamaganda
# yuklash 503 bilan to'xtaydi (aks holda fayl tekshirilmay qabul qilinadi va xato logga yoziladi).
CLAMAV_HOST = os.getenv("CLAMAV_HOST", "")
CLAMAV_PORT = int(os.getenv("CLAMAV_PORT", "3310"))
CLAMAV_TIMEOUT = float(os.getenv("CLAMAV_TIMEOUT", "10"))
CLAMAV_REQUIRED = os.getenv("CLAMAV_REQUIRED", "False") == "True"

SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Lax"
CSRF_COOKIE_SAMESITE = "Lax"
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_REFERRER_POLICY = "same-origin"
X_FRAME_OPTIONS = "DENY"

# Brauzerdan keladigan POST so'rovlar uchun ishonchli manzillar
# (masalan: https://crm.example.uz). Vergul bilan.
CSRF_TRUSTED_ORIGINS = [
    origin.strip()
    for origin in os.getenv("DJANGO_CSRF_TRUSTED_ORIGINS", "").split(",")
    if origin.strip()
]

if not DEBUG:
    SECURE_SSL_REDIRECT = True
    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True
    # HSTS oldin 1 soat bilan sinab ko'riladi; hammasi to'g'ri ishlasa 31536000 (1 yil).
    SECURE_HSTS_SECONDS = int(os.getenv("DJANGO_HSTS_SECONDS", "3600"))
    # Faqat butun domen va barcha subdomenlar HTTPS'da ishlashiga ishonch bo'lsagina yoqing (qaytarib bo'lmaydi).
    SECURE_HSTS_INCLUDE_SUBDOMAINS = os.getenv("DJANGO_HSTS_INCLUDE_SUBDOMAINS", "False") == "True"
    SECURE_HSTS_PRELOAD = os.getenv("DJANGO_HSTS_PRELOAD", "False") == "True"
    # Nginx/yuklama balansirovshchigi HTTPS'ni o'zi tugatsa, `X-Forwarded-Proto`
    # sarlavhasiga ishonish kerak. Aks holda SSL redirect cheksiz aylanadi.
    # FAQAT proksi bu sarlavhani o'zi qo'ysa yoqing.
    if os.getenv("DJANGO_BEHIND_PROXY", "False") == "True":
        SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")

# To'lov xizmatlari: "nom=maxfiy_kalit" juftliklari, vergul bilan (faqat .env'da).
# Bu yerda ko'rsatilmagan xizmatning webhook manzili 404 qaytaradi.
BILLING_WEBHOOK_SECRETS = dict(
    pair.split("=", 1)
    for pair in os.getenv("BILLING_WEBHOOK_SECRETS", "").split(",")
    if "=" in pair
)
BILLING_WEBHOOK_TOLERANCE_SECONDS = 300

# Reklama (pullik e'lon) to'lovlari uchun ALOHIDA kalitlar: CRM obunasi kalitlari bilan
# aralashmaydi. Format xuddi shunday: "nom=maxfiy_kalit,..." (faqat .env'da).
ADS_WEBHOOK_SECRETS = dict(
    pair.split("=", 1)
    for pair in os.getenv("ADS_WEBHOOK_SECRETS", "").split(",")
    if "=" in pair
)
