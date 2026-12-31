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
    # Ota-onaga SMS yuborish (standart o'chiq: pul sarflaydi, egasi o'zi yoqadi)
    notify_absence = models.BooleanField("kelmaganlik haqida SMS", default=False)
    notify_debt = models.BooleanField("qarz eslatmasi SMS", default=False)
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


class Subject(models.Model):
    """Fan (Matematika, Ona tili ...). Tashkilot ichida nomi katta-kichik harfsiz noyob."""

    organization = models.ForeignKey(Organization, on_delete=models.CASCADE, related_name="school_subjects")
    name = models.CharField(max_length=100)
    short_name = models.CharField(max_length=20, blank=True)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["name", "id"]
        constraints = [
            models.UniqueConstraint(_f.Lower("name"), "organization", name="unique_subject_name_per_org"),
        ]

    def __str__(self):
        return self.name


class CurriculumItem(models.Model):
    """O'quv dasturi: sinf darajasida fan haftasiga necha soat o'tiladi."""

    organization = models.ForeignKey(Organization, on_delete=models.CASCADE, related_name="curriculum_items")
    level = models.ForeignKey(GradeLevel, on_delete=models.CASCADE, related_name="curriculum")
    subject = models.ForeignKey(Subject, on_delete=models.PROTECT, related_name="curriculum")
    hours_per_week = models.PositiveSmallIntegerField()

    class Meta:
        ordering = ["level__ordinal", "subject__name", "id"]
        constraints = [
            models.UniqueConstraint(fields=["level", "subject"], name="one_curriculum_item_per_level_subject"),
            models.CheckConstraint(condition=Q(hours_per_week__gte=1) & Q(hours_per_week__lte=40),
                                   name="curriculum_hours_range"),
        ]


class TeachingAssignment(models.Model):
    """Sinfda ma'lum fanni o'qituvchi o'tadi (sinf + fan uchun bitta o'qituvchi)."""

    organization = models.ForeignKey(Organization, on_delete=models.CASCADE, related_name="teaching_assignments")
    school_class = models.ForeignKey(SchoolClass, on_delete=models.CASCADE, related_name="assignments")
    subject = models.ForeignKey(Subject, on_delete=models.PROTECT, related_name="assignments")
    teacher = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["school_class_id", "subject__name", "id"]
        constraints = [
            models.UniqueConstraint(fields=["school_class", "subject"], name="one_teacher_per_class_subject"),
        ]


class SchoolStudentStatus(models.TextChoices):
    ACTIVE = "active", "O'qiydi"
    LEFT = "left", "Chiqib ketgan"
    GRADUATED = "graduated", "Bitirgan"


class Gender(models.TextChoices):
    MALE = "male", "O'g'il"
    FEMALE = "female", "Qiz"


