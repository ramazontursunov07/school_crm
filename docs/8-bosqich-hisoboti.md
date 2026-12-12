# 8-bosqich: Mahsulotlarni bog'lash — hisobot

## Reja
1. **SMS va email yuborish (provayder, navbat, qayta urinish)** — shu hisobotning 1-qadam bo'limi
2. Hodisalar bo'yicha xabarlar (sinov tugashi, qarz eslatmasi, sababsiz kelmaganlik, shikoyat, reklama tugashi)
3. O'quvchi va ota-ona kirishi (mavjud `family` bilan bog'lash)
4. Marketplace ↔ CRM/maktab bog'lash

## 1-qadam: SMS va email yuborish

- **SMS provayderi** (`apps/notifications/sms.py`): hozircha Eskiz (`SMS_PROVIDER=eskiz`). `.env`: `ESKIZ_EMAIL`, `ESKIZ_PASSWORD`, `ESKIZ_FROM` (standart `4546`),
  `SMS_TIMEOUT` (10 s), `SMS_DEFAULT_COUNTRY_CODE` (9 xonali raqamga `998` qo'shiladi). Token keshda saqlanadi (25 kun), eskirsa bir marta yangilanadi.
  `SMS_PROVIDER` bo'sh bo'lsa SMS yuborilmaydi (tasdiqlash kodi — avvalgidek `503`). Boshqa provayder qo'shish: `PROVIDERS` ga sinf qo'shish yetarli.
- **Xatolar:** `SmsError(retryable)`: tarmoq, 5xx, 429 — qayta uriniladi; 4xx, noto'g'ri raqam, bo'sh matn — qayta urinilmaydi.
- **Maxfiylik:** xabar matni va to'liq telefon logga yozilmaydi (faqat `***123` va holat kodi). Tasdiqlash kodi telefonga shu provayder orqali **darhol** yuboriladi va
  hech qayerda saqlanmaydi (navbatga tushmaydi); konsol rejimi (`SHOW_CODES_IN_CONSOLE`) o'zgarmagan.
- **Chiquvchi xabarlar navbati** (`OutboxMessage`, `apps/notifications/outbox.py`): `enqueue(channel, recipient, body, kind, …, dedupe_key)` — hech qachon xato ko'tarmaydi,
  asosiy amalni (to'lov, ariza) to'xtatmaydi. `dedupe_key` bir xil xabarni ikki marta navbatga qo'ymaydi; bir qabul qiluvchiga soatiga ≤ 20 ta.
  `process_outbox()` har xabarni bir marta yuboradi (qator qulflanadi, parallel ishchilar bir-birini kutmaydi); xato bo'lsa 1, 5, 15, 60, 240 daqiqadan keyin qayta
  uriniladi, 6-urinishda «yuborilmadi» (`dead`) bo'ladi. Kutilmagan xato bitta xabarni kechiktiradi, qolganlarni to'xtatmaydi.
- **Buyruq:** `python manage.py process_outbox [--limit 100] [--purge-days 30]` — navbatni yuboradi va eski (yuborilgan/o'lik) yozuvlarni matni bilan o'chiradi.
  **Serverda har daqiqa ishga tushirilishi kerak** (cron/fon vazifasi — 9-bosqichda jadvalga qo'yiladi).
- **Admin:** `OutboxMessage` ro'yxati (matn va manzil adminda ko'rsatilmaydi).
- **Cheklovlar:** Eskiz API'si ushbu muhitda haqiqiy akkaunt bilan sinalmagan (so'rovlar sinov uchun almashtirilgan) — ulashdan keyin bitta sinov SMS yuborib tekshiring;
  yetkazib berish hisoboti (callback) va balans nazorati yo'q; foydalanuvchi xabar turlarini o'chirib qo'yishi (sozlama) 2-qadamda; push-bildirishnoma yo'q.
- 