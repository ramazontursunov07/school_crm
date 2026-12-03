from datetime import timedelta
from decimal import Decimal
from math import ceil

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator, RegexValidator
from django.db import models
from django.db.models import F, Q
from django.utils import timezone

from .features import FEATURES, validate_features

PRICE_MAX_DIGITS = 14
# To'langan davr tugagach tizim yana shuncha kun ishlaydi (faqat pullik obuna).
GRACE_DAYS = 3
money_field = dict(
    max_digits=PRICE_MAX_DIGITS,
    decimal_places=2,
    null=True,
    blank=True,
    validators=[MinValueValidator(Decimal("0"))],
)


class Plan(models.Model):
    """CRM tarifi. Tarif hech qachon o'chirilmaydi, faqat `is_active=False`
    qilinadi (keyinchalik obuna va hisob-fakturalar unga bog'lanadi).

    Narx o'zgartirilsa, mavjud obunachilarga ta'sir qilmasligi kerak: obuna va
    hisob-faktura narxni o'zi saqlaydi (4-bosqichning keyingi qadamlarida).
    """

    class Audience(models.TextChoices):
        ANY = "any", "Barcha turlar"
        # Qiymatlar Organization.Type bilan bir xil bo'lishi shart.
        LEARNING_CENTER = "learning_center", "O'quv markazi"
        PRIVATE_SCHOOL = "private_school", "Xususiy maktab"

    code = models.SlugField(
        "kod",
        max_length=40,
        unique=True,
        help_text="Barqaror identifikator (masalan: standard). Yaratilgandan keyin o'zgartirilmaydi.",
    )
    name = models.CharField("nomi", max_length=100)
    description = models.TextField("tavsif", blank=True)
    audience = models.CharField(
        "kimlar uchun", max_length=20, choices=Audience.choices, default=Audience.ANY
    )

    currency = models.CharField(
        "valyuta",
        max_length=3,
        default="UZS",
        validators=[
            RegexValidator(r"^[A-Z]{3}$", "Valyuta kodi 3 ta bosh harf bo'lishi kerak (masalan UZS).")
        ],
    )
    price_monthly = models.DecimalField("oylik narx", **money_field)
    price_yearly = models.DecimalField(
        "yillik narx", help_text="Bo'sh bo'lsa, tarif yillik sotilmaydi.", **money_field
    )

    # Cheklovlar. Bo'sh qiymat = cheksiz. Amalda cheklash 4-bosqichning
    # "obunani cheklash" qadamida yoqiladi.
    max_branches = models.PositiveIntegerField("filiallar soni", null=True, blank=True)
    max_staff = models.PositiveIntegerField("xodimlar soni", null=True, blank=True)
    max_students = models.PositiveIntegerField("o'quvchilar soni", null=True, blank=True)

    features = models.JSONField("imkoniyatlar", default=dict, blank=True, validators=[validate_features])

    trial_days = models.PositiveSmallIntegerField(
        "sinov muddati (kun)",
        default=14,
        validators=[MaxValueValidator(365)],
        help_text="Tashkilot bu tarifni necha kun bepul sinay oladi. 0 bo'lsa, sinov yo'q.",
    )

    is_active = models.BooleanField(
        "sotuvda", default=True, help_text="O'chirilsa, yangi obuna olib bo'lmaydi."
    )
    is_public = models.BooleanField(
        "ochiq ro'yxatda",
        default=True,
        help_text="O'chirilsa, tarif narxlar sahifasida ko'rinmaydi (alohida kelishuv uchun).",
    )
    sort_order = models.PositiveSmallIntegerField("tartib", default=0)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["sort_order", "id"]
        constraints = [
            models.CheckConstraint(
                condition=Q(price_monthly__isnull=False) | Q(price_yearly__isnull=False),
                name="plan_has_a_price",
            ),
            models.CheckConstraint(
                condition=(Q(price_monthly__isnull=True) | Q(price_monthly__gte=0))
                & (Q(price_yearly__isnull=True) | Q(price_yearly__gte=0)),
                name="plan_prices_not_negative",
            ),
        ]

    def __str__(self):
        return f"{self.name} ({self.code})"

    def clean(self):
        super().clean()
        if self.price_monthly is None and self.price_yearly is None:
            raise ValidationError("Kamida bitta narx (oylik yoki yillik) kiritilishi kerak.")

    def save(self, *args, **kwargs):
        # Tarifni faqat admin yaratadi va kam o'zgaradi, shuning uchun har saqlashda
        # to'liq tekshiramiz (JSON maydonni bazaning o'zi tekshira olmaydi).
        self.full_clean()
        super().save(*args, **kwargs)

    @property
    def yearly_discount_percent(self):
        """Yillik to'lov 12 oylik narxdan necha foiz arzon (butun songa pastga
        yaxlitlanadi, shunda mijozga ortiqcha va'da berilmaydi)."""
        if not self.price_monthly or self.price_yearly is None:
            return 0
        full_price = self.price_monthly * 12
        if self.price_yearly >= full_price:
            return 0
        return int((full_price - self.price_yearly) * 100 / full_price)

    @property
    def limits(self):
        """None = cheksiz."""
        return {
            "branches": self.max_branches,
            "staff": self.max_staff,
            "students": self.max_students,
        }

    def has_feature(self, key):
        if key not in FEATURES:
            raise KeyError(f"Noma'lum imkoniyat: {key}")
        return bool(self.features.get(key))

    def feature_map(self):
        """Barcha ma'lum imkoniyatlar: tarifda yo'qlari False bo'ladi."""
        return {key: bool(self.features.get(key)) for key in FEATURES}


