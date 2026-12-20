from django.core.management.base import BaseCommand

from apps.organizations.roles import ROLE_PERMISSIONS, ROLE_RANK, Role

AREAS = {
    "org": "Tashkilot", "branch": "Filiallar", "members": "A'zolar va takliflar", "audit": "Audit jurnali",
    "billing": "Obuna va to'lov", "listing": "Marketplace e'lonlari", "application": "Marketplace arizalari",
    "promotion": "Reklama", "student": "O'quvchilar (markaz)", "lead": "Mijozlar", "course": "Kurslar",
    "group": "Guruhlar", "room": "Xonalar", "schedule": "Dars jadvali", "attendance": "Davomat",
    "academic": "Baho, uy vazifasi, materiallar", "payment": "To'lovlar", "expense": "Xarajatlar",
    "finance": "Moliyaviy hisobot", "salary": "Ish haqi", "notification": "Bildirishnomalar",
    "report": "Hisobotlar", "school": "Maktab", "admission": "Maktab qabuli",
}


def build():
    perms = sorted({p for ps in ROLE_PERMISSIONS.values() for p in ps})
    roles = sorted(Role, key=lambda r: -ROLE_RANK[r])
    lines = ["# Rollar va huquqlar jadvali", "",
             "Bu fayl `python manage.py permission_matrix` buyrug'i bilan koddan avtomatik chiqariladi "
             "(`apps/organizations/roles.py`). Qo'lda tahrirlamang.", "",
             "Rollar darajasi (yuqoridan pastga): " + " > ".join(r.label for r in roles) + ". "
             "Rolni faqat o'zidan **past** darajali foydalanuvchiga berish/o'zgartirish mumkin (egasidan tashqari).", ""]
    for area in AREAS:
        rows = [p for p in perms if p.split(".")[0] == area]
        if not rows:
            continue
        lines += [f"## {AREAS[area]}", "", "| Ruxsat | " + " | ".join(r.label for r in roles) + " |",
                  "|---|" + "---|" * len(roles)]
        for p in rows:
            lines.append(f"| `{p}` | " + " | ".join("✔" if p in ROLE_PERMISSIONS[r] else "—" for r in roles) + " |")
        lines.append("")
    rest = [p for p in perms if p.split(".")[0] not in AREAS]
    assert not rest, f"Jadvalda bo'lim yo'q: {rest}"
    return "\n".join(lines)


class Command(BaseCommand):
    help = "Rollar × ruxsatlar jadvalini Markdown ko'rinishida chiqaradi (docs/rollar-huquqlar-jadvali.md uchun)."

    def handle(self, *args, **options):
        self.stdout.write(build())
