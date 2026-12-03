# 4-bosqich hisoboti: tarif va obunalar

**Holati:** jarayonda (1-3-qadamlar tugadi). Qadamlar birin-ketin bajariladi.
**Sinov:** `python manage.py test` natijasi: **314 test, hammasi `OK`**.

## Qadamlar holati

| # | Band | Holati |
|---|---|---|
| 1 | CRM tariflarini yaratish | **Bajarildi** |
| 2 | 14 kunlik haqiqiy sinov tizimi | **Bajarildi** |
| 3 | Oylik va yillik obunalar | **Bajarildi** |
| 4 | Hisob-faktura va to'lovlarni qayd etish | Kutilmoqda |
| 5 | To'lov xizmatlari bilan xavfsiz ulanish | Kutilmoqda |
| 6 | Obunani uzaytirish, bekor qilish va cheklash | Kutilmoqda |
| 7 | CRM obunasi bilan pullik e'lon to'lovlarini alohida yuritish | Kutilmoqda |

## 1-qadam: CRM tariflarini yaratish

### Nima qilindi

- Yangi `apps/billing` app va `Plan` modeli.
- Tarif maydonlari: kod, nom, tavsif, kimlar uchun (barcha turlar / o'quv markazi /
  xususiy maktab), valyuta, oylik va yillik narx, cheklovlar (filial, xodim,
  o'quvchi), imkoniyatlar (feature flag), sotuvda / ochiq ro'yxatda belgilari, tartib.
- Qoidalar baza darajasida ham tekshiriladi: kamida bitta narx bo'lishi shart,
  narx manfiy bo'lmaydi (`CheckConstraint`). Qolganlari (valyuta formati,
  imkoniyatlar kalitlari) `save()` da `full_clean()` bilan.
- Admin: imkoniyatlar JSON o'rniga belgilash katakchalari; `code` yaratilgandan
  keyin o'zgarmaydi; tarifni o'chirib bo'lmaydi; har yaratish/o'zgartirish
  `AuditLog` ga yoziladi (`billing.plan_created`, `billing.plan_updated`).
- Ochiq API: `GET /billing/plans/` va `GET /billing/plans/<code>/`
  (kirishsiz, IP bo'yicha 120/daqiqa).
- `python manage.py seed_plans`: 3 ta namuna tarif (Start, Standart, Pro).

### Qarorlar

- **Narx tarifda, lekin obuna uni nusxalab saqlaydi.** Tarif narxi o'zgarsa,
  mavjud obunachilar va eski hisob-fakturalar o'zgarmasligi kerak. Buni
  3-4-qadamlarda obuna va hisob-faktura modeli ta'minlaydi.
- **Pul `Decimal(14, 2)`**, API'da satr sifatida (float xatolari bo'lmasin).
- **Cheklovlar hozircha faqat e'lon qilinadi.** Majburlash (limitdan oshganda
  rad etish) 6-qadamda.
- **`is_public` va `is_active` alohida:** ochiq bo'lmagan, lekin sotuvdagi tarif
  alohida kelishuv (individual narx) uchun ishlatiladi.

### Tekshiruv natijalari

| Buyruq | Natija |
|---|---|
| `python manage.py check` | Xato yo'q |
| `python manage.py makemigrations --check --dry-run` | `No changes detected` |
| `python manage.py test` | 212 test, `OK` (176 eskisi + 36 yangi) |
| `python manage.py spectacular --validate` | 0 xato, 3 ogohlantirish (3-bosqichdagi bilan bir xil) |

Yangi testlar (`tests/billing/`): model qoidalari va baza cheklovlari (15),
ochiq API (12), admin va `seed_plans` (9).

### Ma'lum cheklovlar

- Namuna tariflarning narxi va cheklovlari haqiqiy biznes qarori emas.

## 2-qadam: 14 kunlik haqiqiy sinov

### Nima qilindi

- `Subscription` modeli: tashkilot, tarif, holat (`trialing` / `expired`), sinov
  boshlanishi va tugashi, kim boshlagani. Pullik obuna 3-qadamda shu modelga qo'shiladi.
