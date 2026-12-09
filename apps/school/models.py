"""Xususiy maktab: o'quv yili, chorak/semestr va sinflar (7-bosqich, 1-qadam)."""

from django.conf import settings
from django.db import models
from django.db.models import Q
from django.db.models import functions as _f

from apps.organizations.models import Branch, Organization


class AcademicYear(models.Model):
    """O'quv yili (masalan, 2026-2027). Tashkilotda bittasi "joriy". O'chirilmaydi."""

    organization = models.ForeignKey(Organization, on_delete=models.CASCADE, related_name="academic_years")
    name = models.CharField("nomi", max_length=50)
    starts_on = models.DateField("boshlanishi")
    ends_on = models.DateField("tugashi")
    is_current = models.BooleanField("joriy", default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-starts_on", "-id"]
        constraints = [
            models.UniqueConstraint(_f.Lower("name"), "organization", name="unique_academic_year_name_per_org"),
            models.CheckConstraint(condition=Q(ends_on__gt=models.F("starts_on")), name="academic_year_ends_after_start"),
            models.UniqueConstraint(
                fields=["organization"], condition=Q(is_current=True), name="one_current_academic_year_per_org"
            ),
        ]

    def __str__(self):
        return self.name


class Term(models.Model):
    """Chorak yoki semestr (o'quv yili ichida, tartib raqami bilan)."""

    academic_year = models.ForeignKey(AcademicYear, on_delete=models.CASCADE, related_name="terms")
    number = models.PositiveSmallIntegerField("tartib raqami")
    name = models.CharField("nomi", max_length=50)
    starts_on = models.DateField("boshlanishi")
    ends_on = models.DateField("tugashi")

    class Meta:
        ordering = ["academic_year_id", "number"]
        constraints = [
            models.UniqueConstraint(fields=["academic_year", "number"], name="unique_term_number_per_year"),
            models.CheckConstraint(condition=Q(ends_on__gt=models.F("starts_on")), name="term_ends_after_start"),
            models.CheckConstraint(condition=Q(number__gte=1, number__lte=6), name="term_number_1_to_6"),
        ]

    def __str__(self):
        return f"{self.academic_year} / {self.name}"


class SchoolClass(models.Model):
    """Sinf (masalan, 5-A) — ma'lum o'quv yili uchun. O'chirilmaydi: faolsizlantiriladi."""

    organization = models.ForeignKey(Organization, on_delete=models.CASCADE, related_name="school_classes")
    academic_year = models.ForeignKey(AcademicYear, on_delete=models.PROTECT, related_name="classes")
    grade = models.PositiveSmallIntegerField("sinf (0 = tayyorlov)")
    section = models.CharField("harf/bo'lim", max_length=10)
    branch = models.ForeignKey(Branch, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    homeroom_teacher = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    capacity = models.PositiveSmallIntegerField("sig'im", default=30)
    is_active = models.BooleanField("faol", default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["academic_year_id", "grade", "section", "id"]
        verbose_name_plural = "school classes"
        constraints = [
            models.UniqueConstraint(
                "academic_year", "grade", _f.Lower("section"), name="unique_class_per_year_grade_section"
            ),
            models.CheckConstraint(condition=Q(grade__lte=12), name="school_class_grade_0_to_12"),
            models.CheckConstraint(condition=Q(capacity__gte=1, capacity__lte=100), name="school_class_capacity_1_to_100"),
            # Sinf rahbari bir o'quv yilida bitta faol sinfga biriktiriladi.
            models.UniqueConstraint(
                fields=["academic_year", "homeroom_teacher"],
                condition=Q(homeroom_teacher__isnull=False, is_active=True),
                name="one_active_homeroom_per_teacher_per_year",
            ),
        ]

    @property
    def title(self):
        return f"{self.grade}-{self.section}" if self.grade else f"Tayyorlov-{self.section}"

    def __str__(self):
        return f"{self.title} ({self.academic_year})"
    