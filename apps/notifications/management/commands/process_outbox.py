from django.core.management.base import BaseCommand

from apps.notifications.outbox import process_outbox, purge_outbox


class Command(BaseCommand):
    help = "Chiquvchi email/SMS navbatini yuboradi va eski yozuvlarni tozalaydi (har daqiqa ishga tushirish mumkin)."

    def add_arguments(self, parser):
        parser.add_argument("--limit", type=int, default=100)
        parser.add_argument("--purge-days", type=int, default=30)

    def handle(self, *args, **options):
        stats = process_outbox(limit=options["limit"])
        purged = purge_outbox(days=options["purge_days"])
        self.stdout.write(f"Yuborildi: {stats['sent']}, qayta uriniladi: {stats['retry']}, "
                          f"o'ldi: {stats['dead']}, tozalandi: {purged}")