- `Plan.trial_days` (odatda 14, `0` = sinov yo'q): sinov muddati tarifda turadi.
- API: `GET /organizations/<id>/subscription/` va
  `POST /organizations/<id>/subscription/trial/` (faqat egasi boshlaydi).
- Rollar: `billing.view` (egasi, direktor, hisobchi) va `billing.manage` (faqat egasi).
- `python manage.py expire_trials`: muddati o'tgan sinovlarni bazada `expired` qiladi
  va tarixga yozadi (`billing.trial_expired`). Boshlash ham tarixga yoziladi
  (`billing.trial_started`).
- Adminda obunalar ro'yxati (faqat ko'rish).

### "Haqiqiy" sinov degani

- **Bir tashkilot, bir sinov.** Bu qoida bazaning o'zida cheklangan
  (`one_trial_per_organization`); sinov tugagach ham qayta boshlab bo'lmaydi.
- **Bitta foydalanuvchi ko'pi bilan 3 ta sinov** boshlay oladi: ko'p tashkilot
  ochib, sinovni qayta-qayta olishga qarshi.
- **Muddatni mijoz belgilamaydi:** tugash vaqti serverda tarifdagi `trial_days` dan hisoblanadi.
- **Tugash vaqt bo'yicha aniqlanadi.** `expire_trials` kechiksa ham, muddatdan keyin
  javobda darhol `expired` chiqadi (holat bazaga keyinroq yoziladi).
- **Parallel so'rovlar:** tashkilot qatori qulflanadi va bazadagi cheklov ikkinchi
  sinovni baribir o'tkazmaydi.

### Qarorlar

- **Sinov tanlangan tarifga beriladi** (tarifning haqiqiy imkoniyat va cheklovlari bilan).
  Alohida "sinov tarifi" yaratilmadi.
