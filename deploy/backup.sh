#!/bin/sh
# Zaxira nusxa: PostgreSQL (pg_dump) + yuklangan fayllar (media).
# Ishlatish (serverda, loyiha papkasida):   sh deploy/backup.sh
# Papka:  BACKUP_DIR (standart: ./backups). Saqlash muddati: KEEP_DAYS (standart 14).
set -eu

cd "$(dirname "$0")/.."
BACKUP_DIR="${BACKUP_DIR:-./backups}"
KEEP_DAYS="${KEEP_DAYS:-14}"
STAMP="$(date +%Y%m%d-%H%M%S)"
DC="${DC:-docker compose}"

mkdir -p "$BACKUP_DIR"
umask 077   # zaxira fayllarini faqat egasi o'qisin

# .env dan DB_USER/DB_NAME ni olish (parol kerak emas: db konteyner ichida).
set -a; . ./.env; set +a

DB_FILE="$BACKUP_DIR/db-$STAMP.dump"
MEDIA_FILE="$BACKUP_DIR/media-$STAMP.tar.gz"

# -T: terminalsiz (cron uchun). -Fc: siqilgan, pg_restore bilan tiklanadi.
$DC exec -T db pg_dump -U "$DB_USER" -d "$DB_NAME" -Fc > "$DB_FILE.part"
[ -s "$DB_FILE.part" ] || { echo "XATO: bo'sh dump" >&2; rm -f "$DB_FILE.part"; exit 1; }
mv "$DB_FILE.part" "$DB_FILE"

$DC exec -T web tar -czf - -C /var/lib/school_crm media > "$MEDIA_FILE.part"
mv "$MEDIA_FILE.part" "$MEDIA_FILE"

# Eski nusxalarni o'chirish
find "$BACKUP_DIR" -maxdepth 1 \( -name 'db-*.dump' -o -name 'media-*.tar.gz' \) -mtime +"$KEEP_DAYS" -delete

echo "OK: $DB_FILE ($(wc -c < "$DB_FILE") bayt), $MEDIA_FILE"
