# 8-bosqich: Mahsulotlarni bog'lash — hisobot

## Reja
1. **SMS va email yuborish (provayder, navbat, qayta urinish)** — shu hisobotning 1-qadam bo'limi
2. Hodisalar bo'yicha xabarlar (sinov tugashi, qarz eslatmasi, sababsiz kelmaganlik, shikoyat, reklama tugashi)
3. O'quvchi va ota-ona kirishi (mavjud `family` bilan bog'lash)
4. **Marketplace ↔ CRM/maktab bog'lash** — shu hisobotning 4-qadam bo'limi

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

## 2-qadam: hodisalar bo'yicha xabarlar

- **Modul:** `apps/notifications/events.py`. Hamma xabar `outbox.enqueue` orqali navbatga tushadi (yuborishni `process_outbox` bajaradi) va `dedupe_key` bilan himoyalangan:
  buyruq necha marta ishga tushsa ham bir xabar bir marta ketadi. Modul xato ko'tarmaydi (davomat belgilash kabi asosiy amal buzilmaydi); bitta tashkilotdagi xato boshqalarni to'xtatmaydi.
- **Obuna/sinov tugashi:** muddat tugashiga 3 kundan kam qolganda, va yana 1 kundan kam qolganda — egasi va direktorga ilova ichida + tasdiqlangan emailga (har bosqich bir martadan).
  Bekor qilingan yoki allaqachon uzaytirilgan obunaga yuborilmaydi.
