#!/bin/sh
# Zaxiradan tiklash. DIQQAT: joriy bazadagi ma'lumotlar O'CHIRILADI.
# Ishlatish:  sh deploy/restore.sh backups/db-YYYYMMDD-HHMMSS.dump [backups/media-YYYYMMDD-HHMMSS.tar.gz]
set -eu

cd "$(dirname "$0")/.."
DB_FILE="${1:-}"
MEDIA_FILE="${2:-}"
DC="${DC:-docker compose}"
[ -n "$DB_FILE" ] && [ -f "$DB_FILE" ] || { echo "Ishlatish: $0 <db.dump> [media.tar.gz]" >&2; exit 2; }
[ -z "$MEDIA_FILE" ] || [ -f "$MEDIA_FILE" ] || { echo "Media fayl topilmadi" >&2; exit 2; }

set -a; . ./.env; set +a

printf "Baza '%s' to'liq almashtiriladi. Davom etasizmi? (ha/yo'q): " "$DB_NAME"
read -r ANS
[ "$ANS" = "ha" ] || { echo "Bekor qilindi."; exit 1; }

$DC stop web
# --clean --if-exists: mavjud obyektlarni o'chirib qayta yaratadi.
$DC exec -T db pg_restore -U "$DB_USER" -d "$DB_NAME" --clean --if-exists --no-owner < "$DB_FILE"

if [ -n "$MEDIA_FILE" ]; then
  # Hajm (mount) ning o'zini o'chirib bo'lmaydi: faqat ichidagini tozalaymiz, keyin arxivni ochamiz.
  $DC run --rm --no-deps -T web sh -c 'find /var/lib/school_crm/media -mindepth 1 -delete && tar -xzf - -C /var/lib/school_crm' < "$MEDIA_FILE"
fi

$DC start web
echo "Tiklandi. Tekshiring: python manage.py check / admin va login."
