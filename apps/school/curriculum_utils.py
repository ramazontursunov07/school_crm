from .models import CurriculumItem


def hours_map(org):
    """{(sinf darajasi, fan): haftalik soat} — o'quv dasturidan."""
    return {(c.level_id, c.subject_id): c.hours_per_week for c in CurriculumItem.objects.filter(organization=org)}
