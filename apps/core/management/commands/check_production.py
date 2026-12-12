from django.core.management.base import BaseCommand, CommandError

from apps.core import prodcheck


class Command(BaseCommand):
    help = ("Serverga joylashdan oldingi tekshiruv: sozlamalar, HTTPS, sirlar, Redis, SMS, media, migratsiyalar. "
            "FAIL bo'lsa xato bilan tugaydi. `--strict`: WARN ham xato hisoblanadi. `--no-db`: bazasiz.")

    def add_arguments(self, parser):
        parser.add_argument("--strict", action="store_true")
        parser.add_argument("--no-db", action="store_true")

    def handle(self, *args, **options):
        results = prodcheck.run_checks(check_database=not options["no_db"])
        style = {"OK": self.style.SUCCESS, "WARN": self.style.WARNING, "FAIL": self.style.ERROR}
        for level, text in results:
            self.stdout.write(style[level](f"[{level:4}] ") + text)
        fails = sum(1 for lv, _ in results if lv == prodcheck.FAIL)
        warns = sum(1 for lv, _ in results if lv == prodcheck.WARN)
        self.stdout.write(f"\nNatija: {fails} ta FAIL, {warns} ta WARN.")
        if fails or (options["strict"] and warns):
            raise CommandError("Serverga joylashishga tayyor emas.")
        self.stdout.write(self.style.SUCCESS("Tayyor."))