class Subscription(models.Model):
    """Tashkilotning tarifdagi holati. Har bir qator alohida "shartnoma":
    sinov (trial) yoki pullik (paid). Qatorlar o'chirilmaydi, tarix bo'lib qoladi.

    Holatlar:
    - trialing: sinov davri (`trial_*` maydonlari);
    - pending: tarif va davr tanlangan, birinchi to'lov kutilmoqda;
    - active: to'langan davr ishlayapti (`current_period_*`);
    - expired: muddati tugagan;
    - converted: sinov pullik obunaga o'tgan.

    Obunani FAQAT to'lov tasdiqlanganda `services.activate_subscription`
    faollashtiradi; foydalanuvchi uchun bunday API yo'q.

    Narx tanlash paytida `price` / `currency` ga NUSXALANADI: tarif narxi keyin
    o'zgarsa, bu obuna o'zgarmaydi. Muddat tugashi vaqt bo'yicha hisoblanadi
    (`effective_status`), shuning uchun `expire_trials` kechiksa ham muddatdan
    keyin imkoniyat berilmaydi.
    """

    class Status(models.TextChoices):
        TRIALING = "trialing", "Sinov davrida"
        PENDING = "pending", "To'lov kutilmoqda"
        ACTIVE = "active", "Faol"
        EXPIRED = "expired", "Muddati tugagan"
        CONVERTED = "converted", "Pullik obunaga o'tgan"
        # Bazada saqlanmaydi, `effective_status()` hisoblaydi:
        GRACE = "grace", "Imtiyozli muddat"
        SUSPENDED = "suspended", "Cheklangan"

    class Interval(models.TextChoices):
        MONTHLY = "monthly", "Oylik"
        YEARLY = "yearly", "Yillik"

    organization = models.ForeignKey(
        "organizations.Organization",
        on_delete=models.PROTECT,
        related_name="subscriptions",
    )
    plan = models.ForeignKey(Plan, on_delete=models.PROTECT, related_name="subscriptions")
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.TRIALING)

    # Sinov (faqat sinov qatorlarida)
    trial_started_at = models.DateTimeField(null=True, blank=True)
    trial_ends_at = models.DateTimeField(null=True, blank=True)
    # Foydalanuvchi o'chirilsa bo'sh qoladi (tashkilotdagi sinov hisobi saqlanadi).
    trial_started_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
    )

    # Pullik obuna (faqat pullik qatorlarda). `billing_interval` bo'sh = sinov qatori.
    billing_interval = models.CharField(
        max_length=10, choices=Interval.choices, blank=True, default=""
    )
    # Bir davr uchun kelishilgan narx (tarifdan nusxa).
    price = models.DecimalField(
        max_digits=PRICE_MAX_DIGITS,
        decimal_places=2,
        null=True,
        blank=True,
        validators=[MinValueValidator(Decimal("0"))],
    )
    currency = models.CharField(max_length=3, blank=True, default="")
    activated_at = models.DateTimeField(null=True, blank=True)
    current_period_start = models.DateTimeField(null=True, blank=True)
    current_period_end = models.DateTimeField(null=True, blank=True)
    # Bekor qilingan: davr oxirigacha ishlaydi, imtiyozli muddat berilmaydi.
    cancelled_at = models.DateTimeField(null=True, blank=True)
    # Platforma administratori cheklagan: to'lov buni olib tashlamaydi.
    suspended_at = models.DateTimeField(null=True, blank=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        constraints = [
            # Har bir tashkilot sinovdan umri davomida faqat bir marta foydalanadi.
            models.UniqueConstraint(
                fields=["organization"],
                condition=Q(trial_ends_at__isnull=False),
                name="one_trial_per_organization",
            ),
            # Tashkilotda bir vaqtda bitta ochiq (sinov yoki faol) obuna.
            models.UniqueConstraint(
                fields=["organization"],
                condition=Q(status__in=["trialing", "active"]),
                name="one_open_subscription_per_organization",
            ),
            # Va ko'pi bilan bitta to'lov kutayotgan tanlov.
            models.UniqueConstraint(
                fields=["organization"],
                condition=Q(status="pending"),
                name="one_pending_subscription_per_organization",
            ),
            models.CheckConstraint(
                condition=Q(trial_started_at__isnull=True, trial_ends_at__isnull=True)
                | Q(
                    trial_started_at__isnull=False,
                    trial_ends_at__isnull=False,
                    trial_ends_at__gt=F("trial_started_at"),
                ),
                name="subscription_trial_dates_valid",
            ),
            # Qator yo sinov, yo pullik: ikkalasi ham, hech qaysisi ham emas.
            models.CheckConstraint(
                condition=(Q(trial_ends_at__isnull=False) & Q(billing_interval=""))
                | (Q(trial_ends_at__isnull=True) & ~Q(billing_interval="")),
                name="subscription_is_trial_or_paid",
            ),
            # Pullik qatorda narx va valyuta majburiy.
            models.CheckConstraint(
                condition=Q(billing_interval="")
                | (Q(price__isnull=False, price__gte=0) & ~Q(currency="")),
                name="subscription_paid_has_price",
            ),
            models.CheckConstraint(
                condition=Q(current_period_start__isnull=True, current_period_end__isnull=True)
                | Q(
                    current_period_start__isnull=False,
                    current_period_end__isnull=False,
                    current_period_end__gt=F("current_period_start"),
                ),
                name="subscription_period_valid",
            ),
            # Faol obunada to'langan davr bo'lishi shart.
            models.CheckConstraint(
                condition=~Q(status="active") | Q(current_period_end__isnull=False),
                name="subscription_active_has_period",
            ),
        ]

    def __str__(self):
        return f"{self.organization_id}: {self.plan_id} ({self.status})"

    @property
    def is_trial(self):
        return self.trial_ends_at is not None

    @property
    def is_paid(self):
        return bool(self.billing_interval)

    @property
    def ends_at(self):
        """Joriy muddat tugaydigan vaqt (sinov yoki to'langan davr)."""
        return self.trial_ends_at if self.is_trial else self.current_period_end

    def effective_status(self, now=None, ignore_suspension=False):
        now = now or timezone.now()
        if self.status not in (self.Status.TRIALING, self.Status.ACTIVE):
            return self.status
        if self.suspended_at is not None and not ignore_suspension:
            return self.Status.SUSPENDED
        if self.ends_at is not None and self.ends_at <= now:
            # Imtiyozli muddat faqat pullik, bekor qilinmagan obunaga (sinovga yo'q).
            if (
                self.status == self.Status.ACTIVE
                and self.cancelled_at is None
                and now < self.ends_at + timedelta(days=GRACE_DAYS)
            ):
                return self.Status.GRACE
            return self.Status.EXPIRED
        return self.status

    def is_usable(self, now=None):
        """Tashkilot hozir tarif imkoniyatlaridan foydalana oladimi."""
        return self.effective_status(now) in (
            self.Status.TRIALING,
            self.Status.ACTIVE,
            self.Status.GRACE,
        )

    def days_left(self, now=None):
        """Muddatning qolgan kunlari (to'liq bo'lmagan kun ham 1 kun hisoblanadi)."""
        now = now or timezone.now()
        if not self.is_usable(now):
            return 0
        return max(0, ceil((self.ends_at - now).total_seconds() / 86400))


# API sxemasida enum nomlari to'qnashmasligi uchun (SPECTACULAR_SETTINGS).
SubscriptionStatus = Subscription.Status


class SubscriptionInvoice(models.Model):
    """CRM obunasi uchun hisob-faktura. Faqat CRM to'lovlari: Marketplace'dagi
    pullik e'lonlar (5-bosqich) uchun alohida jadvallar ochiladi, ularning puli
    bu yerga yozilmaydi va obunaga ta'sir qilmaydi."""

    class Status(models.TextChoices):
        OPEN = "open", "To'lov kutilmoqda"
        PAID = "paid", "To'langan"
        VOID = "void", "Bekor qilingan"

    number = models.CharField("raqami", max_length=32, unique=True, editable=False)
    organization = models.ForeignKey(
        "organizations.Organization", on_delete=models.PROTECT, related_name="subscription_invoices"
    )
    # To'lov kutayotgan obuna qatori; to'langach shu qator faollashadi.
    subscription = models.ForeignKey(
        Subscription, on_delete=models.PROTECT, related_name="invoices"
    )
    # Nusxa: tarif keyin o'zgarsa ham hisob o'zgarmaydi.
    plan_name = models.CharField(max_length=100)
    billing_interval = models.CharField(max_length=10, choices=Subscription.Interval.choices)
    amount = models.DecimalField(max_digits=PRICE_MAX_DIGITS, decimal_places=2)
    currency = models.CharField(max_length=3)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.OPEN)
    expires_at = models.DateTimeField()
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )
    created_at = models.DateTimeField(auto_now_add=True)
    paid_at = models.DateTimeField(null=True, blank=True)
    voided_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        constraints = [
            models.UniqueConstraint(
                fields=["organization"], condition=Q(status="open"),
                name="one_open_invoice_per_organization",
            ),
            models.CheckConstraint(condition=Q(amount__gt=0), name="invoice_amount_positive"),
        ]

    def __str__(self):
        return f"{self.number} ({self.amount} {self.currency})"

    @property
    def is_expired(self):
        return self.status == self.Status.OPEN and self.expires_at <= timezone.now()


