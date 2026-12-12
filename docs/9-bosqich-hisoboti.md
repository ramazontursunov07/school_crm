# 9-bosqich hisoboti: server va xavfsizlik

## Reja
1. **Zaxira nusxa va tiklash, fayllar hajmi, cron** (shu qadam)
2. **Redis ishlamay qolganda throttle xatti-harakati** (2-qadam bo'limi)
3. Fayl yuklash xavfsizligi (web server limiti, antivirus) va hisobotlar eksporti
4. HTTPS / AWS tozalash, yakuniy tekshiruv ro'yxati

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