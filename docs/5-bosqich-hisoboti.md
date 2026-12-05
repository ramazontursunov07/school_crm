# 5-bosqich: Marketplace backend — hisobot (1–3-qadam)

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

## Hali yo'q (keyingi qadamlar)
- Arizani tashkilotga xabar (email/SMS/push) qilish 8-bosqichda; arizani CRM mijoziga aylantirish ham o'sha yerda.
- 4: moderatsiya va shikoyatlar (shundan keyin nashr moderatsiya orqali o'tadi). 5: pullik e'lonlar va reklama joylari. 6: statistika.
- 