class SchoolStudent(models.Model):
    """Maktab o'quvchisi. O'chirilmaydi: holati o'zgaradi (jurnal, to'lov tarixi saqlanishi uchun)."""

    organization = models.ForeignKey(Organization, on_delete=models.CASCADE, related_name="school_students")
    branch = models.ForeignKey(Branch, null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    first_name = models.CharField("ism", max_length=100)
    last_name = models.CharField("familiya", max_length=100)
    middle_name = models.CharField("otasining ismi", max_length=100, blank=True)
    birth_date = models.DateField("tug'ilgan sana")
    gender = models.CharField(max_length=6, choices=Gender.choices, blank=True)
    phone = models.CharField("telefon", max_length=20, blank=True)
    address = models.CharField("manzil", max_length=300, blank=True)
    status = models.CharField(max_length=10, choices=SchoolStudentStatus.choices, default=SchoolStudentStatus.ACTIVE)
    joined_on = models.DateField("maktabga kirgan sana")
    note = models.TextField("izoh", blank=True, max_length=2000)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["last_name", "first_name", "id"]
        indexes = [models.Index(fields=["organization", "status"], name="school_student_org_status_idx")]

    @property
    def full_name(self):
        return " ".join(p for p in (self.last_name, self.first_name, self.middle_name) if p)

    def __str__(self):
        return self.full_name


class SchoolStudentGuardian(models.Model):
    """O'quvchining ota-onasi/vasiysi (`crm.Guardian` aloqa ma'lumoti qayta ishlatiladi)."""

    student = models.ForeignKey(SchoolStudent, on_delete=models.CASCADE, related_name="guardian_links")
    guardian = models.ForeignKey("crm.Guardian", on_delete=models.CASCADE, related_name="school_links")
    relation = models.CharField(max_length=10, default="other")
    is_primary = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-is_primary", "id"]
        constraints = [
            models.UniqueConstraint(fields=["student", "guardian"], name="unique_school_student_guardian"),
            models.UniqueConstraint(
                fields=["student"], condition=Q(is_primary=True), name="one_primary_guardian_per_school_student"
            ),
        ]


class EnrollmentStatus(models.TextChoices):
    ACTIVE = "active", "Sinfda"
    LEFT = "left", "Chiqqan"


class ClassEnrollment(models.Model):
    """O'quvchining sinfdagi o'rni. Bir o'quv yilida bitta faol sinf; tarix saqlanadi."""

    student = models.ForeignKey(SchoolStudent, on_delete=models.CASCADE, related_name="enrollments")
    school_class = models.ForeignKey(SchoolClass, on_delete=models.PROTECT, related_name="enrollments")
    year = models.ForeignKey(AcademicYear, on_delete=models.PROTECT, related_name="+")
    status = models.CharField(max_length=10, choices=EnrollmentStatus.choices, default=EnrollmentStatus.ACTIVE)
    joined_on = models.DateField()
    left_on = models.DateField(null=True, blank=True)
    left_reason = models.CharField(max_length=300, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-joined_on", "-id"]
        indexes = [models.Index(fields=["school_class", "status"], name="class_enroll_cls_status_idx")]
        constraints = [
            models.UniqueConstraint(
                fields=["student", "year"],
                condition=Q(status="active"),
                name="one_active_class_per_student_per_year",
            ),
            models.CheckConstraint(
                condition=(Q(status="active", left_on__isnull=True) | Q(status="left", left_on__isnull=False)),
                name="class_enrollment_left_on_matches_status",
            ),
        ]


class AdmissionStatus(models.TextChoices):
    NEW = "new", "Yangi"
    INTERVIEW = "interview", "Suhbat"
    ACCEPTED = "accepted", "Qabul qilindi"
    ENROLLED = "enrolled", "O'quvchi bo'ldi"
    REJECTED = "rejected", "Rad etildi"
    WITHDRAWN = "withdrawn", "Ariza qaytarib olindi"


OPEN_ADMISSION_STATUSES = ("new", "interview", "accepted")


class Admission(models.Model):
    """Maktabga qabul arizasi: nomzod o'quvchi va ota-ona ma'lumoti, suhbat va qaror."""

    organization = models.ForeignKey(Organization, on_delete=models.CASCADE, related_name="admissions")
    year = models.ForeignKey(AcademicYear, on_delete=models.PROTECT, related_name="admissions")
    level = models.ForeignKey(GradeLevel, on_delete=models.PROTECT, related_name="admissions")
    first_name = models.CharField("ism", max_length=100)
    last_name = models.CharField("familiya", max_length=100)
    middle_name = models.CharField("otasining ismi", max_length=100, blank=True)
    birth_date = models.DateField("tug'ilgan sana")
    gender = models.CharField(max_length=6, choices=Gender.choices, blank=True)
    guardian_name = models.CharField("ota-ona F.I.O.", max_length=200)
    guardian_phone = models.CharField("ota-ona telefoni", max_length=20)
    guardian_relation = models.CharField(max_length=10, default="other")
    source = models.CharField(max_length=15, default="other")
    note = models.TextField("izoh", blank=True, max_length=2000)
    status = models.CharField(max_length=10, choices=AdmissionStatus.choices, default=AdmissionStatus.NEW)
    interview_at = models.DateTimeField(null=True, blank=True)
    decision_note = models.CharField(max_length=500, blank=True)
    assigned_to = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    student = models.OneToOneField(
        SchoolStudent, null=True, blank=True, on_delete=models.PROTECT, related_name="admission"
    )
    # Marketplace arizasidan kelgan bo'lsa: bitta ariza bitta qabul arizasi bo'ladi.
    application = models.OneToOneField(
        "marketplace.Application", null=True, blank=True, on_delete=models.PROTECT, related_name="school_admission"
    )
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        indexes = [models.Index(fields=["organization", "status"], name="admission_org_status_idx")]
        constraints = [
            # Bir bola uchun bir yilda bitta ochiq ariza (takrorlarning oldini olish).
            models.UniqueConstraint(
                "organization", "year", "guardian_phone", _f.Lower("first_name"), "birth_date",
                condition=Q(status__in=["new", "interview", "accepted"]),
                name="one_open_admission_per_child_per_year",
            ),
        ]

    def __str__(self):
        return f"{self.last_name} {self.first_name} ({self.get_status_display()})"


class ClassroomKind(models.TextChoices):
    CLASSROOM = "classroom", "Sinf xonasi"
    LAB = "lab", "Laboratoriya"
    GYM = "gym", "Sport zali"
    HALL = "hall", "Zal"
    OTHER = "other", "Boshqa"


class Classroom(models.Model):
    """Maktab xonasi. Dars jadvalida bir vaqtda bitta sinf band qila oladi."""

    organization = models.ForeignKey(Organization, on_delete=models.CASCADE, related_name="classrooms")
    branch = models.ForeignKey(Branch, null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    name = models.CharField(max_length=100)
    kind = models.CharField(max_length=10, choices=ClassroomKind.choices, default=ClassroomKind.CLASSROOM)
    capacity = models.PositiveSmallIntegerField(null=True, blank=True)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["name", "id"]
        constraints = [
            models.UniqueConstraint(_f.Lower("name"), "organization", name="unique_classroom_name_per_org"),
            models.CheckConstraint(condition=Q(capacity__isnull=True) | Q(capacity__gte=1),
                                   name="classroom_capacity_positive"),
        ]

    def __str__(self):
        return self.name


class BellPeriod(models.Model):
    """Qo'ng'iroq jadvali: kun davomidagi dars tartib raqami va vaqti (hamma sinflar uchun umumiy)."""

    organization = models.ForeignKey(Organization, on_delete=models.CASCADE, related_name="bell_periods")
    number = models.PositiveSmallIntegerField()
    start_time = models.TimeField()
    end_time = models.TimeField()

    class Meta:
        ordering = ["number"]
        constraints = [
            models.UniqueConstraint(fields=["organization", "number"], name="unique_bell_number_per_org"),
            models.CheckConstraint(condition=Q(end_time__gt=models.F("start_time")), name="bell_time_ordered"),
            models.CheckConstraint(condition=Q(number__gte=1) & Q(number__lte=12), name="bell_number_range"),
        ]


class TimetableEntry(models.Model):
    """Sinfning haftalik jadvalidagi bitta dars: hafta kuni + qo'ng'iroq raqami + (fan, o'qituvchi) + xona.

    `year` sinfning o'quv yilidan nusxa (xona band bo'lishini bazaning o'zi ham kafolatlashi uchun).
    O'qituvchining bandligi biriktirish orqali aniqlanadi va xizmat qatlamida qulf ostida tekshiriladi.
    """

    organization = models.ForeignKey(Organization, on_delete=models.CASCADE, related_name="+")
    year = models.ForeignKey(AcademicYear, on_delete=models.PROTECT, related_name="+")
    school_class = models.ForeignKey(SchoolClass, on_delete=models.CASCADE, related_name="timetable")
    assignment = models.ForeignKey(TeachingAssignment, on_delete=models.PROTECT, related_name="timetable")
    weekday = models.PositiveSmallIntegerField()
    period = models.ForeignKey(BellPeriod, on_delete=models.PROTECT, related_name="entries")
    classroom = models.ForeignKey(Classroom, null=True, blank=True, on_delete=models.PROTECT, related_name="entries")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["weekday", "period__number", "id"]
        constraints = [
            models.UniqueConstraint(fields=["school_class", "weekday", "period"], name="one_lesson_per_class_slot"),
            models.UniqueConstraint(fields=["year", "classroom", "weekday", "period"],
                                    condition=Q(classroom__isnull=False), name="one_class_per_classroom_slot"),
            models.CheckConstraint(condition=Q(weekday__gte=0) & Q(weekday__lte=6), name="timetable_weekday_range"),
        ]


class HolidayKind(models.TextChoices):
    HOLIDAY = "holiday", "Bayram"
    BREAK = "break", "Ta'til"
    OTHER = "other", "Boshqa dam olish kuni"


class Holiday(models.Model):
    """Dars bo'lmaydigan kunlar (bayram, ta'til). Sana oralig'i ikkala chegarasi bilan."""

    organization = models.ForeignKey(Organization, on_delete=models.CASCADE, related_name="holidays")
    name = models.CharField(max_length=120)
    kind = models.CharField(max_length=10, choices=HolidayKind.choices, default=HolidayKind.HOLIDAY)
    start_date = models.DateField()
    end_date = models.DateField()

    class Meta:
        ordering = ["start_date", "id"]
        constraints = [
            models.CheckConstraint(condition=Q(end_date__gte=models.F("start_date")), name="holiday_dates_ordered"),
            models.UniqueConstraint(_f.Lower("name"), "organization", "start_date", name="unique_holiday_per_start"),
        ]


class JournalLessonStatus(models.TextChoices):
    SCHEDULED = "scheduled", "Rejalashtirilgan"
    HELD = "held", "O'tkazilgan"
    CANCELLED = "cancelled", "Bekor qilingan"


class SchoolLesson(models.Model):
    """Elektron jurnaldagi aniq sanali dars. Haftalik jadvaldan yaratiladi yoki qo'shimcha dars sifatida qo'shiladi.

    `teacher` — darsni haqiqatda o'tkazgan o'qituvchi (almashtirilsa, biriktirilgandan farq qiladi).
    """

    organization = models.ForeignKey(Organization, on_delete=models.CASCADE, related_name="+")
    year = models.ForeignKey(AcademicYear, on_delete=models.PROTECT, related_name="+")
    school_class = models.ForeignKey(SchoolClass, on_delete=models.PROTECT, related_name="lessons")
    assignment = models.ForeignKey(TeachingAssignment, on_delete=models.PROTECT, related_name="lessons")
    entry = models.ForeignKey(TimetableEntry, null=True, blank=True, on_delete=models.SET_NULL, related_name="lessons")
    date = models.DateField()
    period = models.ForeignKey(BellPeriod, on_delete=models.PROTECT, related_name="lessons")
    classroom = models.ForeignKey(Classroom, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    teacher = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")
    status = models.CharField(max_length=10, choices=JournalLessonStatus.choices,
                              default=JournalLessonStatus.SCHEDULED)
    topic = models.CharField(max_length=300, blank=True)
    cancel_reason = models.CharField(max_length=300, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["date", "period__number", "id"]
        indexes = [models.Index(fields=["school_class", "date"], name="school_lesson_class_date_idx"),
                   models.Index(fields=["assignment", "date"], name="school_lesson_assign_date_idx")]
        constraints = [
            models.UniqueConstraint(fields=["school_class", "date", "period"], name="one_lesson_per_class_date_period"),
        ]


class SchoolAttendanceStatus(models.TextChoices):
    PRESENT = "present", "Keldi"
    ABSENT = "absent", "Kelmadi"
    LATE = "late", "Kechikdi"
    EXCUSED = "excused", "Sababli"


class SchoolAttendance(models.Model):
    lesson = models.ForeignKey(SchoolLesson, on_delete=models.CASCADE, related_name="attendance")
    student = models.ForeignKey(SchoolStudent, on_delete=models.PROTECT, related_name="attendance")
    status = models.CharField(max_length=10, choices=SchoolAttendanceStatus.choices)
    note = models.CharField(max_length=200, blank=True)
    marked_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")
    marked_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["lesson_id", "student__last_name", "student__first_name", "id"]
        constraints = [
            models.UniqueConstraint(fields=["lesson", "student"], name="school_one_attendance_per_lesson_student"),
        ]


class SchoolAttendanceChange(models.Model):
    """Davomat o'zgarishlari tarixi: har belgi va har o'zgarish alohida qator (faqat qo'shiladi)."""

    lesson = models.ForeignKey(SchoolLesson, on_delete=models.CASCADE, related_name="attendance_changes")
    student = models.ForeignKey(SchoolStudent, on_delete=models.PROTECT, related_name="+")
    old_status = models.CharField(max_length=10, choices=SchoolAttendanceStatus.choices, blank=True)
    new_status = models.CharField(max_length=10, choices=SchoolAttendanceStatus.choices)
    old_note = models.CharField(max_length=200, blank=True)
    new_note = models.CharField(max_length=200, blank=True)
    changed_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")
    changed_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-changed_at", "-id"]
        indexes = [models.Index(fields=["lesson", "student"], name="schatt_lesson_student")]

    def save(self, *args, **kwargs):
        if self.pk is not None:
            raise ValueError("Davomat tarixi o'zgartirilmaydi.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValueError("Davomat tarixi o'chirilmaydi.")


class SchoolGradeChange(models.Model):
    """Baholar tarixi: qo'yish / o'zgartirish / o'chirish (faqat qo'shiladi). Baho o'chirilsa ham tarix qoladi."""

    class Action(models.TextChoices):
        ADDED = "added", "Qo'yildi"
        UPDATED = "updated", "O'zgartirildi"
        DELETED = "deleted", "O'chirildi"

    organization = models.ForeignKey(Organization, on_delete=models.CASCADE, related_name="+")
    grade = models.ForeignKey("SchoolGrade", null=True, on_delete=models.SET_NULL, related_name="changes")
    student = models.ForeignKey(SchoolStudent, on_delete=models.PROTECT, related_name="+")
    assignment = models.ForeignKey(TeachingAssignment, on_delete=models.PROTECT, related_name="+")
    action = models.CharField(max_length=8, choices=Action.choices)
    old_value = models.DecimalField(max_digits=6, decimal_places=2, null=True, blank=True)
    new_value = models.DecimalField(max_digits=6, decimal_places=2, null=True, blank=True)
    old_label = models.CharField(max_length=2, blank=True)
    new_label = models.CharField(max_length=2, blank=True)
    old_comment = models.CharField(max_length=300, blank=True)
    new_comment = models.CharField(max_length=300, blank=True)
    changed_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")
    changed_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-changed_at", "-id"]
        indexes = [models.Index(fields=["student", "assignment"], name="schgradechg_stud_assign")]

    def save(self, *args, **kwargs):
        if self.pk is not None:
            raise ValueError("Baholar tarixi o'zgartirilmaydi.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValueError("Baholar tarixi o'chirilmaydi.")


class SchoolGradeKind(models.TextChoices):
    LESSON = "lesson", "Dars bahosi"
    HOMEWORK = "homework", "Uy vazifasi"
    TEST = "test", "Nazorat ishi"
    EXAM = "exam", "Imtihon"
    TERM_FINAL = "term_final", "Chorak/davr bahosi"
    YEAR_FINAL = "year_final", "Yillik baho"


class SchoolGrade(models.Model):
    """O'quvchining fandan bahosi. `value` — shkala qiymati (harfli shkalada GPA), `label` — harf."""

    organization = models.ForeignKey(Organization, on_delete=models.CASCADE, related_name="+")
    year = models.ForeignKey(AcademicYear, on_delete=models.PROTECT, related_name="+")
    term = models.ForeignKey(Term, null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    student = models.ForeignKey(SchoolStudent, on_delete=models.PROTECT, related_name="grades")
    assignment = models.ForeignKey(TeachingAssignment, on_delete=models.PROTECT, related_name="grades")
    lesson = models.ForeignKey(SchoolLesson, null=True, blank=True, on_delete=models.SET_NULL, related_name="grades")
    exam = models.ForeignKey("SchoolExam", null=True, blank=True, on_delete=models.SET_NULL, related_name="grades")
    kind = models.CharField(max_length=12, choices=SchoolGradeKind.choices, default=SchoolGradeKind.LESSON)
    date = models.DateField()
    value = models.DecimalField(max_digits=6, decimal_places=2)
    label = models.CharField(max_length=2, blank=True)
    comment = models.CharField(max_length=300, blank=True)
    graded_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["date", "id"]
        indexes = [models.Index(fields=["student", "assignment"], name="school_grade_stud_assign_idx"),
                   models.Index(fields=["assignment", "date"], name="school_grade_assign_date_idx")]
        constraints = [
            models.UniqueConstraint(fields=["student", "assignment", "term"], condition=Q(kind="term_final"),
                                    name="one_term_final_per_student_assignment"),
            models.UniqueConstraint(fields=["student", "assignment", "year"], condition=Q(kind="year_final"),
                                    name="one_year_final_per_student_assignment"),
            models.CheckConstraint(condition=Q(value__gte=0), name="school_grade_value_non_negative"),
        ]


class SchoolHomework(models.Model):
    """Uy vazifasi: sinf + fan (biriktirish) uchun, topshirish muddati bilan."""

    organization = models.ForeignKey(Organization, on_delete=models.CASCADE, related_name="+")
    year = models.ForeignKey(AcademicYear, on_delete=models.PROTECT, related_name="+")
    school_class = models.ForeignKey(SchoolClass, on_delete=models.PROTECT, related_name="homework")
    assignment = models.ForeignKey(TeachingAssignment, on_delete=models.PROTECT, related_name="homework")
    lesson = models.ForeignKey(SchoolLesson, null=True, blank=True, on_delete=models.SET_NULL, related_name="homework")
    title = models.CharField(max_length=200)
    description = models.TextField(blank=True, max_length=4000)
    assigned_date = models.DateField()
    due_date = models.DateField()
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-due_date", "-id"]
        indexes = [models.Index(fields=["school_class", "due_date"], name="school_hw_class_due_idx")]
        constraints = [
            models.CheckConstraint(condition=Q(due_date__gte=models.F("assigned_date")),
                                   name="school_hw_due_after_assigned"),
        ]


class SchoolHomeworkStatus(models.TextChoices):
    PENDING = "pending", "Kutilmoqda"
    DONE = "done", "Topshirdi"
    LATE = "late", "Kech topshirdi"
    MISSING = "missing", "Topshirmadi"
    EXCUSED = "excused", "Sababli"


class SchoolHomeworkResult(models.Model):
    homework = models.ForeignKey(SchoolHomework, on_delete=models.CASCADE, related_name="results")
    student = models.ForeignKey(SchoolStudent, on_delete=models.PROTECT, related_name="homework_results")
    status = models.CharField(max_length=10, choices=SchoolHomeworkStatus.choices,
                              default=SchoolHomeworkStatus.PENDING)
    note = models.CharField(max_length=200, blank=True)
    grade = models.OneToOneField(SchoolGrade, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    checked_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")
    checked_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["homework", "student"], name="one_homework_result_per_student"),
        ]


class SchoolExamKind(models.TextChoices):
    TEST = "test", "Nazorat ishi"
    MIDTERM = "midterm", "Oraliq imtihon"
    FINAL = "final", "Yakuniy imtihon"


class SchoolExam(models.Model):
    """Nazorat ishi yoki imtihon: sinf + fan, sana (ixtiyoriy dars vaqti/xona)."""

    organization = models.ForeignKey(Organization, on_delete=models.CASCADE, related_name="+")
    year = models.ForeignKey(AcademicYear, on_delete=models.PROTECT, related_name="+")
    school_class = models.ForeignKey(SchoolClass, on_delete=models.PROTECT, related_name="exams")
    assignment = models.ForeignKey(TeachingAssignment, on_delete=models.PROTECT, related_name="exams")
    kind = models.CharField(max_length=10, choices=SchoolExamKind.choices, default=SchoolExamKind.TEST)
    title = models.CharField(max_length=200)
    date = models.DateField()
    period = models.ForeignKey(BellPeriod, null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    classroom = models.ForeignKey(Classroom, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    duration_minutes = models.PositiveSmallIntegerField(null=True, blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["date", "id"]
        indexes = [models.Index(fields=["school_class", "date"], name="school_exam_class_date_idx")]
        constraints = [
            models.CheckConstraint(condition=Q(duration_minutes__isnull=True) | Q(duration_minutes__gte=1),
                                   name="school_exam_duration_positive"),
        ]


class SchoolExamResultStatus(models.TextChoices):
    GRADED = "graded", "Baholandi"
    ABSENT = "absent", "Qatnashmadi"
    EXCUSED = "excused", "Sababli"


class SchoolExamResult(models.Model):
    exam = models.ForeignKey(SchoolExam, on_delete=models.CASCADE, related_name="results")
    student = models.ForeignKey(SchoolStudent, on_delete=models.PROTECT, related_name="exam_results")
    status = models.CharField(max_length=10, choices=SchoolExamResultStatus.choices)
    grade = models.OneToOneField(SchoolGrade, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    comment = models.CharField(max_length=300, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["exam", "student"], name="one_exam_result_per_student"),
        ]


# --- Shartnomalar, o'qish haqi va to'lovlar (7-bosqich, 7-qadam) ------------------------


class TuitionFee(models.Model):
    """O'quv yili va sinf darajasi uchun oylik o'qish haqi (shartnomada summa berilmasa shundan olinadi)."""

    organization = models.ForeignKey(Organization, on_delete=models.CASCADE, related_name="+")
    year = models.ForeignKey(AcademicYear, on_delete=models.CASCADE, related_name="fees")
    level = models.ForeignKey(GradeLevel, on_delete=models.CASCADE, related_name="fees")
    monthly_amount = models.DecimalField(max_digits=14, decimal_places=2)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["year_id", "level__ordinal"]
        constraints = [
            models.UniqueConstraint(fields=["year", "level"], name="school_one_fee_per_year_level"),
            models.CheckConstraint(condition=Q(monthly_amount__gt=0), name="school_fee_positive"),
        ]


class SchoolContractStatus(models.TextChoices):
    ACTIVE = "active", "Amalda"
    TERMINATED = "terminated", "Bekor qilingan"


class SchoolContract(models.Model):
    """O'quvchi bilan o'quv yiliga tuzilgan shartnoma. Qarz shundan hisoblanadi (saqlanmaydi)."""

    organization = models.ForeignKey(Organization, on_delete=models.CASCADE, related_name="school_contracts")
    student = models.ForeignKey(SchoolStudent, on_delete=models.PROTECT, related_name="contracts")
    year = models.ForeignKey(AcademicYear, on_delete=models.PROTECT, related_name="contracts")
    number = models.CharField(max_length=30)
    payer_name = models.CharField(max_length=200, blank=True)
    payer_phone = models.CharField(max_length=30, blank=True)
    monthly_amount = models.DecimalField(max_digits=14, decimal_places=2)
    discount_percent = models.DecimalField(max_digits=5, decimal_places=2, default=0)
    start_month = models.DateField()  # oyning 1-sanasi
    end_month = models.DateField()  # oyning 1-sanasi (shu oy ham hisoblanadi)
    status = models.CharField(max_length=12, choices=SchoolContractStatus.choices,
                              default=SchoolContractStatus.ACTIVE)
    signed_on = models.DateField()
    terminated_on = models.DateField(null=True, blank=True)
    termination_reason = models.CharField(max_length=300, blank=True)
    note = models.CharField(max_length=300, blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-year_id", "number"]
        indexes = [models.Index(fields=["organization", "year", "status"], name="school_contract_org_idx")]
        constraints = [
            models.UniqueConstraint(fields=["organization", "year", "number"], name="school_unique_contract_number"),
            models.UniqueConstraint(fields=["student", "year"], condition=Q(status="active"),
                                    name="school_one_active_contract"),
            models.CheckConstraint(condition=Q(monthly_amount__gt=0), name="school_contract_amount_positive"),
            models.CheckConstraint(condition=Q(discount_percent__gte=0, discount_percent__lte=100),
                                   name="school_contract_discount_range"),
            models.CheckConstraint(condition=Q(end_month__gte=models.F("start_month")),
                                   name="school_contract_months_ordered"),
            models.CheckConstraint(condition=Q(status="active") | Q(terminated_on__isnull=False),
                                   name="school_contract_terminated_has_date"),
        ]


class SchoolPaymentStatus(models.TextChoices):
    VALID = "valid", "Amalda"
    VOIDED = "voided", "Bekor qilingan"


class SchoolPaymentMethod(models.TextChoices):
    CASH = "cash", "Naqd"
    CARD = "card", "Karta"
    TRANSFER = "transfer", "Bank o'tkazmasi"
    OTHER = "other", "Boshqa"


class SchoolPayment(models.Model):
    """Shartnoma bo'yicha to'lov. O'chirilmaydi: xato bo'lsa sabab bilan bekor qilinadi."""

    organization = models.ForeignKey(Organization, on_delete=models.CASCADE, related_name="+")
    contract = models.ForeignKey(SchoolContract, on_delete=models.PROTECT, related_name="payments")
    student = models.ForeignKey(SchoolStudent, on_delete=models.PROTECT, related_name="payments")
    amount = models.DecimalField(max_digits=14, decimal_places=2)
    method = models.CharField(max_length=10, choices=SchoolPaymentMethod.choices, default=SchoolPaymentMethod.CASH)
    paid_on = models.DateField()
    note = models.CharField(max_length=300, blank=True)
    client_ref = models.CharField(max_length=64, blank=True)
    status = models.CharField(max_length=10, choices=SchoolPaymentStatus.choices, default=SchoolPaymentStatus.VALID)
    voided_at = models.DateTimeField(null=True, blank=True)
    voided_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                  related_name="+")
    void_reason = models.CharField(max_length=300, blank=True)
    received_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-paid_on", "-id"]
        indexes = [
            models.Index(fields=["organization", "paid_on"], name="school_pay_org_paid_idx"),
            models.Index(fields=["contract", "status"], name="school_pay_contract_idx"),
        ]
        constraints = [
            models.CheckConstraint(condition=Q(amount__gt=0), name="school_pay_amount_positive"),
            models.UniqueConstraint(fields=["organization", "client_ref"], condition=~Q(client_ref=""),
                                    name="school_pay_unique_client_ref"),
            models.CheckConstraint(condition=Q(status="valid") | Q(voided_at__isnull=False),
                                   name="school_pay_voided_has_time"),
        ]


class EmploymentType(models.TextChoices):
    FULL_TIME = "full_time", "To'liq stavka"
    PART_TIME = "part_time", "Yarim stavka / soatbay"
    CONTRACT = "contract", "Shartnoma asosida"


class StaffProfile(models.Model):
    """Xodimning maktabdagi kadrlar ma'lumoti. Rol va faollik `Membership` da; bu yerda lavozim, ish turi, qabul sanasi.

    Profil keyin ham o'chirilmaydi (xodim nofaol bo'lsa ham tarix qoladi)."""

    organization = models.ForeignKey(Organization, on_delete=models.CASCADE, related_name="staff_profiles")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="+")
    position = models.CharField("lavozim", max_length=100, blank=True)
    employment_type = models.CharField(max_length=10, choices=EmploymentType.choices, default=EmploymentType.FULL_TIME)
    hired_on = models.DateField("ishga qabul sanasi", null=True, blank=True)
    qualification = models.CharField("malaka / toifa", max_length=200, blank=True)
    note = models.TextField("izoh", blank=True, max_length=2000)
    updated_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["organization", "user"], name="one_staff_profile_per_org_user"),
        ]


# --- O'quvchi va ota-ona kirishi (8-bosqich, 3-qadam) ----------------------------------------


class SchoolAccessKind(models.TextChoices):
    STUDENT = "student", "O'quvchining o'zi"
    GUARDIAN = "guardian", "Ota-ona/vasiy"


class SchoolAccessCode(models.Model):
    """Maktab bergan bir martalik kod: o'quvchi yoki ota-ona akkauntini o'quvchiga bog'laydi. Kod bazada saqlanmaydi (HMAC)."""

    organization = models.ForeignKey(Organization, on_delete=models.CASCADE, related_name="+")
    student = models.ForeignKey(SchoolStudent, on_delete=models.CASCADE, related_name="access_codes")
    kind = models.CharField(max_length=10, choices=SchoolAccessKind.choices)
    code_hash = models.CharField(max_length=64, unique=True, editable=False)
    expires_at = models.DateTimeField()
    used_at = models.DateTimeField(null=True, blank=True)
    used_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                related_name="+")
    cancelled_at = models.DateTimeField(null=True, blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-id"]


class SchoolAccountLink(models.Model):
    """Foydalanuvchi akkaunti va o'quvchi orasidagi faol bog'lanish. O'chirilmaydi: bekor qilinganda `revoked_at` to'ladi."""

    organization = models.ForeignKey(Organization, on_delete=models.CASCADE, related_name="+")
    student = models.ForeignKey(SchoolStudent, on_delete=models.CASCADE, related_name="account_links")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="school_links")
    kind = models.CharField(max_length=10, choices=SchoolAccessKind.choices)
    created_at = models.DateTimeField(auto_now_add=True)
    revoked_at = models.DateTimeField(null=True, blank=True)
    revoked_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                   related_name="+")

    class Meta:
        ordering = ["-created_at", "-id"]
        constraints = [
            models.UniqueConstraint(fields=["student", "user"], condition=Q(revoked_at__isnull=True),
                                    name="school_one_active_link_per_user_student"),
            models.UniqueConstraint(fields=["student"], condition=Q(revoked_at__isnull=True, kind="student"),
                                    name="school_one_student_account"),
        ]
