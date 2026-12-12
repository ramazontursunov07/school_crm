from django.core.cache import caches
from django.core.management.base import BaseCommand, CommandError


class Command(BaseCommand):
    help = "Kesh (Redis) ishlayotganini tekshiradi. Ishlamasa xato bilan tugaydi (monitoring/cron uchun)."

    def handle(self, *args, **options):
        cache = caches["default"]
        if not hasattr(cache, "probe"):
            self.stdout.write("Kesh: jarayon xotirasi (REDIS_URL sozlanmagan).")
            return
        if cache.probe():
            self.stdout.write("Kesh: Redis ishlayapti.")
            return
        raise CommandError(
            "Redis javob bermayapti. Throttle vaqtincha jarayon xotirasida ishlayapti (himoya yumshagan)."
        )
    