- **Reklama tugashi:** faol reklama tugashiga 2 kundan kam qolganda — egasi va direktorga (ilova ichida + email), bir marta.
- **Maktab: qarz eslatmasi (SMS):** amaldagi shartnomasi bo'yicha qarzi bor o'quvchining to'lovchisiga (`payer_phone`), u bo'lmasa ota-onasiga (ko'pi bilan 2 raqam) — **oyiga bir marta**.
- **Maktab: sababsiz kelmaganlik (SMS):** davomatda o'quvchi birinchi marta «kelmadi» deb belgilansa, ota-onasiga SMS (`dars sanasi, fan`). Holat qayta o'zgartirilsa ham bitta dars uchun
  ikkinchi SMS ketmaydi. Kechagi kundan eski darsni belgilash xabar yubormaydi. «Sababli» va «kechikdi» xabar yubormaydi.
- **Sozlama:** `school/settings/` ga `notify_absence` va `notify_debt` qo'shildi (**standart o'chiq** — SMS pul sarflaydi va ota-onani ogohlantirmasdan yuborilmasligi kerak). Faqat egasi va direktor o'zgartiradi.
- **Buyruq:** `python manage.py send_event_messages` — hammasini navbatga qo'yadi. **Kuniga bir marta** ishga tushiriladi (9-bosqichda jadvalga qo'yiladi); `process_outbox` — har daqiqa.
- **Cheklovlar:** o'quv markazi (CRM) qarz eslatmasi va shikoyat xabarlari hozircha yo'q (markazda SMS sozlamasi yo'q — alohida qaror kerak); foydalanuvchi xabar turlarini o'chirib qo'yishi va
  ota-onaning SMS'dan voz kechishi yo'q; xabar matni qat'iy (o'zgartirib bo'lmaydi); qarz eslatmasi kuni sozlanmaydi (oyning birinchi ishga tushishida ketadi).
- Testlar: jami 1054 ta, hammasi o'tdi (16 tasi yangi: `tests/notifications/test_events.py`); `makemigrations --check` va `spectacular --fail-on-warn` toza.

## 3-qadam: o'quvchi va ota-ona kirishi

- **Qanday ishlaydi:** maktab xodimi (egasi, direktor, administrator) o'quvchi uchun bir martalik **kod** beradi: `POST school/students/<id>/access/ {"kind": "guardian" | "student"}`. Kod javobda
  **faqat bir marta** ko'rinadi (bazada HMAC xeshi). Muddati 7 kun, bir o'quvchiga ko'pi bilan 5 ta faol kod. Ota-ona yoki o'quvchi o'z akkauntida `POST me/school/claim/ {"code"}` bilan kodni
  kiritadi va o'quvchiga bog'lanadi. Noto'g'ri, ishlatilgan, bekor qilingan va muddati o'tgan kod uchun javob bir xil (`400`); urinishlar `school_claim` throttle bilan cheklangan (10/soat).
- **Turlar:** `guardian` — ota-ona/vasiy (bir o'quvchiga bir nechta); `student` — o'quvchining o'z akkaunti (bittadan ortiq bo'lmaydi, `student_account_exists`).
  `apps.family` bilan bog'lash: o'quvchi akkauntiga `ParentChildLink` orqali bog'langan ota-ona shu o'quvchini `access = family` bilan ko'radi (family bog'lanishi bekor qilinsa, kirish ham yo'qoladi).
- **Maktab boshqaruvi:** `students/<id>/access/` (`GET` — faol bog'lanishlar va kodlar (kodning o'zi ko'rinmaydi); `POST` — kod berish), `access/links/<id>/` (`DELETE` — bog'lanishni bekor qilish),
  `access/codes/<id>/` (`DELETE` — kodni bekor qilish). Hammasi auditga yoziladi. Faqat o'qiyotgan o'quvchi uchun kod beriladi.
- **Ota-ona/o'quvchi (o'qish uchun):** `me/school/students/` (ro'yxat: sinf, tashkilot, kirish turi), `…/<id>/`, `…/report/` (baholar va davomat), `…/homework/`, `…/attendance/?from=&to=`,
  `…/schedule/?from=&to=` (sana oralig'ida dars jadvali), `…/tuition/` (shartnoma ko'chirmasi). **O'qish haqi o'quvchining o'ziga ko'rsatilmaydi** (`403 no_tuition_access`).
  Bog'lanmagan o'quvchi uchun hamma joyda `404`.
- **Xavfsizlik:** bu akkauntlar tashkilot a'zosi emas — xodim endpointlari (`organizations/<id>/school/…`) ularga `404`; faqat yuqoridagi o'qish yo'llari ishlaydi. Yozish yo'q.
- **Parallel xavfsizlik:** bitta kodni parallel kiritganda faqat bittasi o'tadi; ikkita parallel `student` akkaunt, bitta foydalanuvchining bir o'quvchiga ikki marta bog'lanishi bazadagi noyoblik cheklovlari bilan to'siladi — testlarda tekshirilgan.
- **Cheklovlar:** o'quv markazi (CRM) o'quvchilari uchun bu kirish yo'q; kod ota-onaga qo'lda (qog'ozda/og'zaki) beriladi, SMS bilan yuborilmaydi; baho/jadval bo'yicha push xabar yo'q;
  bog'langan akkaunt tashkilotdan chiqib ketgan o'quvchida ham tarixni ko'radi (o'quvchi «chiqib ketgan» bo'lsa); kodni bir marta ko'rsatish — yo'qolsa yangisini berish kerak.
- Testlar: jami 1071 ta, hammasi o'tdi (17 tasi yangi: `tests/school/test_portal.py`); `makemigrations --check` va `spectacular --fail-on-warn` toza.

## 4-qadam: marketplace arizasi → maktab qabul arizasi

O'quv markazlarida marketplace arizasi CRM mijozi bo'lardi (`applications/<id>/to-lead/`, 6-bosqich). Xususiy maktab uchun shunga o'xshash yo'l qo'shildi.

- **Endpoint:** `POST organizations/<id>/school/applications/<application_id>/to-admission/` (ruxsat — `admission.manage`: egasi, direktor, administrator).
  Marketplace arizasida faqat ota-ona ismi, telefoni va xabar bor, shuning uchun qabul xodimi **bola ma'lumotini** kiritadi: `year`, `level`, `first_name`, `last_name`,
  `birth_date` (majburiy), `middle_name`, `gender`, `guardian_name` (bo'sh bo'lsa arizadagi ism), `guardian_relation`.
  Ota-ona telefoni, xabar (`note`) arizadan olinadi, manba — `marketplace`.
- **Takrorlanmaydi:** bitta ariza — bitta qabul arizasi (`Admission.application`, bazada `OneToOne`); ikkinchi so'rov `200` va mavjud arizani qaytaradi.
  Qaytarib olingan yoki rad etilgan arizadan ochib bo'lmaydi (`409 application_closed`). Shu bola uchun ochiq ariza bo'lsa — `409 duplicate_admission` (marketplace arizasi o'zgarmaydi).
- **Holatlar sinxron:** qabul arizasi ochilganda marketplace arizasi `new → contacted`; qabul arizasi **rad etilsa** — marketplace arizasi `rejected`; **o'quvchi qilinsa** — `accepted`.
  Foydalanuvchi arizasini qaytarib olgan bo'lsa yoki ariza allaqachon yakuniy holatda bo'lsa, marketplace holati o'zgarmaydi va qabul jarayoni to'xtamaydi.
- Qabul arizalari ro'yxatida/tafsilotida `application` (ariza ID'si) ko'rinadi; filtr uchun `source=marketplace` ishlatiladi.
- **Parallel xavfsizlik:** tashkilot qatori va ariza qulflanadi — parallel so'rovlar bitta qabul arizasi yaratadi.
- **Cheklovlar:** qabul arizasi qayta ochilsa (rad etilgandan keyin `new`), marketplace arizasi `rejected` bo'lib qoladi (yakuniy holat); ariza egasiga (foydalanuvchiga) holat o'zgargani haqida alohida xabar yuborilmaydi;
  marketplace ariza ro'yxatida «qabul arizasi ochilgan» belgisi yo'q (arizaning o'zida `application` maydoni orqali topiladi).
- 