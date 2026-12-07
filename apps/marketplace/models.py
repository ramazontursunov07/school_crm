import secrets

from django.conf import settings
from django.db import models
from django.utils.text import slugify

from apps.organizations.models import Organization


class Region(models.TextChoices):
    TASHKENT_CITY = "tashkent_city", "Toshkent shahri"
    TASHKENT = "tashkent", "Toshkent viloyati"
    ANDIJAN = "andijan", "Andijon"
    BUKHARA = "bukhara", "Buxoro"
    FERGANA = "fergana", "Farg'ona"
    JIZZAKH = "jizzakh", "Jizzax"
    KHOREZM = "khorezm", "Xorazm"
    NAMANGAN = "namangan", "Namangan"
    NAVOIY = "navoiy", "Navoiy"
    KASHKADARYA = "kashkadarya", "Qashqadaryo"
    SAMARKAND = "samarkand", "Samarqand"
    SIRDARYA = "sirdarya", "Sirdaryo"
    SURKHANDARYA = "surkhandarya", "Surxondaryo"
    KARAKALPAKSTAN = "karakalpakstan", "Qoraqalpog'iston"


class ListingKind(models.TextChoices):
    CENTER = "center", "O'quv markazi"
    SCHOOL = "school", "Maktab"
    TEACHER = "teacher", "Ustoz"
    COURSE = "course", "Kurs"


class ListingStatus(models.TextChoices):
    DRAFT = "draft", "Qoralama"
    PUBLISHED = "published", "Nashr etilgan"
    ARCHIVED = "archived", "Arxivlangan"
    # Moderator bloklagan: egasi tahrirlay, nashr qila va arxivlay olmaydi.
    BLOCKED = "blocked", "Bloklangan"


def generate_listing_slug(title):
    base = slugify(title)[:80] or "elon"
    slug = base
    while Listing.objects.filter(slug=slug).exists():
        slug = f"{base}-{secrets.token_hex(3)}"
    return slug


class Listing(models.Model):
    """Marketplace e'loni. Har bir e'lon bitta tashkilotga tegishli."""

    organization = models.ForeignKey(
        Organization, on_delete=models.CASCADE, related_name="listings"
    )
    kind = models.CharField("turi", max_length=10, choices=ListingKind.choices)
    title = models.CharField("sarlavha", max_length=200)
    slug = models.SlugField(max_length=100, unique=True, editable=False)
    description = models.TextField("tavsif", blank=True, max_length=5000)
    region = models.CharField("hudud", max_length=20, choices=Region.choices)
    city = models.CharField("shahar/tuman", max_length=100, blank=True)
    address = models.CharField("manzil", max_length=300, blank=True)
    phone = models.CharField("telefon", max_length=20, blank=True)
    price_from = models.DecimalField(
        "narx (dan)", max_digits=12, decimal_places=2, null=True, blank=True
    )
    currency = models.CharField(max_length=3, default="UZS")
    status = models.CharField(
        max_length=10, choices=ListingStatus.choices, default=ListingStatus.DRAFT
    )
    published_at = models.DateTimeField(null=True, blank=True)
    # Bloklash sababi: e'lon egasi ko'radi.
    moderation_note = models.TextField("moderator izohi", blank=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        on_delete=models.SET_NULL,
        related_name="+",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        indexes = [
            models.Index(fields=["status", "region", "kind"]),
            # Katalog saralashi: faqat nashr etilgan e'lonlar uchun qisman indekslar.
            models.Index(
                fields=["-published_at", "-id"],
                condition=models.Q(status="published"),
                name="listing_pub_newest_idx",
            ),
            models.Index(
                fields=["price_from", "id"],
                condition=models.Q(status="published"),
                name="listing_pub_price_asc_idx",
            ),
            models.Index(
                fields=["-price_from", "id"],
                condition=models.Q(status="published"),
                name="listing_pub_price_desc_idx",
            ),
            # Trigram (qidiruv) indekslari migratsiyada RunSQL bilan yaratiladi (0007).
        ]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(price_from__isnull=True)
                          | models.Q(price_from__gte=0),
                name="listing_price_non_negative",
            ),
        ]

    def __str__(self):
        return self.title

    def save(self, *args, **kwargs):
        if not self.slug:
            self.slug = generate_listing_slug(self.title)
        super().save(*args, **kwargs)


