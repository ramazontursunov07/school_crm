from django.conf import settings
from django.db import models
from django.db.models import Q
from django.db.models import functions as _f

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


# --- Kurslar, guruhlar, guruhga qabul (6-bosqich, 2-qadam) ---------------------


class Course(models.Model):
    """Kurs (fan/yo'nalish). O'chirilmaydi: faolsizlantiriladi."""

    organization = models.ForeignKey(Organization, on_delete=models.CASCADE, related_name="courses")
    name = models.CharField("nomi", max_length=150)
    description = models.TextField("tavsif", blank=True, max_length=2000)
    price_monthly = models.DecimalField("oylik narx", max_digits=14, decimal_places=2)
    currency = models.CharField(max_length=3, default="UZS")
    # Bo'sh (NULL) — kurs barcha filiallar uchun; to'ldirilsa, kursdan faqat shu filial guruhlari ochiladi.
    branch = models.ForeignKey(Branch, null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    is_active = models.BooleanField("faol", default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["name", "id"]
        constraints = [
            models.UniqueConstraint(
                _f.Lower("name"), "organization", name="unique_course_name_per_org"
            ),
            models.CheckConstraint(condition=Q(price_monthly__gte=0), name="course_price_non_negative"),
        ]

    def __str__(self):
        return self.name


class GroupStatus(models.TextChoices):
    PLANNED = "planned", "Rejalashtirilgan"
    ACTIVE = "active", "Faol"
    FINISHED = "finished", "Tugagan"
    ARCHIVED = "archived", "Arxiv"


class Group(models.Model):
    organization = models.ForeignKey(Organization, on_delete=models.CASCADE, related_name="groups")
    branch = models.ForeignKey(Branch, null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    course = models.ForeignKey(Course, on_delete=models.PROTECT, related_name="groups")
    name = models.CharField("nomi", max_length=150)
    teacher = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    capacity = models.PositiveSmallIntegerField("sig'im", null=True, blank=True)
    # Bo'sh bo'lsa, kurs narxi ishlatiladi.
    price_monthly = models.DecimalField(max_digits=14, decimal_places=2, null=True, blank=True)
    start_date = models.DateField(null=True, blank=True)
    end_date = models.DateField(null=True, blank=True)
    status = models.CharField(max_length=10, choices=GroupStatus.choices, default=GroupStatus.PLANNED)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+"
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["name", "id"]
        indexes = [models.Index(fields=["organization", "status"], name="group_org_status_idx")]
        constraints = [
            models.UniqueConstraint(
                _f.Lower("name"), "organization", name="unique_group_name_per_org"
            ),
            models.CheckConstraint(condition=Q(capacity__isnull=True) | Q(capacity__gte=1),
                                   name="group_capacity_positive"),
            models.CheckConstraint(condition=Q(price_monthly__isnull=True) | Q(price_monthly__gte=0),
                                   name="group_price_non_negative"),
            models.CheckConstraint(
                condition=Q(start_date__isnull=True) | Q(end_date__isnull=True)
                | Q(end_date__gte=models.F("start_date")),
                name="group_dates_ordered",
            ),
        ]

    def __str__(self):
        return self.name

    @property
    def effective_price(self):
        return self.price_monthly if self.price_monthly is not None else self.course.price_monthly


class EnrollmentStatus(models.TextChoices):
    ACTIVE = "active", "O'qiydi"
    LEFT = "left", "Chiqib ketgan"
    FINISHED = "finished", "Tugatgan"


class Enrollment(models.Model):
    """O'quvchining guruhga qabuli. Tarix saqlanadi: chiqib ketsa qator o'chmaydi."""

    group = models.ForeignKey(Group, on_delete=models.PROTECT, related_name="enrollments")
    student = models.ForeignKey(Student, on_delete=models.PROTECT, related_name="enrollments")
    status = models.CharField(max_length=10, choices=EnrollmentStatus.choices, default=EnrollmentStatus.ACTIVE)
    joined_at = models.DateField()
    left_at = models.DateField(null=True, blank=True)
    left_reason = models.CharField(max_length=300, blank=True)
    # Chegirma: bo'sh bo'lsa, guruh narxi. 5-qadamda to'lov hisobi shundan olinadi.
    price_monthly = models.DecimalField(max_digits=14, decimal_places=2, null=True, blank=True)
    # Guruhdan guruhga o'tkazish tarixi: yangi qabul qaysi eski qabuldan kelganini ko'rsatadi.
    transferred_from = models.ForeignKey(
        "self", null=True, blank=True, on_delete=models.PROTECT, related_name="transfers_out"
    )
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+"
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-joined_at", "-id"]
        constraints = [
            # Bir o'quvchi bir guruhda bir vaqtda bitta faol qabulga ega.
            models.UniqueConstraint(
                fields=["group", "student"], condition=Q(status="active"),
                name="one_active_enrollment_per_group_student",
            ),
            models.CheckConstraint(condition=Q(price_monthly__isnull=True) | Q(price_monthly__gte=0),
                                   name="enrollment_price_non_negative"),
        ]

    @property
    def effective_price(self):
        return self.price_monthly if self.price_monthly is not None else self.group.effective_price


# --- Xonalar, dars jadvali, davomat (6-bosqich, 3-qadam) -----------------------


class Room(models.Model):
    organization = models.ForeignKey(Organization, on_delete=models.CASCADE, related_name="rooms")
    branch = models.ForeignKey(Branch, null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    name = models.CharField("nomi", max_length=100)
    capacity = models.PositiveSmallIntegerField("sig'im", null=True, blank=True)
    is_active = models.BooleanField("faol", default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["name", "id"]
        constraints = [
            models.UniqueConstraint(_f.Lower("name"), "organization", name="unique_room_name_per_org"),
            models.CheckConstraint(condition=Q(capacity__isnull=True) | Q(capacity__gte=1),
                                   name="room_capacity_positive"),
        ]

    def __str__(self):
        return self.name


class Weekday(models.IntegerChoices):
    MONDAY = 0, "Dushanba"
    TUESDAY = 1, "Seshanba"
    WEDNESDAY = 2, "Chorshanba"
    THURSDAY = 3, "Payshanba"
    FRIDAY = 4, "Juma"
    SATURDAY = 5, "Shanba"
    SUNDAY = 6, "Yakshanba"


class ScheduleSlot(models.Model):
    """Guruhning haftalik takrorlanuvchi dars vaqti. Konkret darslar (`Lesson`) shundan yaratiladi."""

    group = models.ForeignKey(Group, on_delete=models.CASCADE, related_name="slots")
    weekday = models.PositiveSmallIntegerField(choices=Weekday.choices)
    start_time = models.TimeField()
    end_time = models.TimeField()
    room = models.ForeignKey(Room, null=True, blank=True, on_delete=models.PROTECT, related_name="slots")
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["weekday", "start_time", "id"]
        constraints = [
            models.CheckConstraint(condition=Q(end_time__gt=models.F("start_time")), name="slot_time_ordered"),
            models.CheckConstraint(condition=Q(weekday__gte=0, weekday__lte=6), name="slot_weekday_range"),
        ]


class LessonStatus(models.TextChoices):
    SCHEDULED = "scheduled", "Rejalashtirilgan"
    HELD = "held", "O'tkazilgan"
    CANCELLED = "cancelled", "Bekor qilingan"


class Lesson(models.Model):
    """Konkret dars (sana + vaqt). Davomat shu darsga yoziladi."""

    group = models.ForeignKey(Group, on_delete=models.CASCADE, related_name="lessons")
    slot = models.ForeignKey(ScheduleSlot, null=True, blank=True, on_delete=models.SET_NULL, related_name="lessons")
    date = models.DateField()
    start_time = models.TimeField()
    end_time = models.TimeField()
    room = models.ForeignKey(Room, null=True, blank=True, on_delete=models.PROTECT, related_name="lessons")
    status = models.CharField(max_length=10, choices=LessonStatus.choices, default=LessonStatus.SCHEDULED)
    topic = models.CharField("mavzu", max_length=300, blank=True)
    cancel_reason = models.CharField(max_length=300, blank=True)
    # Darsni o'tgan o'qituvchi: dars "o'tkazildi" bo'lgan paytdagi guruh o'qituvchisi. Keyin o'qituvchi
    # almashtirilsa, o'tgan darslar (va ularning maoshi) o'zgarmaydi.
    taught_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+"
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def save(self, *args, **kwargs):
        if self.status == LessonStatus.HELD and self.taught_by_id is None and self.group.teacher_id:
            self.taught_by_id = self.group.teacher_id
            if kwargs.get("update_fields") is not None:
                kwargs["update_fields"] = [*kwargs["update_fields"], "taught_by"]
        super().save(*args, **kwargs)

    class Meta:
        ordering = ["date", "start_time", "id"]
        indexes = [models.Index(fields=["group", "date"], name="lesson_group_date_idx")]
        constraints = [
            models.CheckConstraint(condition=Q(end_time__gt=models.F("start_time")), name="lesson_time_ordered"),
            # Bir haftalik vaqtdan bir sanaga bitta dars (generatsiya takrorlanmaydi).
            models.UniqueConstraint(fields=["slot", "date"], condition=Q(slot__isnull=False),
                                    name="one_lesson_per_slot_date"),
        ]


class AttendanceStatus(models.TextChoices):
    PRESENT = "present", "Keldi"
    ABSENT = "absent", "Kelmadi"
    LATE = "late", "Kechikdi"
    EXCUSED = "excused", "Sababli"


class Attendance(models.Model):
    lesson = models.ForeignKey(Lesson, on_delete=models.CASCADE, related_name="attendance")
    student = models.ForeignKey(Student, on_delete=models.PROTECT, related_name="attendance")
    status = models.CharField(max_length=10, choices=AttendanceStatus.choices)
    note = models.CharField(max_length=300, blank=True)
    marked_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+"
    )
    marked_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["student_id"]
        constraints = [
            models.UniqueConstraint(fields=["lesson", "student"], name="one_attendance_per_lesson_student"),
        ]


class AttendanceChange(models.Model):
    """Davomat o'zgarishlari tarixi: har belgilash va har o'zgartirish alohida qator (faqat qo'shiladi)."""

    lesson = models.ForeignKey(Lesson, on_delete=models.CASCADE, related_name="attendance_changes")
    student = models.ForeignKey(Student, on_delete=models.PROTECT, related_name="+")
    old_status = models.CharField(max_length=10, choices=AttendanceStatus.choices, blank=True)
    new_status = models.CharField(max_length=10, choices=AttendanceStatus.choices)
    old_note = models.CharField(max_length=300, blank=True)
    new_note = models.CharField(max_length=300, blank=True)
    changed_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")
    changed_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-changed_at", "-id"]
        indexes = [models.Index(fields=["lesson", "student"], name="attchange_lesson_student")]

    def save(self, *args, **kwargs):
        if self.pk is not None:
            raise ValueError("Davomat tarixi o'zgartirilmaydi.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValueError("Davomat tarixi o'chirilmaydi.")


# --- Baholar, testlar, uy vazifalari, materiallar (6-bosqich, 4-qadam) ---------


class AssessmentKind(models.TextChoices):
    TEST = "test", "Test"
    QUIZ = "quiz", "Nazorat ishi"
    EXAM = "exam", "Imtihon"
    OTHER = "other", "Boshqa"


class Assessment(models.Model):
    """Guruh uchun o'tkazilgan test/nazorat/imtihon. Baholar (`Grade`) shunga bog'lanadi."""

    group = models.ForeignKey(Group, on_delete=models.PROTECT, related_name="assessments")
    title = models.CharField("nomi", max_length=200)
    kind = models.CharField(max_length=10, choices=AssessmentKind.choices, default=AssessmentKind.TEST)
    date = models.DateField("sana")
    max_score = models.DecimalField("maksimal ball", max_digits=6, decimal_places=2)
    description = models.TextField(blank=True, max_length=2000)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-date", "-id"]
        indexes = [models.Index(fields=["group", "date"], name="assessment_group_date_idx")]
        constraints = [
            models.CheckConstraint(condition=Q(max_score__gt=0), name="assessment_max_score_positive"),
        ]


class Grade(models.Model):
    """O'quvchining bahosi. Qator yo'q — hali baholanmagan."""

    assessment = models.ForeignKey(Assessment, on_delete=models.CASCADE, related_name="grades")
    student = models.ForeignKey(Student, on_delete=models.PROTECT, related_name="grades")
    score = models.DecimalField("ball", max_digits=6, decimal_places=2)
    comment = models.CharField(max_length=300, blank=True)
    graded_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")
    graded_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["student_id"]
        constraints = [
            models.UniqueConstraint(fields=["assessment", "student"], name="one_grade_per_assessment_student"),
            models.CheckConstraint(condition=Q(score__gte=0), name="grade_score_non_negative"),
        ]


class GradeChange(models.Model):
    """Baholar tarixi: har qo'yish, o'zgartirish va olib tashlash alohida qator (faqat qo'shiladi).
    `new_score` bo'sh bo'lsa — baho olib tashlangan; `old_score` bo'sh bo'lsa — birinchi marta qo'yilgan."""

    assessment = models.ForeignKey(Assessment, null=True, on_delete=models.SET_NULL, related_name="grade_changes")
    assessment_title = models.CharField(max_length=200)
    student = models.ForeignKey(Student, on_delete=models.PROTECT, related_name="+")
    old_score = models.DecimalField(max_digits=6, decimal_places=2, null=True, blank=True)
    new_score = models.DecimalField(max_digits=6, decimal_places=2, null=True, blank=True)
    old_comment = models.CharField(max_length=300, blank=True)
    new_comment = models.CharField(max_length=300, blank=True)
    changed_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")
    changed_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-changed_at", "-id"]
        indexes = [models.Index(fields=["assessment", "student"], name="gradechange_assess_student")]

    def save(self, *args, **kwargs):
        if self.pk is not None:
            raise ValueError("Baholar tarixi o'zgartirilmaydi.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValueError("Baholar tarixi o'chirilmaydi.")


class Homework(models.Model):
    group = models.ForeignKey(Group, on_delete=models.PROTECT, related_name="homeworks")
    lesson = models.ForeignKey(Lesson, null=True, blank=True, on_delete=models.SET_NULL, related_name="homeworks")
    title = models.CharField("sarlavha", max_length=200)
    description = models.TextField(blank=True, max_length=4000)
    assigned_date = models.DateField("berilgan sana")
    due_date = models.DateField("topshirish muddati")
    max_score = models.DecimalField(max_digits=6, decimal_places=2, null=True, blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-due_date", "-id"]
        verbose_name_plural = "homeworks"
        indexes = [models.Index(fields=["group", "due_date"], name="homework_group_due_idx")]
        constraints = [
            models.CheckConstraint(condition=Q(due_date__gte=models.F("assigned_date")), name="homework_due_after_assigned"),
            models.CheckConstraint(condition=Q(max_score__isnull=True) | Q(max_score__gt=0),
                                   name="homework_max_score_positive"),
        ]


class HomeworkStatus(models.TextChoices):
    DONE = "done", "Bajargan"
    PARTIAL = "partial", "Qisman"
    NOT_DONE = "not_done", "Bajarmagan"


class HomeworkResult(models.Model):
    homework = models.ForeignKey(Homework, on_delete=models.CASCADE, related_name="results")
    student = models.ForeignKey(Student, on_delete=models.PROTECT, related_name="homework_results")
    status = models.CharField(max_length=10, choices=HomeworkStatus.choices)
    score = models.DecimalField(max_digits=6, decimal_places=2, null=True, blank=True)
    comment = models.CharField(max_length=300, blank=True)
    checked_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")
    checked_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["student_id"]
        constraints = [
            models.UniqueConstraint(fields=["homework", "student"], name="one_result_per_homework_student"),
            models.CheckConstraint(condition=Q(score__isnull=True) | Q(score__gte=0),
                                   name="homework_result_score_non_negative"),
        ]


class Material(models.Model):
    """Guruh o'quv materiali: fayl yoki havola. Fayl diskda tasodifiy nom bilan saqlanadi."""

    group = models.ForeignKey(Group, on_delete=models.PROTECT, related_name="materials")
    title = models.CharField("sarlavha", max_length=200)
    description = models.TextField(blank=True, max_length=2000)
    link = models.URLField(max_length=500, blank=True)
    file_path = models.CharField(max_length=300, blank=True)
    file_name = models.CharField(max_length=150, blank=True)
    file_size = models.PositiveIntegerField(default=0)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        indexes = [models.Index(fields=["group", "created_at"], name="material_group_created_idx")]
        constraints = [
            models.CheckConstraint(condition=~Q(link="") | ~Q(file_path=""), name="material_has_link_or_file"),
        ]


# --- To'lovlar, qarzdorlik, daromad va xarajat (6-bosqich, 5-qadam) -------------


class PayMethod(models.TextChoices):
    CASH = "cash", "Naqd"
    CARD = "card", "Karta"
    TRANSFER = "transfer", "Bank o'tkazmasi"
    OTHER = "other", "Boshqa"


class RecordStatus(models.TextChoices):
    VALID = "valid", "Amalda"
    VOIDED = "voided", "Bekor qilingan"


class TuitionPayment(models.Model):
    """O'quvchining guruh uchun to'lovi. O'chirilmaydi: xato bo'lsa bekor qilinadi (sabab bilan)."""

    organization = models.ForeignKey(Organization, on_delete=models.CASCADE, related_name="tuition_payments")
    student = models.ForeignKey(Student, on_delete=models.PROTECT, related_name="tuition_payments")
    group = models.ForeignKey(Group, on_delete=models.PROTECT, related_name="tuition_payments")
    amount = models.DecimalField("summa", max_digits=14, decimal_places=2)
    method = models.CharField(max_length=10, choices=PayMethod.choices, default=PayMethod.CASH)
    paid_at = models.DateField("to'lov sanasi")
    note = models.CharField(max_length=300, blank=True)
    # Mijoz tomonidan beriladigan takrorlanmas belgi: tarmoq uzilib so'rov qayta yuborilsa, ikki marta yozilmaydi.
    client_ref = models.CharField(max_length=64, blank=True)
    status = models.CharField(max_length=10, choices=RecordStatus.choices, default=RecordStatus.VALID)
    voided_at = models.DateTimeField(null=True, blank=True)
    voided_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    void_reason = models.CharField(max_length=300, blank=True)
    received_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")
    # To'lov qabul qilingan paytdagi guruh o'qituvchisi (foizli maosh hisobi shunga qarab; keyin o'zgarmaydi).
    teacher = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    def save(self, *args, **kwargs):
        if self.pk is None and self.teacher_id is None:
            self.teacher_id = self.group.teacher_id
        super().save(*args, **kwargs)

    class Meta:
        ordering = ["-paid_at", "-id"]
        indexes = [
            models.Index(fields=["organization", "paid_at"], name="tpay_org_paid_idx"),
            models.Index(fields=["student", "group"], name="tpay_student_group_idx"),
        ]
        constraints = [
            models.CheckConstraint(condition=Q(amount__gt=0), name="tpay_amount_positive"),
            models.UniqueConstraint(fields=["organization", "client_ref"], condition=~Q(client_ref=""),
                                    name="tpay_unique_client_ref"),
            models.CheckConstraint(condition=Q(status="valid") | Q(voided_at__isnull=False),
                                   name="tpay_voided_has_time"),
        ]


class TuitionRefund(models.Model):
    """To'lovni (to'liq yoki qisman) qaytarish. To'lov o'zgarmaydi; qaytarish alohida yozuv, xato bo'lsa bekor qilinadi."""

    organization = models.ForeignKey(Organization, on_delete=models.CASCADE, related_name="tuition_refunds")
    payment = models.ForeignKey(TuitionPayment, on_delete=models.PROTECT, related_name="refunds")
    amount = models.DecimalField("summa", max_digits=14, decimal_places=2)
    method = models.CharField(max_length=10, choices=PayMethod.choices, default=PayMethod.CASH)
    refunded_at = models.DateField("qaytarilgan sana")
    reason = models.CharField(max_length=300)
    client_ref = models.CharField(max_length=64, blank=True)
    status = models.CharField(max_length=10, choices=RecordStatus.choices, default=RecordStatus.VALID)
    voided_at = models.DateTimeField(null=True, blank=True)
    voided_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    void_reason = models.CharField(max_length=300, blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-refunded_at", "-id"]
        indexes = [models.Index(fields=["organization", "refunded_at"], name="trefund_org_date_idx")]
        constraints = [
            models.CheckConstraint(condition=Q(amount__gt=0), name="trefund_amount_positive"),
            models.UniqueConstraint(fields=["organization", "client_ref"], condition=~Q(client_ref=""),
                                    name="trefund_unique_client_ref"),
            models.CheckConstraint(condition=Q(status="valid") | Q(voided_at__isnull=False),
                                   name="trefund_voided_has_time"),
        ]


class ExpenseCategory(models.TextChoices):
    RENT = "rent", "Ijara"
    SALARY = "salary", "Ish haqi"
    UTILITIES = "utilities", "Kommunal xizmatlar"
    MARKETING = "marketing", "Marketing"
    SUPPLIES = "supplies", "Jihoz va materiallar"
    OTHER = "other", "Boshqa"


class Expense(models.Model):
    organization = models.ForeignKey(Organization, on_delete=models.CASCADE, related_name="expenses")
    branch = models.ForeignKey(Branch, null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    category = models.CharField(max_length=12, choices=ExpenseCategory.choices, default=ExpenseCategory.OTHER)
    amount = models.DecimalField("summa", max_digits=14, decimal_places=2)
    method = models.CharField(max_length=10, choices=PayMethod.choices, default=PayMethod.CASH)
    spent_at = models.DateField("xarajat sanasi")
    description = models.CharField(max_length=300, blank=True)
    status = models.CharField(max_length=10, choices=RecordStatus.choices, default=RecordStatus.VALID)
    voided_at = models.DateTimeField(null=True, blank=True)
    voided_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    void_reason = models.CharField(max_length=300, blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-spent_at", "-id"]
        indexes = [models.Index(fields=["organization", "spent_at"], name="expense_org_spent_idx")]
        constraints = [
            models.CheckConstraint(condition=Q(amount__gt=0), name="expense_amount_positive"),
            models.CheckConstraint(condition=Q(status="valid") | Q(voided_at__isnull=False),
                                   name="expense_voided_has_time"),
        ]


# --- O'qituvchi ish haqi (6-bosqich, 6-qadam) ----------------------------------


class SalaryKind(models.TextChoices):
    FIXED = "fixed", "Qat'iy oylik"
    PER_LESSON = "per_lesson", "Dars soni bo'yicha"
    PERCENT = "percent", "Tushumdan foiz"


class SalaryScheme(models.Model):
    """Xodimning ish haqi sxemasi. Tarix saqlanadi: oy uchun oyning oxirgi kunida amalda bo'lgan sxema olinadi."""

    organization = models.ForeignKey(Organization, on_delete=models.CASCADE, related_name="salary_schemes")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="+")
    kind = models.CharField(max_length=12, choices=SalaryKind.choices)
    # qat'iy oylik summasi yoki bitta dars narxi
    amount = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    percent = models.DecimalField(max_digits=5, decimal_places=2, default=0)
    effective_from = models.DateField()
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-effective_from", "-id"]
        constraints = [
            models.UniqueConstraint(fields=["organization", "user", "effective_from"], name="one_salary_scheme_per_day"),
            models.CheckConstraint(condition=Q(amount__gte=0), name="salary_scheme_amount_non_negative"),
            models.CheckConstraint(condition=Q(percent__gte=0) & Q(percent__lte=100), name="salary_scheme_percent_range"),
        ]


class SheetStatus(models.TextChoices):
    DRAFT = "draft", "Qoralama"
    APPROVED = "approved", "Tasdiqlangan"


class SalarySheet(models.Model):
    """Xodimning oylik hisob-kitobi. Hisoblangan qiymatlar (sxema, darslar, tushum) shu yerda saqlanadi."""

    organization = models.ForeignKey(Organization, on_delete=models.CASCADE, related_name="salary_sheets")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="+")
    month = models.DateField("oy (1-sana)")
    kind = models.CharField(max_length=12, choices=SalaryKind.choices)
    amount = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    percent = models.DecimalField(max_digits=5, decimal_places=2, default=0)
    lessons_count = models.PositiveIntegerField(default=0)
    income_base = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    calculated = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    # Mukofot (+) yoki jarima/ushlab qolish (−)
    adjustment = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    adjustment_note = models.CharField(max_length=300, blank=True)
    total = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    status = models.CharField(max_length=10, choices=SheetStatus.choices, default=SheetStatus.DRAFT)
    approved_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    approved_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-month", "user_id"]
        constraints = [
            models.UniqueConstraint(fields=["organization", "user", "month"], name="one_salary_sheet_per_month"),
            models.CheckConstraint(condition=Q(total__gte=0), name="salary_sheet_total_non_negative"),
        ]


class SalarySheetChange(models.Model):
    """Oylik hisob-kitob tarixi: har yaratish/qayta hisoblash/tuzatish/tasdiqlash alohida qator (faqat qo'shiladi)."""

    sheet = models.ForeignKey(SalarySheet, on_delete=models.CASCADE, related_name="changes")
    action = models.CharField(max_length=12)  # generated | recalculated | adjusted | approved
    kind = models.CharField(max_length=12)
    lessons_count = models.PositiveIntegerField(default=0)
    income_base = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    calculated = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    adjustment = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    adjustment_note = models.CharField(max_length=300, blank=True)
    total = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    status = models.CharField(max_length=10)
    changed_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")
    changed_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-changed_at", "-id"]

    def save(self, *args, **kwargs):
        if self.pk is not None:
            raise ValueError("Maosh tarixi o'zgartirilmaydi.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValueError("Maosh tarixi o'chirilmaydi.")


class SalaryPaymentKind(models.TextChoices):
    ADVANCE = "advance", "Avans"
    SALARY = "salary", "Ish haqi"


class SalaryPayment(models.Model):
    """Xodimga berilgan avans yoki ish haqi. Yaratilganda xarajat (`Expense`, ish haqi) ham yoziladi."""

    organization = models.ForeignKey(Organization, on_delete=models.CASCADE, related_name="salary_payments")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    kind = models.CharField(max_length=10, choices=SalaryPaymentKind.choices, default=SalaryPaymentKind.SALARY)
    amount = models.DecimalField(max_digits=14, decimal_places=2)
    method = models.CharField(max_length=10, choices=PayMethod.choices, default=PayMethod.CASH)
    paid_at = models.DateField()
    note = models.CharField(max_length=300, blank=True)
    client_ref = models.CharField(max_length=64, blank=True)
    expense = models.OneToOneField(Expense, on_delete=models.PROTECT, related_name="salary_payment")
    status = models.CharField(max_length=10, choices=RecordStatus.choices, default=RecordStatus.VALID)
    voided_at = models.DateTimeField(null=True, blank=True)
    voided_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    void_reason = models.CharField(max_length=300, blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-paid_at", "-id"]
        indexes = [models.Index(fields=["organization", "user"], name="salpay_org_user_idx")]
        constraints = [
            models.CheckConstraint(condition=Q(amount__gt=0), name="salpay_amount_positive"),
            models.UniqueConstraint(fields=["organization", "client_ref"], condition=~Q(client_ref=""),
                                    name="salpay_unique_client_ref"),
            models.CheckConstraint(condition=Q(status="valid") | Q(voided_at__isnull=False),
                                   name="salpay_voided_has_time"),
        ]
        