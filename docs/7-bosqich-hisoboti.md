
# 7-bosqich: Xususiy maktab CRM — hisobot

Qadamlar: **1** o'quv yili, chorak/semestr, sinflar · 2 qabul va o'quvchilarni ro'yxatga olish · 3 fanlar, o'quv dasturi,
o'qituvchi biriktirish · 4 dars jadvali va xonalar · 5 elektron jurnal, davomat, baholash · 6 uy vazifalari va imtihonlar ·
7 kontraktlar, o'qish to'lovlari, qarzdorlik · 8 xodimlar, ish haqi, hisobotlar · 9 turli davlatlar uchun baholash sozlamalari.

## 1-qadam: o'quv yili, chorak/semestr, sinflar

Yangi ilova `apps/school`. Faqat **xususiy maktab** tashkilotlari uchun (o'quv markazi — `403 not_private_school`;
o'quv markazining CRM'i `apps/crm` da qoladi). Yozish uchun faol obuna/sinov kerak, ko'rish har doim ochiq.

- **O'quv yili** (`/organizations/<id>/school/years/`): nom (tashkilotda unikal, harf katta-kichikligi farq qilmaydi),
  boshlanish/tugash sanasi (60–400 kun). Yillar **kesishmaydi** (chegarada tegib turishi mumkin). Birinchi yil avtomatik
  "joriy"; joriyni almashtirish: `POST years/<id>/make-current/` (bir vaqtda faqat bittasi, bazada ham cheklangan).
  `is_current` ni PATCH bilan o'zgartirib bo'lmaydi. Yil o'chirilmaydi. Sanani o'zgartirganda choraklar yangi
  sanalardan tashqarida qolsa — `409 terms_outside_year`.
- **Chorak/semestr** (`years/<id>/terms/`, `terms/<id>/`): tartib raqami 1–6 (yil ichida unikal, o'zgarmaydi), nom, sanalar.
  Sanalar o'quv yili ichida bo'lishi, bir-biri bilan kesishmasligi va tartib raqamiga mos ketma-ketlikda bo'lishi shart
  (`409 term_overlap`). Chorak ham, semestr ham shu bitta modelda: maktab nomini o'zi qo'yadi ("1-chorak", "Fall").
- **Sinflar** (`classes/`, `classes/<id>/`): o'quv yili (keyin o'zgarmaydi), sinf raqami 0–12 (0 = tayyorlov), harf/bo'lim,
  filial (shu tashkilotniki, faol), sinf rahbari (tashkilot xodimi), sig'im 1–100. Bir yilda bir xil raqam+harf takrorlanmaydi
  (`409 class_exists`); sinf rahbari bir yilda faqat bitta **faol** sinfga rahbar (`409 homeroom_busy`).
  Sinf o'chirilmaydi — faolsizlantiriladi. Ro'yxat standart holda **joriy yil** sinflarini beradi
  (`?year=<id>`, `?year=all`, `?grade=`, `?active=1`).
- **Ruxsatlar** (`school.view` / `school.manage`): egasi, direktor, administrator boshqaradi; hisobchi va o'qituvchi faqat ko'radi.
- Hamma o'zgartirish tashkilot qatori qulfi ostida (parallel so'rovlar yillarni kesishtira olmaydi — parallel test bor) va
  tarixga yoziladi: `school.year_*`, `school.term_*`, `school.class_*`.

### Ma'lum cheklovlar
- Sinfga o'quvchilar biriktirish va sig'imni o'quvchilar soniga qarab tekshirish 2-qadamda.
- Joriy yil sanasi bo'yicha avtomatik almashmaydi: administrator `make-current` qiladi.
- 