- **Sinovni faqat egasi boshlaydi:** bu pul masalasiga olib boruvchi harakat.
- **Foydalanuvchi o'chirilsa**, uning boshlagan sinovlari hisobi bo'shaydi
  (`trial_started_by` bo'sh qoladi); tashkilot bo'yicha cheklov saqlanadi.
- **3 ta sinov chegarasi** va **14 kun** biznes qarori emas, namuna qiymatlar.

### Tekshiruv natijalari

| Buyruq | Natija |
|---|---|
| `python manage.py check` | Xato yo'q |
| `python manage.py makemigrations --check --dry-run` | `No changes detected` |
| `python manage.py test` | 261 test, `OK` (212 eskisi + 49 yangi) |
| `python manage.py spectacular --validate` | 0 xato, 3 ogohlantirish (avvalgi bilan bir xil) |

Yangi testlar: obuna modeli va baza cheklovlari (10), sinov API (23: boshlash,
tarif tekshiruvi, foydalanuvchi chegarasi, holat, ruxsatlar va izolyatsiya),
muddat tugashi va `expire_trials` (7), `trial_days` (4), billing rollari (3),
admin (2).

### Ma'lum cheklovlar

- Sinov hozircha **hech narsani cheklamaydi**: tarif limitlari va imkoniyatlari
  majburlanmaydi (6-qadam). Sinov tugagach ham tashkilot ishlashda davom etadi.
- Sinovni uzaytirish va bekor qilish yo'q (6-qadam).
- Sinov tugashi haqida email/SMS yuborilmaydi (8-bosqich).
- `expire_trials` jadvalga qo'yilmagan: hozircha qo'lda (9-bosqichda fon vazifasi).

## 3-qadam: oylik va yillik obunalar

### Nima qilindi

- `Subscription` endi pullik obunani ham ko'taradi. Har bir qator alohida "shartnoma":
  sinov yoki pullik. Yangi holatlar: `pending` (to'lov kutilmoqda), `active` (faol),
  `converted` (sinov pullik obunaga o'tgan). Qatorlar o'chirilmaydi, tarix bo'lib qoladi.
- Yangi maydonlar: to'lov davri (`monthly` / `yearly`), kelishilgan narx va valyuta,
  faollashgan vaqt, joriy davr boshi va oxiri.
- `POST /organizations/<id>/subscription/checkout/`: tarif va davrni tanlash (faqat egasi).
- `services.activate_subscription`: obunani faollashtiradi, davrni boshlaydi, sinov
  qatorini `converted` qiladi. To'lov tasdiqlanganda chaqiriladi (4-qadamda ulanadi).
- `GET .../subscription/` ga `pending_checkout` qo'shildi.
- Tarixga yoziladi: `billing.checkout_created`, `billing.checkout_updated`,
  `billing.subscription_activated`.

### Qarorlar

- **Obunani foydalanuvchi faollashtira olmaydi.** Tanlash faqat `pending` yaratadi;
  faollashtirish ichki servis, API yo'q. Shu sababli to'lovsiz pullik obuna olib bo'lmaydi.
  Istisno: narxi 0 bo'lgan tarif darhol faollashadi (to'lov kerak emas).
- **Narx nusxalanadi.** Tarif narxi keyin o'zgarsa, mavjud obuna va to'lov kutayotgan
  tanlov o'zgarmaydi.
- **Kalendar oy/yil.** 30/365 kun emas: 31-yanvardan bir oy keyin 28-fevral (kabisa yilda 29).
- **Faollashtirish takrorlansa zararsiz.** To'lov xabari ikki marta kelsa, davr ikki
  marta boshlanmaydi va tarixga bir marta yoziladi.
- **To'langan vaqt jimgina yo'qolmaydi.** Hali tugamagan faol obuna ustiga yangisini
  faollashtirish rad etiladi (`ValueError`).
- **To'lov kutayotgan tanlov sinovga to'sqinlik qilmaydi**, lekin to'lagan (yoki to'lab
  bo'lgan) tashkilot sinov boshlay olmaydi (`subscription_active`, `trial_not_available`).
- **Baza cheklovlari:** tashkilotda bitta ochiq (sinov yoki faol) obuna va ko'pi bilan
  bitta to'lov kutayotgan tanlov; qator yo sinov, yo pullik; pullik qatorda narx va valyuta
  majburiy; faol obunada davr majburiy.

### Tekshiruv natijalari

| Buyruq | Natija |
|---|---|
| `python manage.py check` | Xato yo'q |
| `python manage.py makemigrations --check --dry-run` | `No changes detected` |
| `python manage.py test` | 314 test, `OK` (261 eskisi + 53 yangi) |
| `python manage.py spectacular --validate` | 0 xato, 3 ogohlantirish (avvalgi bilan bir xil) |

Yangi testlar: davr hisobi va baza cheklovlari (19), tanlash API'si (24: narx nusxasi,
almashtirish, bepul tarif, holatlar to'qnashuvi, ruxsatlar, izolyatsiya),
faollashtirish servisi (10). Eski bitta test (bir vaqtda bitta ochiq obuna) yangi
cheklovga moslab yangilandi.

### Ma'lum cheklovlar

- **To'lov hali yo'q:** pullik obuna hozircha faollashmaydi (faqat bepul tarif). Hisob-faktura
  va to'lovni qayd etish 4-qadamda, to'lov tizimi 5-qadamda.
- Obunani uzaytirish (yangi davr), bekor qilish va tarifni almashtirish yo'q (6-qadam).
- `expire_trials` faqat sinovlarni yopadi. Davri tugagan pullik qator bazada `active`
  bo'lib qolaveradi, javobda esa vaqt bo'yicha `expired` ko'rinadi. Bazani yangilash va
  imtiyozli muddat 6-qadamda.
- To'lov kutayotgan tanlovning amal qilish muddati yo'q (hisob-faktura bilan 4-qadamda).
- 
## 4–7-qadamlar: hisob-faktura, to'lov, cheklash (yakuniy qism)

**Sinov:** `python manage.py test` — **397 test, hammasi `OK`** (365 eskisi + 32 yangi).
`makemigrations --check` — o'zgarish yo'q; `spectacular --validate --fail-on-warn` — 0 xato, 0 ogohlantirish.

### 4-qadam: hisob-faktura va to'lovni qayd etish
- `SubscriptionInvoice`: to'lov kutayotgan tanlovdan ochiladi; summa **tanlovdan** olinadi
  (mijozdan emas); tarif keyin o'zgarsa ham hisob o'zgarmaydi. Tashkilotda bitta ochiq hisob
  (bazada cheklov). Takroriy so'rov o'sha hisobni qaytaradi. Tanlov o'zgarsa, eski hisob bekor.
- `SubscriptionPayment`: faqat qo'shiladi (o'zgartirib/o'chirib bo'lmaydi). **Bitta tranzaksiya
  ikki marta yozilmaydi** (`provider + external_id` bazada noyob) va ikki marta uzaytirmaydi
  (parallel 4 ta so'rov bilan sinalgan).
- To'lovni **tashkilot API'si qayd eta olmaydi**. Faqat platforma administratori (admin panel,
  qo'lda tasdiqlash) yoki imzosi tekshirilgan to'lov xizmati xabari.
- API: `/organizations/<id>/invoices/` (GET, POST), `.../invoices/<id>/`, `.../invoices/<id>/void/`,
  `.../payments/` (GET).

### 5-qadam: to'lov xizmatlari bilan xavfsiz ulanish
- `POST /billing/webhooks/<xizmat>/`: HMAC-SHA256 imzo (`X-Signature`), 5 daqiqalik vaqt oynasi,
  summa/valyuta/hisob tekshiruvi, takroriy xabarga zararsiz `200`. Kalitlar faqat `.env` da:
  `BILLING_WEBHOOK_SECRETS=nom=kalit,...`. Sozlanmagan xizmat — `404`.
- **Cheklov:** bu **umumiy shartnoma**, Payme/Click rasmiy protokoli EMAS. Haqiqiy xizmatga ulash
  uchun merchant akkaunt, test kalitlari va xizmatning rasmiy hujjati kerak; shunda faqat
  `apps/billing/providers.py` (xabar tuzilishi va imzo) moslanadi, qolgan qism o'zgarmaydi.

### 6-qadam: uzaytirish, bekor qilish, cheklash
- **Cheklash:** faol sinov yoki to'langan davr bo'lmasa, tashkilot faqat ko'rish rejimida (`403`,
  `subscription_inactive`). O'qish, tarif tanlash, hisob/to'lov va xodimning kirishini yopish
  (`is_active=false`, taklifni bekor qilish) ochiq qoladi.
- **Imtiyozli muddat:** pullik obunaga 3 kun (sinovga va bekor qilinganga yo'q).
- **Uzaytirish** (`subscription/renew/`): yangi davr eskisi tugagan joydan boshlanadi, bepul kun
  qo'shilmaydi. To'langan davrda tarifni almashtirib bo'lmaydi (`plan_change_blocked`).
- **Bekor qilish/tiklash** (`subscription/cancel/`, `resume/`): davr oxirigacha ishlaydi.
- **Admin:** obunani cheklash/olib tashlash, 7/30 kunga bepul uzaytirish (tarixga yoziladi).
  To'lov cheklovni olib tashlamaydi.
- **Limitlar majburlanadi:** filial va xodim soni (kutilayotgan takliflar ham hisobga olinadi;
  parallel so'rovlar qulf bilan cheklanadi). O'quvchi limiti — o'quvchilar paydo bo'lgan 6-bosqichda.
- Admin login (`/admin/login/`) urinishlari cheklandi (IP bo'yicha 10/daqiqa, login bo'yicha 20/soat).

### 7-qadam: CRM va e'lon to'lovlarini ajratish
- CRM to'lovlari alohida jadvallarda (`SubscriptionInvoice`, `SubscriptionPayment`). Marketplace
  e'lonlari 5-bosqichda **o'zining** hisob/to'lov jadvallari bilan qo'shiladi va CRM obunasiga
  ta'sir qilmaydi. Hozircha e'lon to'lovi yo'q, shuning uchun bu qism faqat tuzilma sifatida tayyor.

### Ma'lum cheklovlar
- Throttle hisobi hozircha jarayon xotirasida (9-bosqichda umumiy kesh).
- Eski tashkilotlarga sinov avtomatik berilmaydi: ular obuna tanlamaguncha faqat ko'rish rejimida.
  Yangi tashkilot ham tarif tanlab sinovni boshlaydi.
- `expire_trials` `expired` qilib qo'ygan sinovni admin uzaytira olmaydi.
- To'lovdan keyin hisob bekor bo'lgan (juda kam) holat qo'lda hal qilinadi.
- Pullik obuna uchun kutish ichida to'lov kelib, obuna cheklangan bo'lsa: davr uzayadi, cheklov qoladi.
- 