class ReviewStatus(models.TextChoices):
    VISIBLE = "visible", "Ko'rinadi"
    HIDDEN = "hidden", "Yashirilgan"


class Review(models.Model):
    """E'longa sharh. Bir foydalanuvchi bir e'longa bitta sharh qoldiradi
    (qayta yuborsa, sharh yangilanadi). Yashirish faqat admin (moderatsiya) qo'lida."""

    listing = models.ForeignKey(Listing, on_delete=models.CASCADE, related_name="reviews")
    # Foydalanuvchi o'chirilsa, sharh qoladi (muallifsiz).
    author = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        on_delete=models.SET_NULL,
        related_name="+",
    )
    rating = models.PositiveSmallIntegerField("baho")
    text = models.TextField("matn", blank=True, max_length=2000)
    status = models.CharField(
        max_length=10, choices=ReviewStatus.choices, default=ReviewStatus.VISIBLE
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        indexes = [models.Index(fields=["listing", "status"], name="review_listing_status_idx")]
        constraints = [
            models.UniqueConstraint(
                fields=["listing", "author"], name="one_review_per_author_per_listing"
            ),
            models.CheckConstraint(
                condition=models.Q(rating__gte=1, rating__lte=5),
                name="review_rating_1_to_5",
            ),
        ]

    def __str__(self):
        return f"{self.listing_id}: {self.rating}"


class SavedListing(models.Model):
    """Foydalanuvchi saqlagan e'lon. Bir e'lon bir foydalanuvchi uchun bir marta saqlanadi."""

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="saved_listings"
    )
    listing = models.ForeignKey(Listing, on_delete=models.CASCADE, related_name="saved_by")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        constraints = [
            models.UniqueConstraint(
                fields=["user", "listing"], name="one_saved_per_user_listing"
            ),
        ]

    def __str__(self):
        return f"{self.user_id} -> {self.listing_id}"


class ApplicationStatus(models.TextChoices):
    NEW = "new", "Yangi"
    CONTACTED = "contacted", "Bog'lanildi"
    ACCEPTED = "accepted", "Qabul qilindi"
    REJECTED = "rejected", "Rad etildi"
    WITHDRAWN = "withdrawn", "Qaytarib olindi"


ACTIVE_APPLICATION_STATUSES = (ApplicationStatus.NEW, ApplicationStatus.CONTACTED)


class Application(models.Model):
    """E'longa ariza. Foydalanuvchi o'zi kiritgan ism, telefon va xabarni tashkilotga yuboradi.
    Bir foydalanuvchining bir e'longa bir vaqtda bitta faol (yangi / bog'lanildi) arizasi bo'ladi."""

    listing = models.ForeignKey(Listing, on_delete=models.PROTECT, related_name="applications")
    # Tashkilot e'londan nusxalanadi: tashkilot arizalarini tez va xavfsiz saralash uchun.
    organization = models.ForeignKey(
        Organization, on_delete=models.PROTECT, related_name="applications"
    )
    applicant = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+"
    )
    name = models.CharField("ism", max_length=100)
    phone = models.CharField("telefon", max_length=20)
    message = models.TextField("xabar", blank=True, max_length=1000)
    status = models.CharField(
        max_length=10, choices=ApplicationStatus.choices, default=ApplicationStatus.NEW
    )
    handled_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    handled_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        indexes = [
            models.Index(fields=["organization", "status"], name="application_org_status_idx")
        ]
        constraints = [
            models.UniqueConstraint(
                fields=["listing", "applicant"],
                condition=models.Q(status__in=["new", "contacted"]),
                name="one_active_application_per_user_listing",
            ),
        ]

    def __str__(self):
        return f"{self.listing_id}: {self.name} ({self.status})"


class ReportReason(models.TextChoices):
    SPAM = "spam", "Spam"
    FRAUD = "fraud", "Aldov / firibgarlik"
    WRONG_INFO = "wrong_info", "Noto'g'ri ma'lumot"
    INAPPROPRIATE = "inappropriate", "Nomaqbul mazmun"
    OTHER = "other", "Boshqa"


