from django.conf import settings
from django.db import models
from django.db.models import Q

from apps.organizations.models import Branch, Organization


class StudentStatus(models.TextChoices):
    ACTIVE = "active", "Faol"
    PAUSED = "paused", "To'xtatilgan"
    ARCHIVED = "archived", "Arxiv"


class Student(models.Model):
    """O'quvchi. O'chirilmaydi: arxivga o'tadi (to'lov va davomat tarixi saqlanishi uchun)."""

    organization = models.ForeignKey(Organization, on_delete=models.CASCADE, related_name="students")
    branch = models.ForeignKey(Branch, null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    first_name = models.CharField("ism", max_length=100)
    last_name = models.CharField("familiya", max_length=100, blank=True)
    birth_date = models.DateField("tug'ilgan sana", null=True, blank=True)
    phone = models.CharField("telefon", max_length=20, blank=True)
    status = models.CharField(max_length=10, choices=StudentStatus.choices, default=StudentStatus.ACTIVE)
    note = models.TextField("izoh", blank=True, max_length=2000)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+"
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["last_name", "first_name", "id"]
        indexes = [models.Index(fields=["organization", "status"], name="student_org_status_idx")]

    def __str__(self):
        return f"{self.first_name} {self.last_name}".strip()


class Relation(models.TextChoices):
    FATHER = "father", "Ota"
    MOTHER = "mother", "Ona"
    GUARDIAN = "guardian", "Vasiy"
    OTHER = "other", "Boshqa"


class Guardian(models.Model):
    """Ota-ona / vasiy aloqa ma'lumoti. Bir vasiy bir nechta o'quvchiga bog'lanishi mumkin."""

    organization = models.ForeignKey(Organization, on_delete=models.CASCADE, related_name="guardians")
    full_name = models.CharField("F.I.O.", max_length=200)
    phone = models.CharField("telefon", max_length=20)
    note = models.CharField(max_length=300, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["full_name", "id"]
        constraints = [
            models.UniqueConstraint(fields=["organization", "phone"], name="one_guardian_per_phone_per_org"),
        ]

    def __str__(self):
        return self.full_name


class StudentGuardian(models.Model):
    student = models.ForeignKey(Student, on_delete=models.CASCADE, related_name="guardian_links")
    guardian = models.ForeignKey(Guardian, on_delete=models.CASCADE, related_name="student_links")
    relation = models.CharField(max_length=10, choices=Relation.choices, default=Relation.OTHER)
    is_primary = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-is_primary", "id"]
        constraints = [
            models.UniqueConstraint(fields=["student", "guardian"], name="unique_student_guardian"),
            # Bir o'quvchida faqat bitta asosiy aloqa shaxsi.
            models.UniqueConstraint(
                fields=["student"], condition=Q(is_primary=True), name="one_primary_guardian_per_student"
            ),
        ]


class LeadSource(models.TextChoices):
    MARKETPLACE = "marketplace", "Marketplace"
    PHONE = "phone", "Telefon"
    WALK_IN = "walk_in", "Kelgan"
    SOCIAL = "social", "Ijtimoiy tarmoq"
    REFERRAL = "referral", "Tavsiya"
    OTHER = "other", "Boshqa"


class LeadStatus(models.TextChoices):
    NEW = "new", "Yangi"
    CONTACTED = "contacted", "Bog'lanildi"
    TRIAL = "trial", "Sinov darsi"
    CONVERTED = "converted", "O'quvchi bo'ldi"
    LOST = "lost", "Yo'qotildi"


OPEN_LEAD_STATUSES = ("new", "contacted", "trial")


class Lead(models.Model):
    """Mijoz (potensial o'quvchi). O'quvchiga aylantirilganda `student` bog'lanadi."""

    organization = models.ForeignKey(Organization, on_delete=models.CASCADE, related_name="leads")
    branch = models.ForeignKey(Branch, null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    name = models.CharField("ism", max_length=150)
    phone = models.CharField("telefon", max_length=20)
    source = models.CharField(max_length=15, choices=LeadSource.choices, default=LeadSource.OTHER)
    interest = models.CharField("qiziqish (kurs)", max_length=200, blank=True)
    note = models.TextField("izoh", blank=True, max_length=2000)
    status = models.CharField(max_length=10, choices=LeadStatus.choices, default=LeadStatus.NEW)
    lost_reason = models.CharField(max_length=300, blank=True)
    assigned_to = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    # Marketplace arizasidan kelgan bo'lsa: bitta ariza bitta mijoz bo'ladi.
    application = models.OneToOneField(
        "marketplace.Application", null=True, blank=True, on_delete=models.PROTECT, related_name="lead"
    )
    student = models.OneToOneField(
        Student, null=True, blank=True, on_delete=models.PROTECT, related_name="lead"
    )
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+"
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        indexes = [models.Index(fields=["organization", "status"], name="lead_org_status_idx")]
        constraints = [
            # Bir telefon raqami bilan bir vaqtda bitta ochiq mijoz (takrorlar oldini olinadi).
            models.UniqueConstraint(
                fields=["organization", "phone"],
                condition=Q(status__in=["new", "contacted", "trial"]),
                name="one_open_lead_per_phone",
            ),
        ]

    def __str__(self):
        return f"{self.name} ({self.phone})"
    