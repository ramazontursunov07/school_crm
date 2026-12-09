# 7-bosqich: Xususiy maktab CRM — hisobot (1-qadam)

Maktab CRM'i faqat `private_school` turidagi tashkilotlar uchun (`apps/school`, yo'llar `organizations/<id>/school/…`);
o'quv markazi uchun `403 not_private_school`, o'quv markazi CRM'i (`apps/crm`) maktabga `403 not_learning_center`.

## Reja (8 qadam)
1. **Akademik sozlamalar, o'quv yili, davrlar, sinf darajalari, sinflar** — shu hisobot
2. Fanlar, o'quv dasturi, o'qituvchi biriktirish
3. Maktabga qabul va o'quvchilarni sinfga joylash
4. Dars jadvali va xonalar
5. Elektron jurnal, davomat, baholash
6. Uy vazifalari va imtihonlar
7. Kontraktlar, o'qish to'lovlari, qarzdorlik
8. Xodimlar, ish haqi, hisobotlar

## 1-qadam: tuzilma

- **Akademik sozlamalar** (`school/settings/`, har maktabga bitta; birinchi so'rovda O'zbekiston andozasi bilan yaratiladi):
  davlat, baholash shkalasi (`five_point`, `ten_point`, `hundred_point`, `letter_us`), o'tish bali, davr turi (chorak/trimestr/semestr),
  maktab haftasi (5–7 kun), dars davomiyligi (15–180 daqiqa), valyuta. `PATCH` da `apply_preset: true` — tanlangan davlat andozasi
  (aniq berilgan qiymatlar andozadan ustun). Shkala o'zgarsa, o'tish bali shkalaga mos standartga tushadi va shkala oralig'ida tekshiriladi.
  `school/settings/presets/` — davlatlar va shkalalar ro'yxati (frontend tanlov uchun). Davlatlar: uz, ru, kz, tj, us, uk, other.
  Sozlamani faqat egasi va direktor o'zgartiradi; ko'rish — barcha xodimlar (hisobchi, o'qituvchi, administrator).
- **O'quv yili** (`school/years/`): nom (noyob), boshlanish/tugash (tugash keyin, ≤ 400 kun), yillar **kesishmaydi** (`year_overlap`).
  Birinchi yil avtomatik "joriy"; `POST …/set-current/` joriyni almashtiradi (bazada ham faqat bittasi — cheklov). Sinfi bor yil o'chirilmaydi.
- **Davrlar** (`school/years/<id>/terms/`, `school/terms/<id>/`): tartib raqami 1–6 (yil ichida noyob), sanalar yil ichida va bir-birini kesmaydi.
  `POST …/terms/generate/` — sozlamadagi davr turiga ko'ra yilni teng bo'laklarga bo'ladi (4 chorak / 3 trimestr / 2 semestr), bo'shliq va kesishmasiz.
  O'quv yili sanalarini davrlardan tashqariga chiqaradigan qilib o'zgartirib bo'lmaydi (`terms_outside_year`).
- **Sinf darajalari** (`school/levels/`): nom va tartib raqami (0–20), tashkilot ichida ikkalasi ham noyob; sinfi bor daraja o'chirilmaydi.
- **Sinflar** (`school/classes/`): o'quv yili + daraja + harf (masalan "5-sinf A"; katta-kichik harf farqsiz noyob), ixtiyoriy filial, sinf rahbari
  (faol xodim), sig'im (1–500), faollik. Filtrlar: `year`, `level`, `branch`, `current`, `active`.
- **Ruxsatlar:** boshqarish — egasi, direktor, administrator; ko'rish — hisobchi va o'qituvchi ham. Yozish obunani talab qiladi, o'qish doim ochiq.
- **Parallel xavfsizlik:** tuzilma o'zgarishlari tashkilot qatorini qulflab bajariladi; kesishuvchi yillar, takroriy sinf va "joriy yil" bo'yicha
  parallel testlar bor.
- Audit: `school_settings.updated`, `academic_year.*`, `term.*`, `terms.generated`, `grade_level.*`, `school_class.*`.
- **Cheklovlar:** yangi o'quv yiliga sinflarni ko'chirish (keyingi sinfga o'tkazish) 3-qadamda o'quvchilar bilan birga; davlat andozalari
  tavsiya xarakterida (rasmiy me'yorlar bilan maktab o'zi tekshiradi); bayram/ta'til kunlari kalendari jadval qadamida (4-qadam).
- Testlar: jami 839 ta, hammasi o'tdi; `makemigrations --check` va `spectacular --fail-on-warn` toza.
- 