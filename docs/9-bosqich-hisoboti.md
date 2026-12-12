# 9-bosqich hisoboti: server va xavfsizlik

## Reja
1. **Zaxira nusxa va tiklash, fayllar hajmi, cron** (shu qadam)
2. Redis ishlamay qolganda throttle xatti-harakati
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
- 