class ReportStatus(models.TextChoices):
    OPEN = "open", "Ko'rib chiqilmoqda"
    ACTION_TAKEN = "action_taken", "Chora ko'rildi"
    DISMISSED = "dismissed", "Asossiz deb topildi"


class Report(models.Model):
    """Shikoyat: e'lon yoki sharh haqida. Aynan bittasi ko'rsatiladi.
    Shikoyatni faqat moderator (admin) ko'rib chiqadi; shikoyatchi shaxsi e'lon egasiga ko'rinmaydi."""

    reporter = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+"
    )
    listing = models.ForeignKey(
        Listing, null=True, blank=True, on_delete=models.CASCADE, related_name="reports"
    )
    review = models.ForeignKey(
        Review, null=True, blank=True, on_delete=models.CASCADE, related_name="reports"
    )
    reason = models.CharField("sabab", max_length=20, choices=ReportReason.choices)
    details = models.TextField("tafsilot", blank=True, max_length=500)
    status = models.CharField(
        max_length=15, choices=ReportStatus.choices, default=ReportStatus.OPEN
    )
    resolution_note = models.TextField("moderator izohi", blank=True)
    resolved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    resolved_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        indexes = [models.Index(fields=["status", "created_at"], name="report_status_created_idx")]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(listing__isnull=False, review__isnull=True)
                          | models.Q(listing__isnull=True, review__isnull=False),
                name="report_exactly_one_target",
            ),
            # Bir foydalanuvchi bir e'lon/sharh haqida bir vaqtda bitta ochiq shikoyat yuboradi.
            models.UniqueConstraint(
                fields=["reporter", "listing"],
                condition=models.Q(status="open"),
                name="one_open_report_per_user_listing",
            ),
            models.UniqueConstraint(
                fields=["reporter", "review"],
                condition=models.Q(status="open"),
                name="one_open_report_per_user_review",
            ),
        ]

    def __str__(self):
        return f"{self.pk}: {self.reason} ({self.status})"


# --- Pullik e'lonlar va reklama joylari (5-bosqich) ---------------------------
# CRM obunasidan ALOHIDA jadvallar: bu pul `apps.billing` ga yozilmaydi va
# tashkilotning CRM obunasiga ta'sir qilmaydi.

AD_PRICE_DIGITS = 14