class SubscriptionPayment(models.Model):
    """Qabul qilingan to'lov. Faqat qo'shiladi: o'zgartirilmaydi, o'chirilmaydi."""

    class Method(models.TextChoices):
        BANK_TRANSFER = "bank_transfer", "Bank o'tkazmasi"
        CARD_TRANSFER = "card_transfer", "Kartaga o'tkazma"
        CASH = "cash", "Naqd"
        ONLINE = "online", "Onlayn to'lov xizmati"

    MANUAL = "manual"

    invoice = models.OneToOneField(
        SubscriptionInvoice, on_delete=models.PROTECT, related_name="payment"
    )
    amount = models.DecimalField(max_digits=PRICE_MAX_DIGITS, decimal_places=2)
    currency = models.CharField(max_length=3)
    method = models.CharField(max_length=20, choices=Method.choices)
    # "manual" yoki to'lov xizmati nomi.
    provider = models.CharField(max_length=30, default=MANUAL)
    # Bank hujjati / chek raqami yoki xizmatdagi tranzaksiya ID.
    external_id = models.CharField("tranzaksiya raqami", max_length=100)
    note = models.CharField(max_length=300, blank=True)
    paid_at = models.DateTimeField()
    recorded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        constraints = [
            # Bitta tranzaksiya ikki marta yozilmaydi (baza darajasida).
            models.UniqueConstraint(
                fields=["provider", "external_id"], name="unique_payment_per_provider_transaction"
            ),
        ]

    def __str__(self):
        return f"{self.provider}:{self.external_id} ({self.amount} {self.currency})"

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise ValueError("To'lov yozuvini o'zgartirib bo'lmaydi.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValueError("To'lov yozuvini o'chirib bo'lmaydi.")
    