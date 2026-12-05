# 5-bosqich: Marketplace backend — hisobot (1–2-qadam)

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

## Hali yo'q (keyingi qadamlar)
- 3: sharhlar, saqlanganlar, arizalar. 4: moderatsiya va shikoyatlar (shundan keyin nashr
  moderatsiya orqali o'tadi). 5: pullik e'lonlar va reklama joylari. 6: statistika.
- 