class AdPlacement(models.Model):
    """Reklama joyi (masalan, bosh sahifa tepasi). Platforma administratori boshqaradi."""

    code = models.SlugField("kodi", max_length=40, unique=True)
    name = models.CharField("nomi", max_length=100)
    description = models.CharField("tavsif", max_length=300, blank=True)
    max_slots = models.PositiveSmallIntegerField("joylar soni", default=3)
    price_per_day = models.DecimalField("kunlik narx", max_digits=AD_PRICE_DIGITS, decimal_places=2)
    currency = models.CharField(max_length=3, default="UZS")
    max_days = models.PositiveSmallIntegerField("eng ko'p kun", default=30)
    is_active = models.BooleanField("faol", default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["code"]
        constraints = [
            models.CheckConstraint(condition=models.Q(max_slots__gte=1), name="placement_slots_positive"),
            models.CheckConstraint(condition=models.Q(price_per_day__gt=0), name="placement_price_positive"),
            models.CheckConstraint(
                condition=models.Q(max_days__gte=1, max_days__lte=365), name="placement_max_days_range"
            ),
        ]

    def __str__(self):
        return self.name


class PromotionStatus(models.TextChoices):
    PENDING = "pending", "To'lov kutilmoqda"
    ACTIVE = "active", "Faol"
    CANCELLED = "cancelled", "Bekor qilingan"
    EXPIRED = "expired", "Muddati tugagan"
    # To'lov keldi, lekin joy band bo'lib qolgan: pul qaytariladi (qo'lda).
    REFUND_REQUIRED = "refund_required", "Pul qaytarilishi kerak"


class Promotion(models.Model):
    """E'lonni reklama joyida ko'rsatish buyurtmasi. To'lov kelgach `days` kun ishlaydi.
    Muddat tugashi saqlanmaydi, sanalardan hisoblanadi (`ends_at`)."""

    listing = models.ForeignKey(Listing, on_delete=models.PROTECT, related_name="promotions")
    organization = models.ForeignKey(Organization, on_delete=models.CASCADE, related_name="promotions")
    placement = models.ForeignKey(AdPlacement, on_delete=models.PROTECT, related_name="promotions")
    days = models.PositiveSmallIntegerField("kunlar")
    status = models.CharField(max_length=20, choices=PromotionStatus.choices, default=PromotionStatus.PENDING)
    # To'lov kutilayotganda joy shu vaqtgacha band qilinadi.
    reserved_until = models.DateTimeField(null=True, blank=True)
    starts_at = models.DateTimeField(null=True, blank=True)
    ends_at = models.DateTimeField(null=True, blank=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+"
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        indexes = [
            models.Index(fields=["placement", "status", "ends_at"]),
            # Katalogdagi `is_promoted` (Exists) tekshiruvi uchun.
            models.Index(fields=["listing", "status", "ends_at"], name="promotion_listing_live_idx"),
        ]
        constraints = [
            models.CheckConstraint(condition=models.Q(days__gte=1, days__lte=365), name="promotion_days_range"),
            # Bitta e'lon bitta joyda bir vaqtda bitta ochiq (kutilayotgan/faol) buyurtmaga ega.
            models.UniqueConstraint(
                fields=["listing", "placement"],
                condition=models.Q(status__in=["pending", "active"]),
                name="one_open_promotion_per_listing_placement",
            ),
        ]


def generate_promotion_invoice_number():
    while True:
        number = f"ADS-{secrets.token_hex(5).upper()}"
        if not PromotionInvoice.objects.filter(number=number).exists():
            return number


class PromotionInvoice(models.Model):
    class Status(models.TextChoices):
        OPEN = "open", "To'lov kutilmoqda"
        PAID = "paid", "To'langan"
        VOID = "void", "Bekor qilingan"

    number = models.CharField("raqami", max_length=32, unique=True, editable=False)
    promotion = models.OneToOneField(Promotion, on_delete=models.PROTECT, related_name="invoice")
    amount = models.DecimalField(max_digits=AD_PRICE_DIGITS, decimal_places=2)
    currency = models.CharField(max_length=3)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.OPEN)
    created_at = models.DateTimeField(auto_now_add=True)
    paid_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        constraints = [
            models.CheckConstraint(condition=models.Q(amount__gt=0), name="promotion_invoice_amount_positive"),
        ]

    def save(self, *args, **kwargs):
        if not self.number:
            self.number = generate_promotion_invoice_number()
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.number} ({self.amount} {self.currency})"


class PromotionPayment(models.Model):
    """Reklama to'lovi. Faqat qo'shiladi: o'zgartirilmaydi, o'chirilmaydi."""

    MANUAL = "manual"

    class Method(models.TextChoices):
        BANK_TRANSFER = "bank_transfer", "Bank o'tkazmasi"
        CARD_TRANSFER = "card_transfer", "Kartaga o'tkazma"
        CASH = "cash", "Naqd"
        ONLINE = "online", "Onlayn to'lov xizmati"

    invoice = models.OneToOneField(PromotionInvoice, on_delete=models.PROTECT, related_name="payment")
    amount = models.DecimalField(max_digits=AD_PRICE_DIGITS, decimal_places=2)
    currency = models.CharField(max_length=3)
    method = models.CharField(max_length=20, choices=Method.choices)
    provider = models.CharField(max_length=30, default=MANUAL)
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
            models.UniqueConstraint(
                fields=["provider", "external_id"], name="unique_promotion_payment_per_transaction"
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


class ListingDailyStat(models.Model):
    """E'lonning kunlik ko'rishlari. Har ko'rish alohida yozilmaydi: kuniga bitta qator,
    hisoblagich oshiriladi (jadval cheksiz o'smaydi). Shaxsiy ma'lumot saqlanmaydi."""

    listing = models.ForeignKey(Listing, on_delete=models.CASCADE, related_name="daily_stats")
    date = models.DateField()
    views = models.PositiveIntegerField(default=0)
    # Shundan reklama qilinayotgan paytdagi ko'rishlar (reklama natijasi).
    promoted_views = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["-date"]
        constraints = [
            models.UniqueConstraint(fields=["listing", "date"], name="one_stat_row_per_listing_day"),
        ]
