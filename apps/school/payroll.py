"""Maktab ish haqi uchun jurnal ma'lumotlari (hisoblash mexanizmi `apps.crm.salary` da umumiy)."""

from .models import JournalLessonStatus, SchoolLesson


def held_lessons(org, user_id, start, nxt):
    """Oy [start, nxt) ichida xodim **haqiqatda o'tkazgan** darslar soni.

    `SchoolLesson.teacher` — darsni o'tkazgan o'qituvchi (almashtirilgan bo'lsa, almashtiruvchi),
    shuning uchun almashtiruvchi o'z ish haqiga oladi, almashtirilgan o'qituvchi esa olmaydi."""
    return SchoolLesson.objects.filter(
        organization=org, teacher_id=user_id, status=JournalLessonStatus.HELD,
        date__gte=start, date__lt=nxt).count()
