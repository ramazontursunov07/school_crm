# 5-bosqich: Marketplace backend — hisobot (1–6-qadam)

## Bajarilgan: e'lonlar asosi
- Yangi ilova: `apps/marketplace`. Model `Listing`: tur (markaz, maktab, ustoz, kurs), sarlavha,
  avtomatik unikal `slug`, tavsif, hudud (14 ta viloyat/shahar ro'yxatidan), shahar, manzil,
  telefon, boshlang'ich narx, holat (`draft`, `published`, `archived`).
- Har bir e'lon **bitta tashkilotga** tegishli. Ustoz e'loni ham tashkilot ichida yaratiladi
  (tashkilotsiz yakka ustoz keyinroq alohida qaror bilan qo'shiladi).
- API (`/api/v1/organizations/<org_id>/listings/`):
  - `GET`, `POST` — ro'yxat (`?status=`) va yaratish
  - `<id>/` — `GET`, `PATCH`
  - `<id>/publish/`, `<id>/unpublish/`, `<id>/archive/` — holatni o'zgartirish
- Nashr uchun tavsif, telefon va hudud majburiy; nashr etilgan e'londan ularni o'chirib bo'lmaydi.
  Arxivlangan e'lonni tahrirlash va qayta nashr qilish mumkin emas. Tur yaratilgach o'zgarmaydi.
- Ruxsatlar: egasi, direktor, administrator boshqaradi; hisobchi va o'qituvchi faqat ko'radi.
  Boshqa tashkilot e'loniga murojaat `404`.
- E'lon CRM obunasiga bog'liq emas (obuna tugagan tashkilot ham e'lonini boshqara oladi).
- Har bir harakat audit jurnaliga yoziladi (`listing.created/updated/published/...`).
- Testlar: 12 ta yangi, jami 409 ta — hammasi o'tdi. API sxemasi ogohlantirishsiz.

## 2-qadam: ommaviy katalog
- Kirishsiz ochiq API (IP bo'yicha cheklangan, `public_catalog`):
  - `GET /api/v1/catalog/listings/` — faqat **nashr etilgan** va faol tashkilotning e'lonlari
  - `GET /api/v1/catalog/listings/<slug>/` — bitta e'lon
  - `GET /api/v1/catalog/options/` — filtr qiymatlari (turlar, hududlar, saralashlar)
- Filtrlar: `q` (sarlavha, tavsif, shahar, tashkilot nomi), `kind`, `region`, `city`,
  `price_min`, `price_max`; saralash `ordering` = `newest`, `oldest`, `price_asc`, `price_desc`.
  Noto'g'ri qiymat `400`. Qidiruvdagi `%` va `_` oddiy belgi sifatida qidiriladi.
- Ommaviy javobda tashkilot ID'si, yaratuvchi va holat yo'q; faqat tashkilot nomi ko'rinadi.
- Ro'yxat bitta so'rovda olinadi (N+1 yo'q), sahifalash 20 tadan.
- Testlar: jami 421 ta, hammasi o'tdi.

## 3-qadam: sharhlar (saqlanganlar va arizalar keyingi qismlarda)
- Model `Review`: baho 1–5, matn (ixtiyoriy, 2000 belgigacha), holat (`visible`, `hidden`).
  Bir foydalanuvchi bir e'longa **bitta** sharh qoldiradi: bazada cheklangan (`one_review_per_author_per_listing`),
  baho oralig'i ham bazada tekshiriladi.
- API:
  - `GET /api/v1/catalog/listings/<slug>/reviews/` — kirishsiz, faqat ko'rinadigan sharhlar (sahifalangan).
  - `GET/PUT/DELETE /api/v1/catalog/listings/<slug>/my-review/` — faqat kirgan foydalanuvchi.
    `PUT` sharh yo'q bo'lsa yaratadi (`201`), bor bo'lsa yangilaydi (`200`); takroriy bir xil so'rov hech narsani o'zgartirmaydi.
- Qoidalar: faqat nashr etilgan e'longa; **o'z tashkiloti** e'loniga sharh yozib bo'lmaydi (`own_listing`);
  moderator yashirgan sharhni muallif tahrirlay ham, o'chira ham olmaydi (`review_hidden`); yozish/o'chirish
  soatiga 30 ta (`review_write`).
- Ommaviy javobda faqat muallifning ismi (`first_name`, bo'lmasa «Foydalanuvchi»); login, email, telefon, ID chiqmaydi.
- Katalogda `rating_avg` (bir kasr) va `rating_count` bor; yashirilgan sharhlar hisobga olinmaydi. Qo'shimcha so'rov yo'q.
- Admin: sharh holatini (ko'rinadi/yashirilgan) o'zgartirish mumkin, matnni emas; qo'shish va o'chirish yopiq;
  o'zgarish `review.moderated` bilan jurnalga yoziladi. Yozish/yangilash/o'chirish ham jurnalga yoziladi.
- Foydalanuvchi o'chirilsa, sharh muallifsiz qoladi.
- Testlar: 21 ta yangi (`tests/marketplace/test_reviews.py`, `test_review_admin.py`).

## 3-qadam: saqlanganlar
- Model `SavedListing` (foydalanuvchi + e'lon). Bir e'lon bir foydalanuvchi uchun bir marta saqlanadi (bazada cheklangan).
- API (faqat kirgan foydalanuvchi):
  - `GET /api/v1/me/saved-listings/` — saqlaganlarim, oxirgi saqlanganlari birinchi, sahifalangan; e'lon ommaviy ko'rinishda
    (reyting va `saved_at` bilan).
  - `GET/PUT/DELETE /api/v1/catalog/listings/<slug>/save/` — holat, saqlash (`201`/`200`), olib tashlash (`204`). Takrorlash xavfsiz.
- Faqat nashr etilgan e'lonni saqlash mumkin. Keyin e'lon nashrdan olinsa yoki tashkilot faolsizlansa, u ro'yxatda
  ko'rinmaydi, lekin yozuv o'chmaydi va foydalanuvchi uni baribir olib tashlay oladi.
- Cheklov: bir foydalanuvchi ko'pi bilan 200 ta e'lon saqlaydi; yozish soatiga 120 ta (`saved_write`).
- Foydalanuvchi yoki e'lon o'chirilsa, saqlanganlik yozuvi ham o'chadi. Harakatlar audit jurnaliga yozilmaydi (shaxsiy,
  tashkilot uchun ahamiyatsiz).
- Testlar: 13 ta yangi (`tests/marketplace/test_saved.py`).

## 3-qadam: arizalar
- Model `Application`: e'lon, tashkilot (e'londan nusxalanadi), ariza egasi, ism, telefon, xabar, holat
  (`new`, `contacted`, `accepted`, `rejected`, `withdrawn`), kim va qachon ko'rib chiqqani.
- Foydalanuvchi (kirgan bo'lishi shart):
  - `POST /api/v1/catalog/listings/<slug>/applications/` — ariza yuborish (faqat nashr etilgan e'longa; soatiga 10 ta).
  - `GET /api/v1/me/applications/` (`?status=`) — o'z arizalarim.
  - `POST /api/v1/me/applications/<id>/withdraw/` — qaytarib olish (faqat yangi/bog'lanilgan; takrori zararsiz).
- Takroriy ariza: bir foydalanuvchining bir e'longa bir vaqtda bitta faol (yangi/bog'lanildi) arizasi bo'ladi (bazada ham
  cheklangan). Ikkinchisiga `409 application_exists` va tushunarli xabar qaytadi. Yakunlangan yoki qaytarilgandan keyin
  qayta yuborish mumkin.
- Tashkilot (`/api/v1/organizations/<org_id>/applications/`):
  - `GET` ro'yxat (`?status=`, `?listing=<id>`), `GET <id>/` — ism, telefon, xabarni ko'radi; ariza egasi akkaunti ko'rinmaydi.
  - `POST <id>/status/` — `contacted`, `accepted`, `rejected`. O'tishlar: yangi → bog'lanildi → qabul/rad; yangi → qabul/rad.
    Qabul, rad va qaytarilgan holat o'zgarmaydi (`409 invalid_transition`); bir xil holatni takrorlash zararsiz.
- Ruxsatlar: ko'rish va boshqarish — egasi, direktor, administrator. Hisobchi va o'qituvchida yo'q (`403`).
  Boshqa tashkilot arizasiga murojaat `404`. Arizalar CRM obunasiga bog'liq emas.
- O'z tashkilotining e'loniga ariza yuborib bo'lmaydi (`own_listing`).
- Audit: `application.created`, `application.status_changed`, `application.withdrawn`.
- Admin: faqat ko'rish.
- Testlar: 26 ta yangi (`tests/marketplace/test_applications.py`).

## 4-qadam: shikoyatlar va moderatsiya
- Model `Report`: e'lon **yoki** sharh haqida (aynan bittasi, bazada cheklangan), sabab (`spam`, `fraud`, `wrong_info`,
  `inappropriate`, `other`), tafsilot (500 belgigacha), holat (`open`, `action_taken`, `dismissed`), moderator izohi.
- Foydalanuvchi (kirgan bo'lishi shart; soatiga 20 ta):
  - `POST /api/v1/catalog/listings/<slug>/report/` — e'lon ustidan shikoyat (faqat nashr etilgan e'lon).
  - `POST /api/v1/catalog/listings/<slug>/reviews/<id>/report/` — sharh ustidan shikoyat (faqat ko'rinadigan sharh).
  - `GET /api/v1/me/reports/` — o'z shikoyatlarim va ularning holati (moderatorning ichki izohi ko'rinmaydi).
- Qoidalar: bir foydalanuvchi bir e'lon/sharh haqida bir vaqtda bitta ochiq shikoyat yuboradi (takrori `409 report_exists`,
  bazada ham cheklangan); o'z tashkiloti e'loni (`own_listing`) va o'z sharhi (`own_review`) ustidan shikoyat yozib bo'lmaydi.
  E'lon egasi o'z e'loniga yozilgan sharh ustidan shikoyat qila oladi.
- Moderator (Django admin, faqat `is_staff`): shikoyatda holatni «Chora ko'rildi» yoki «Asossiz» qiladi.
  - «Chora ko'rildi» (izoh majburiy): e'lon **bloklanadi** (`blocked`) yoki sharh **yashiriladi**; shu e'lon/sharh haqidagi
    boshqa ochiq shikoyatlar ham yopiladi.
  - «Asossiz»: faqat shu shikoyat yopiladi, e'longa tegilmaydi. Ko'rib chiqilgan shikoyat qayta o'zgarmaydi.
  - Bloklangan e'lonlarni «blokdan chiqarish» amali qoralamaga qaytaradi; egasi o'zi qayta nashr qiladi.
  - E'lon holatini admin to'g'ridan-to'g'ri tahrirlay olmaydi (faqat shikoyat orqali blok / blokdan chiqarish).
- Bloklangan e'lon katalogdan, saqlanganlardan va qidiruvdan yo'qoladi. Egasi uni ko'radi (`status: blocked` va
  `moderation_note` sababi bilan), lekin tahrirlay, nashr qila, nashrdan ola va arxivlay olmaydi (`409 listing_blocked`).
- Shikoyatchi shaxsi va tafsiloti e'lon egasiga hech qachon ko'rinmaydi.
- Audit: `report.created`, `report.resolved`, `listing.blocked`, `listing.unblocked`, `review.moderated`.
- Testlar: 37 ta yangi (`tests/marketplace/test_moderation.py`).

## 5-qadam: pullik e'lonlar va reklama joylari
**CRM obunasidan butunlay alohida:** o'z jadvallari (`AdPlacement`, `Promotion`, `PromotionInvoice`,
`PromotionPayment`), o'z hisob raqamlari (`ADS-...`), o'z webhook manzili va kalitlari. Reklama puli
`apps.billing` ga yozilmaydi va CRM obunasiga ta'sir qilmaydi (testlar bilan tekshirilgan). Tashkilot
CRM obunasi tugagan bo'lsa ham reklama buyurtma bera oladi.

- **Reklama joylari** (`AdPlacement`): kod, nom, joylar soni (bir vaqtda nechta e'lon), kunlik narx,
  eng ko'p kun. Faqat platforma administratori boshqaradi (Django admin). Ommaviy:
  `GET /api/v1/catalog/placements/` (narx va bo'sh o'rinlar), `GET /api/v1/catalog/placements/<kod>/listings/`
  (hozir shu joyda ko'rsatilayotgan e'lonlar; `?region=`, `?kind=`).
- **Buyurtma** (tashkilot, `/organizations/<id>/promotions/`): `POST {listing, placement, days}`,
  `GET` ro'yxat, `GET <id>/`, `POST <id>/cancel/`. Faqat **nashr etilgan** o'z e'loni; `days` 1..eng ko'p kun.
  Ruxsat: egasi va direktor buyurtma beradi; administrator va hisobchi ko'radi; o'qituvchiga yopiq.
  Soatiga 20 ta buyurtma.
- **Hisob-faktura:** buyurtma bilan birga ochiladi, summa = kunlik narx × kun (nusxa saqlanadi).
- **Joy band qilish:** to'lov kutilayotganda joy 24 soatga band. Joy qatori qulflanadi, shuning uchun
  oxirgi o'rin ikki kishiga sotilmaydi (parallel test bilan tekshirilgan). Bitta e'lon bitta joyda bir vaqtda
  bitta ochiq buyurtmaga ega (bazada ham cheklangan).
- **To'lov:** tashkilot API'si to'lovni qayd eta olmaydi. Faqat (1) administrator admin panelda qo'lda
  (`Promotion payments` → qo'shish) yoki (2) imzosi tekshirilgan webhook `POST /api/v1/marketplace/webhooks/<xizmat>/`
  (HMAC-SHA256, `X-Signature`, 5 daqiqalik oyna; kalitlar `.env` dagi `ADS_WEBHOOK_SECRETS=nom=kalit`).
  Summa/valyuta mos kelishi shart; takroriy tranzaksiya zararsiz; to'lov yozuvi o'zgarmas.
  CRM kalitlari (`BILLING_WEBHOOK_SECRETS`) bu manzilda ishlamaydi.
- **Faollashish:** to'lov kelgach buyurtma `active`, `ends_at = hozir + kun`. Muddat tugashi sanadan
  hisoblanadi (alohida vazifa shart emas); tugagach joy bo'shaydi va qayta buyurtma berish mumkin.
- **Katalog:** har e'londa `is_promoted`; `?ordering=promoted` reklama qilinganlarni tepaga chiqaradi.
  Bloklangan yoki nashrdan olingan e'lon reklama joyida ko'rinmaydi.
- **Kechikkan to'lov:** band qilish muddati o'tib, joy ham to'lgan bo'lsa, to'lov qayd etiladi, buyurtma
  `refund_required` holatiga o'tadi (pulni qo'lda qaytarish kerak).
- Audit: `promotion.created`, `promotion.cancelled`, `promotion.payment_recorded`.
- Testlar: 29 ta yangi, jami 547 ta, hammasi o'tdi; API sxemasi ogohlantirishsiz.

**Cheklovlar:** onlayn to'lov umumiy shartnoma (Payme/Click rasmiy protokoli emas, 4-bosqich hisobotiga qarang);
pulni qaytarish va reklama muddati tugash haqida bildirishnoma yo'q (8-bosqich); reklama kelajak sanaga
rejalashtirilmaydi (to'lovdan boshlanadi); e'lon bloklansa, to'langan reklama muddati o'z-o'zidan qaytarilmaydi.

## 6-qadam: e'lon statistikasi
- **Ko'rishlar:** ommaviy e'lon sahifasi (`GET /catalog/listings/<slug>/`) ochilganda sanaladi; ro'yxat
  va qidiruv sanalmaydi. Bir mehmon (IP + brauzer) bir e'lonni soatiga bir marta hisoblanadi, sahifani
  yangilash raqamni oshirmaydi. Bazada kuniga **bitta qator** (`ListingDailyStat`) va hisoblagich:
  jadval cheksiz o'smaydi, IP va boshqa shaxsiy ma'lumot saqlanmaydi (kesh kaliti uchun xeshlanadi).
  Statistika xatosi sahifa ochilishiga halal bermaydi.
- **Reklama natijasi:** e'lon reklama qilinayotgan paytdagi ko'rishlar `promoted_views` da alohida.
- **Tashkilot uchun API** (hammasi `?days=1..365`, standart 30; ruxsat: e'lonlarni ko'ra oladigan rollar):
  - `GET /organizations/<id>/listings/<id>/stats/` — jami (`views`, `promoted_views`, `saves`,
    `applications`, `reviews`) va kunma-kun qator (bo'sh kunlar 0 bilan).
  - `GET /organizations/<id>/listings/stats/` — barcha e'lonlar bo'yicha jami va har e'lon uchun yig'ma
    (ko'rishlar bo'yicha tartiblangan).
- Saqlashlar, arizalar va sharhlar mavjud jadvallardan sanaladi (shu davrda **yaratilganlar**; keyin
  bekor qilingani yoki qaytarib olingani hisobdan chiqarilmaydi, yashirilgan sharh sanalmaydi).
- Obunasi tugagan tashkilot va arxivlangan e'lon ham statistikani ko'radi. Boshqa tashkilot — `404`.
- Testlar: 14 ta yangi, jami 561 ta, hammasi o'tdi.
- **Cheklovlar:** soatlik takrorni filtrlash kesh orqali ishlaydi; hozir kesh jarayon xotirasida, shuning
  uchun bir nechta gunicorn jarayonida bir mehmon har jarayonda bir marta sanalishi mumkin (9-bosqichda umumiy
  kesh). Botlarni to'liq ajratib bo'lmaydi: bu taxminiy ko'rsatkich.

## Hali yo'q (keyingi qadamlar)
- Moderator uchun alohida ro'l va API (hozir faqat admin panel). Shikoyat haqida moderatorga bildirishnoma: 8-bosqich.
- Platforma administratori uchun umumiy statistika paneli.
- 

## Qo'shimcha tuzatishlar (kamchiliklar)

1. **Statistika sana chegaralari:** barcha hisoblar mahalliy vaqtda `[boshlanish 00:00, oxirgi kun+1 00:00)` oralig'ida; e'lon statistikasi va tashkilot yig'masi mos keladi.
2. **Ko'rishlarni takroriy hisoblash:** botlar va HEAD sanalmaydi; bir mehmon soatiga bir marta; bitta IP soatiga 60 tagacha; yozuv saqlanmasa mehmon "ko'rgan" bo'lib qolmaydi.
3. **Saqlanganlar limiti:** `save_listing()` foydalanuvchi qatorini qulflab, keyin sanaydi (parallel so'rovlar limitdan oshira olmaydi).
4. **Moderator:** platforma moderatori (tashkilotga bog'liq emas). Huquq: `marketplace.change_report` (admin paneldagi bilan bir xil). `python manage.py setup_moderators` "Moderator" guruhini yaratadi; foydalanuvchini admin paneldan shu guruhga qo'shing. API (`/api/v1/moderation/`): `reports/` (ro'yxat, `?status=open|action_taken|dismissed|all`, `?target=listing|review`), `reports/<id>/`, `reports/<id>/resolve/`, `listings/<id>/block/`, `listings/<id>/unblock/`, `reviews/<id>/hide/`. Hamma amal tarixga yoziladi.
5. 