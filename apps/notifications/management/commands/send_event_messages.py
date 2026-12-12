from django.core.management.base import BaseCommand

from apps.notifications import events


class Command(BaseCommand):
    help = ("Hodisa xabarlarini navbatga qo'yadi: obuna/sinov va reklama tugashi, maktab qarz eslatmasi. "
            "Kuniga bir marta ishga tushiring; qayta ishga tushirish xavfsiz (takroriy xabar ketmaydi). "
            "Yuborishni `process_outbox` bajaradi.")

    def handle(self, *args, **options):
        for name, count in events.run_all().items():
            self.stdout.write(f"{name}: {count}")
