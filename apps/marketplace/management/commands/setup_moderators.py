from django.contrib.auth.models import Group, Permission
from django.core.management.base import BaseCommand

GROUP = "Moderator"
CODENAMES = [
    "view_report", "change_report",
    "view_listing", "change_listing",
    "view_review", "change_review",
]


class Command(BaseCommand):
    help = "\"Moderator\" guruhini yaratadi (takroriy ishga tushirish zararsiz). Moderatorni admin paneldan shu guruhga qo'shing."

    def handle(self, *args, **options):
        group, created = Group.objects.get_or_create(name=GROUP)
        permissions = Permission.objects.filter(
            content_type__app_label="marketplace", codename__in=CODENAMES
        )
        group.permissions.set(permissions)
        self.stdout.write(
            f"Guruh {'yaratildi' if created else 'yangilandi'}: {GROUP} ({permissions.count()} ruxsat)."
        )
