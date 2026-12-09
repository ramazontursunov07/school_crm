from django.conf import settings
from django.db import models
from django.db.models import Q
from django.db.models import functions as _f

from apps.organizations.models import Branch, Organization

COUNTRY_CHOICES = [
    ("uz", "O'zbekiston"), ("ru", "Rossiya"), ("kz", "Qozog'iston"), ("tj", "Tojikiston"),
    ("us", "AQSh"), ("uk", "Buyuk Britaniya"), ("other", "Boshqa"),
]


class GradingScale(models.TextChoices):
    FIVE_POINT = "five_point", "5 ballik"
    TEN_POINT = "ten_point", "10 ballik"
    HUNDRED_POINT = "hundred_point", "100 ballik"
    LETTER_US = "letter_us", "Harfli (A–F)"


class PeriodType(models.TextChoices):
    QUARTER = "quarter", "Chorak"
    TRIMESTER = "trimester", "Trimestr"
    SEMESTER = "semester", "Semestr"


class SchoolSettings(models.Model):
    """Maktabning akademik sozlamalari (har tashkilotga bitta). Davlat andozasi asosida to'ldiriladi."""

    organization = models.OneToOneField(Organization, on_delete=models.CASCADE, related_name="school_settings")
    country = models.CharField(max_length=10, choices=COUNTRY_CHOICES, default="uz")
    grading_scale = models.CharField(max_length=15, choices=GradingScale.choices, default=GradingScale.FIVE_POINT)
    # O'tish bali (harfli shkalada — GPA qiymati)
    pass_score = models.DecimalField(max_digits=5, decimal_places=2, default=3)
    period_type = models.CharField(max_length=10, choices=PeriodType.choices, default=PeriodType.QUARTER)
    school_week_days = models.PositiveSmallIntegerField(default=6)
    lesson_minutes = models.PositiveSmallIntegerField(default=45)
    currency = models.CharField(max_length=3, default="UZS")
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.CheckConstraint(condition=Q(school_week_days__gte=5) & Q(school_week_days__lte=7),
                                   name="school_week_days_range"),
            models.CheckConstraint(condition=Q(lesson_minutes__gte=15) & Q(lesson_minutes__lte=180),
                                   name="school_lesson_minutes_range"),
            models.CheckConstraint(condition=Q(pass_score__gte=0), name="school_pass_score_non_negative"),
        ]


class AcademicYear(models.Model):
    organization = models.ForeignKey(Organization, on_delete=models.CASCADE, related_name="academic_years")
    name = models.CharField("nomi", max_length=50)
    start_date = models.DateField()
    end_date = models.DateField()
    is_current = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-start_date", "-id"]
        constraints = [
            models.UniqueConstraint(_f.Lower("name"), "organization", name="unique_year_name_per_org"),
            models.UniqueConstraint(fields=["organization"], condition=Q(is_current=True),
                                    name="one_current_year_per_org"),
            models.CheckConstraint(condition=Q(end_date__gt=models.F("start_date")), name="year_dates_ordered"),
        ]


class Term(models.Model):
    """Chorak/trimestr/semestr. Tartib raqami yil ichida noyob; sanalar yil ichida va bir-birini kesmaydi."""

    year = models.ForeignKey(AcademicYear, on_delete=models.PROTECT, related_name="terms")
    number = models.PositiveSmallIntegerField()
    name = models.CharField(max_length=60)
    start_date = models.DateField()
    end_date = models.DateField()

    class Meta:
        ordering = ["year_id", "number"]
        constraints = [
            models.UniqueConstraint(fields=["year", "number"], name="one_term_number_per_year"),
            models.CheckConstraint(condition=Q(end_date__gte=models.F("start_date")), name="term_dates_ordered"),
            models.CheckConstraint(condition=Q(number__gte=1) & Q(number__lte=6), name="term_number_range"),
        ]


class GradeLevel(models.Model):
    """Sinf darajasi: 1-sinf, 2-sinf ... (yoki "Tayyorlov"). `ordinal` — saralash va keyingi sinfga o'tkazish uchun."""

    organization = models.ForeignKey(Organization, on_delete=models.CASCADE, related_name="grade_levels")
    name = models.CharField(max_length=50)
    ordinal = models.PositiveSmallIntegerField()

    class Meta:
        ordering = ["ordinal", "id"]
        constraints = [
            models.UniqueConstraint(_f.Lower("name"), "organization", name="unique_level_name_per_org"),
            models.UniqueConstraint(fields=["organization", "ordinal"], name="unique_level_ordinal_per_org"),
            models.CheckConstraint(condition=Q(ordinal__lte=20), name="level_ordinal_range"),
        ]


class SchoolClass(models.Model):
    """O'quv yili uchun sinf (masalan 5-A). Sinf rahbari — maktab xodimi."""

    organization = models.ForeignKey(Organization, on_delete=models.CASCADE, related_name="school_classes")
    year = models.ForeignKey(AcademicYear, on_delete=models.PROTECT, related_name="classes")
    level = models.ForeignKey(GradeLevel, on_delete=models.PROTECT, related_name="classes")
    section = models.CharField(max_length=10)
    branch = models.ForeignKey(Branch, null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    homeroom_teacher = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True,
                                         on_delete=models.SET_NULL, related_name="+")
    capacity = models.PositiveSmallIntegerField(null=True, blank=True)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["year_id", "level__ordinal", "section"]
        verbose_name_plural = "school classes"
        constraints = [
            models.UniqueConstraint(_f.Lower("section"), "year", "level", name="unique_class_section_per_level_year"),
            models.CheckConstraint(condition=Q(capacity__isnull=True) | Q(capacity__gte=1),
                                   name="school_class_capacity_positive"),
        ]

    @property
    def name(self):
        return f"{self.level.name} {self.section}"
    