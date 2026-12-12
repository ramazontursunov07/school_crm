from django.core.management.base import BaseCommand, CommandError

from apps.core import antivirus


class Command(BaseCommand):
    help = "ClamAV (clamd) ishlayaptimi tekshiradi. Ishlamasa xato bilan tugaydi (cron/monitoring uchun)."

    def handle(self, *args, **options):
        if not antivirus.enabled():
            self.stdout.write("Antivirus o'chiq (CLAMAV_HOST bo'sh).")
            return
        if not antivirus.ping():
            raise CommandError("clamd javob bermayapti.")
        self.stdout.write(self.style.SUCCESS("clamd ishlayapti."))
