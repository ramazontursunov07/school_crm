# 9-bosqich hisoboti: server va xavfsizlik

## Reja
1. **Zaxira nusxa va tiklash, fayllar hajmi, cron** (shu qadam)
2. **Redis ishlamay qolganda throttle xatti-harakati** (2-qadam bo'limi)
3. **Fayl yuklash xavfsizligi (web server limiti, antivirus) va hisobotlar eksporti** (3-qadam bo'limi)
4. **HTTPS, serverga joylash tekshiruvi, yakuniy ro'yxat** (4-qadam bo'limi, `docs/deploy-royxati.md`)

## 1-qadam: zaxira, tiklash, cron

### Muammo
- Yuklangan fayllar (`MEDIA_ROOT`) konteyner ichida edi: qayta qurilganda yo'qolardi.
- Zaxira nusxa yo'q edi; fon vazifalari (`process_outbox`, `send_event_messages`, `expire_trials`) qo'lda ishga tushirilardi.

### Nima qilindi
- `Docker-compose.yml`: `media` hajmi (`/var/lib/school_crm/media`), `MEDIA_ROOT` shu yo'lga qaratildi. `Dockerfile` papkani yaratadi.
- `deploy/backup.sh`: `pg_dump -Fc` + media `tar.gz`; `backups/` papkasiga; `KEEP_DAYS` (14) kundan eskilari o'chadi; fayllar faqat egasiga o'qiladi; bo'sh dump xato beradi.
- `deploy/restore.sh`: dump (va ixtiyoriy media) dan tiklaydi; avval tasdiq so'raydi ("ha"), `web` ni to'xtatib, tiklab, qayta yoqadi.
- `deploy/crontab.example`: zaxira (03:00), outbox (har daqiqa), hodisa xabarlari (15 daqiqa), sinov muddati (soatiga).
- `.gitattributes`: `*.sh` LF bilan saqlanadi (Windowsda CRLF skriptni buzmasligi uchun). `.gitignore`: `backups/`.

### Serverda ishga tushirish
```
docker compose up -d --build
sh deploy/backup.sh
crontab -e     # deploy/crontab.example ni qo'shing, PROJ yo'lini to'g'rilang
```
Muhim: eski konteynerdagi media fayllar (bo'lsa) yangi hajmga o'tmaydi; avval `docker compose cp web:/app/media .` bilan oling.

### Tiklashni sinash (majburiy, kamida bir marta)
```
sh deploy/restore.sh backups/db-....dump backups/media-....tar.gz
```
Zaxira tiklanmaguncha, u zaxira hisoblanmaydi. Nusxalarni boshqa joyga ham (masalan S3 yoki boshqa server) ko'chiring: bitta serverdagi zaxira server bilan birga yo'qoladi.

### Cheklovlar
- Skriptlar Docker ichida sinalmadi (sandboxda Docker yo'q); serverda qo'lda tekshirish kerak.
- Nusxalar boshqa joyga avtomatik yuborilmaydi (keyingi qadamlarda S3 ko'riladi).

## 2-qadam: Redis ishlamay qolganda

### Muammo
Throttle (login, ro'yxatdan o'tish, parolni tiklash, admin login, ochiq katalog...), SMS tokeni va e'lon ko'rishlari hisobi umumiy keshda (Redis) turadi.
Oddiy `RedisCache` bilan Redis o'chsa, shu keshga tegadigan har so'rov xato berardi: **login ham, ro'yxatdan o'tish ham 500** bo'lib qolardi.
Qo'shimcha muammo: har so'rov Redis ulanish timeout'ini (2 soniya) kutardi, sayt sekinlashardi.

### Qaror: fail-open, lekin cheklov saqlanadi
Yangi `apps/core/cache.py` — `ResilientRedisCache` (`CACHES["default"]` shu backend, `REDIS_URL` berilganda):
- Redis xato bersa, kesh vaqtincha **jarayon xotirasiga** o'tadi. Sayt ishlayveradi, throttle ham ishlayveradi.
- Xatodan keyin `CACHE_FALLBACK_RETRY_SECONDS` (standart 10 soniya, `settings`da ixtiyoriy) Redis'ga murojaat qilinmaydi (har so'rov timeout kutmaydi),
  so'ng bitta so'rov qayta sinaydi. Redis qaytsa, o'zi Redis'ga qaytadi.
- Log: uzilish `ERROR` bilan **bir marta**, tiklanish `WARNING` bilan bir marta. Redis manzili logga chiqmaydi (unda parol bo'lishi mumkin), faqat xato turi.
- `incr` mavjud bo'lmagan kalitda beradigan `ValueError` kabi oddiy xatolar yashirilmaydi (faqat ulanish/timeout xatolari ushlanadi).
- `python manage.py check_cache` — Redis ishlayaptimi tekshiradi, ishlamasa xato bilan tugaydi (cron/monitoring uchun; `deploy/crontab.example`ga 5 daqiqalik qator qo'shildi).
  `REDIS_URL`siz (lokal) "jarayon xotirasi" deb yozadi. `/health/` o'zgarmadi: u saytning o'zi tirikligini bildiradi, Redis o'chganda konteyner qayta ishga tushirilmasligi uchun.

### Uzilish paytida himoya qanchalik yumshaydi
- Hisob har gunicorn jarayoni (hozir 3 ta) uchun alohida: limit taxminan **3 baravar** yumshaydi. Masalan, bitta akkauntga parol tanlash soatiga 10 o'rniga ~30 gacha (baribir cheklangan).
- Ko'rishlar dedup'i ham jarayon bo'yicha: uzilish paytida e'lon ko'rishlari biroz ko'p sanalishi mumkin.
- SMS provayder tokeni har jarayonda alohida olinadi (qo'shimcha login so'rovlari).

### Cheklovlar
- Redis qaytgach, fallback'dagi hisoblar Redis'ga ko'chirilmaydi: throttle hisobi noldan boshlanadi.
- "Fail-closed" (Redis o'chsa login'ni butunlay to'xtatish) ataylab tanlanmadi: Redis'ning o'chishi hamma foydalanuvchi uchun kirishni yopardi.
  Agar bunga qarshi bo'lsangiz, `login_*` throttle'lar uchun alohida qaror kerak.
- Testlar `redis` paketisiz o'tkazib yuboriladi; haqiqiy Redis bilan tekshiruv serverda (`docker compose stop redis`, login'ni sinab ko'ring, `docker compose start redis`) qo'lda qilinishi kerak.
- Sandboxda Django o'rnatilmagan: bu qadamdagi testlar bu yerda ishga tushirilmadi, o'zingizda `python manage.py test tests.core.test_cache` bilan tekshiring.
-

## 3-qadam: antivirus, nginx limitlari, CSV eksport

### Antivirus (ClamAV)
- `apps/core/antivirus.py`: clamd'ning `INSTREAM` protokoli TCP orqali (qo'shimcha kutubxona yo'q). `validate_upload()` ning **oxirida** chaqiriladi: avval arzon tekshiruvlar
  (kengaytma, signatura, hajm, PDF/Office tarkibi), faqat o'tganlari clamd'ga boradi. Virus topilsa — `400` (`file` maydonida xato), log'ga faqat virus nomi yoziladi (fayl nomi emas).
- **Yoqish:** `.env` da `CLAMAV_HOST=clamav`, so'ng `docker compose --profile antivirus up -d`. `CLAMAV_HOST` bo'sh bo'lsa tekshiruv o'chiq (lokal ishlash buzilmaydi).
  `Docker-compose.yml` ga `clamav` xizmati qo'shildi (`profiles: [antivirus]`, virus bazasi `clamdb` hajmida; birinchi ishga tushishda baza yuklanishi uchun ~2 daqiqa kerak).
- **clamd ishlamasa:** `CLAMAV_REQUIRED=False` (standart) — fayl qabul qilinadi, lekin `ERROR` log yoziladi (Redis uchun tanlangan fail-open bilan bir xil mantiq);
  `CLAMAV_REQUIRED=True` — yuklash `503 antivirus_unavailable` bilan to'xtaydi. Tekshirilmagan fayl o'tmasligi muhim bo'lsa `True` qo'ying.
- `python manage.py check_antivirus` — clamd tirikligini tekshiradi (ishlamasa xato bilan tugaydi); `deploy/crontab.example` ga 5 daqiqalik qator qo'shildi.
- Fayl hajmi clamd'ning `StreamMaxLength` (standart 25 MB) chegarasidan kichik bo'lishi kerak: bizda 5 MB. Chegara oshsa clamd `ERROR` qaytaradi — bu «clamd ishlamayapti» deb hisoblanadi.

### Web server (nginx) limitlari
- `deploy/nginx.conf.example` va `deploy/proxy_school_crm.conf.example` (serverda `/etc/nginx/` ga nusxalanadi):
  umumiy `client_max_body_size 1m`; fayl yuklaydigan `/api/v1/organizations/<id>/materials/` uchun `12m` (Django limiti bilan bir xil) va uzunroq `client_body_timeout`;
  `limit_req`: umumiy API (20 so'rov/s, IP bo'yicha) va `auth/` (5/daqiqa); `/media/` tashqariga berilmaydi (fayllar faqat ruxsat tekshiradigan API orqali);
  `server_tokens off`, xavfsizlik sarlavhalari. Django'ning `RequestSizeLimitMiddleware` faqat `Content-Length` ga tayanadi — chunked so'rovni faqat nginx to'xtata oladi, shuning uchun nginx shart.

### CSV eksport
- `apps/core/exports.py`: UTF-8 **BOM** (Excel o'zbekcha harflarni to'g'ri ochadi), ajratgich `;`, **CSV-inyeksiyadan himoya** (`=`, `+`, `-`, `@`, tab, CR bilan boshlanadigan matn oldiga `'` qo'yiladi;
  sonlar tegilmaydi), `Content-Disposition: attachment`, `Cache-Control: no-store`, `nosniff`, ko'pi bilan 20 000 qator (oshsa filtr talab qilinadi).
- **Endpointlar** (ruxsat — `payment.view`, ya'ni ko'rish ro'yxatidagi bilan bir xil; boshqa tashkilot ma'lumoti chiqmaydi):
  `organizations/<id>/finance/payments/export/` va `finance/debtors/export/` (o'quv markazi, ro'yxatdagi filtrlar bilan);
  `organizations/<id>/school/payments/export/` va `school/finance/debtors/export/` (maktab). Har eksport auditga yoziladi (`export.*`, qatorlar soni) va soatiga 30 ta bilan cheklangan (`export` throttle).

### Cheklovlar
- Antivirus va nginx sozlamalari sandboxda haqiqiy clamd/nginx bilan sinalmadi (Docker yo'q): protokol soxta clamd serveri bilan testlangan, nginx konfigi serverda `nginx -t` bilan tekshirilishi kerak.
- Eksport faqat to'lovlar va qarzdorlar uchun (hisobotlar, jurnal, ish haqi qaydnomasi eksporti keyingi qadamda kerak bo'lsa qo'shiladi); `.xlsx` yo'q (CSV Excel'da ochiladi).
- Eksport throttle ham umumiy keshda (Redis); Redis o'chsa jarayon xotirasiga o'tadi (2-qadamdagidek).
- Eslatma: eksport faylida shaxsiy ma'lumot (ism, telefon) bor; uni yuklab olgan xodim javobgarligi — tashkilot siyosati masalasi.
- Testlar: jami 1114 ta, hammasi o'tdi (20 tasi yangi); `makemigrations --check` va `spectacular --fail-on-warn` toza.

## 4-qadam: HTTPS, joylash tekshiruvi, yakuniy ro'yxat

### Nima qilindi
- `deploy/nginx-https.conf.example`: 80 -> 443 yo'naltirish, Let's Encrypt (certbot), TLS 1.2/1.3, HSTS.
- `python manage.py check_production [--strict] [--no-db]`: sozlamalarni tekshiradi (DEBUG, SECRET_KEY, ALLOWED_HOSTS, CSRF origin, secure cookie, proksi va `NUM_PROXIES`, HSTS, DB paroli, Redis, MEDIA_ROOT, antivirus, SMS, email, webhook kalitlari, qo'llanmagan migratsiyalar). FAIL bo'lsa xato bilan tugaydi; sirlar qiymati chiqmaydi.
- `DJANGO_HSTS_INCLUDE_SUBDOMAINS` va `DJANGO_HSTS_PRELOAD` (standart: o'chiq, chunki qaytarib bo'lmaydi). `check --deploy` ning 2 ogohlantirishi (W005, W021) faqat shularni yoqsangiz yo'qoladi.
- `docs/deploy-royxati.md`: qo'lda bajariladigan yakuniy ro'yxat (server, HTTPS, sirlar, zaxira, ishlash, repo tozalash).

### Cheklovlar
- Repoda AWS'ga xos kod yo'q edi; "AWS tozalash" server/repo gigienasi deb tushunildi va ro'yxatga kirdi. AWS konsolidagi bandlarni kod tekshira olmaydi.
- nginx/certbot sozlamalari va haqiqiy HTTPS sinab ko'rilmagan (muhitda nginx yo'q): `nginx -t` bilan tekshiring.
- 