# 10-bosqich hisoboti: kamchiliklarni bartaraf etish (texnik topshiriq bo'yicha)

Manba: texnik topshiriq «Kamchiliklar va ularni bartaraf etish». Har qadam avval kod auditi, so'ng tuzatish va testlar.

## 1-qadam: filial izolyatsiyasi (o'quv markazi CRM)

### Audit natijasi
- **Tashkilotlar orasida:** tashkilotga oid 197 ta endpointning hammasi `OrganizationScopedMixin` va bo'sh bo'lmagan `permission_map` ishlatadi (skript bilan tekshirildi). Boshqa tashkilot foydalanuvchisi hech bir endpointga kira olmaydi: yangi test barcha marshrutlarni 5 usul bilan sinaydi (500+ so'rov, hammasi 404/405).
- **Filiallar orasida (haqiqiy kamchilik topildi):** `membership.branch` faqat hisobotlarda majburlangan edi. O'quvchilar, guruhlar, mijozlar, xonalar, dars jadvali, to'lovlar, xarajatlar, qarzdorlar, ish haqi ro'yxatlarida `branch` oddiy ixtiyoriy filtr edi. Filialga biriktirilgan admin boshqa filial o'quvchisini ko'ra, **o'zgartira** olar, B filialda yozuv yarata olar edi (so'rov bilan isbotlandi).

### Qoida
Filialga biriktirilgan (`membership.branch`) va egasi/direktor **bo'lmagan** xodim faqat o'z filiali ma'lumotini ko'radi va o'zgartiradi. Biriktirilmagan xodim, egasi va direktor butun tashkilot bilan ishlaydi (avvalgidek; hisobotlardagi qoidaga mos).
- Boshqa filial obyekti: `404` (mavjudligi ham sirli). Boshqa filialga yozish yoki ko'chirish: `403 branch_forbidden`. Yaratishda filial ko'rsatilmasa, xodimning o'z filiali qo'yiladi.
- `OrganizationScopedMixin` ga: `forced_branch_id`, `branch_scope(qs, yo'l)`, `enforce_branch(data, current)`, `branch_staff_ids()`, `staff_scope()`, `check_staff()`.

### Nimalar cheklandi
| Qism | Qanday |
|---|---|
| O'quvchilar, mijozlar, guruhlar, xonalar | to'g'ridan-to'g'ri `branch` bo'yicha; yaratish/tahrirlashda `enforce_branch` |
| Ota-onalar | o'z filiali o'quvchisiga bog'langan yoki hali hech kimga bog'lanmagan |
| Qabul (enrollment), o'quvchi guruhlari | o'quvchi ham, guruh ham o'z filialida bo'lishi shart |
| Dars jadvali, darslar, davomat, baholar, uy vazifalari, materiallar | guruhning filiali bo'yicha (`group__branch_id`) |
| To'lovlar, to'lovni bekor qilish, qarzdorlar, balans, moliya xulosasi, CSV eksport | guruh filiali bo'yicha; to'lov uchun o'quvchi va guruh o'z filialida bo'lishi shart |
| Xarajatlar | `branch` bo'yicha |
| Ish haqi (sxema, qaydnoma, to'lov, qoldiq, hisoblash) | faqat o'z filialiga biriktirilgan xodimlar bo'yicha |

### Testlar
`tests/crm/test_branch_isolation.py` (18 ta): ro'yxatlar, boshqa filial obyektlari `404`, o'zgartirib bo'lmasligi, qabul va to'lovlar, yozish qoidalari, moliya/ish haqi, chegarasiz rollar (biriktirilmagan admin, direktor, egasi), barcha marshrutlar uchun begona tashkilot sinovi, boshqa tashkilot obyekt ID'lari. Jami testlar: 1145, hammasi o'tdi; `makemigrations --check` va `spectacular --fail-on-warn` toza (model o'zgarmadi, migratsiya yo'q).

### Cheklovlar va qolgan ishlar
- **Maktab moduli (`apps/school`) hali bu qoidaga o'tkazilmagan** (sinflar, o'quvchilar, jadval, jurnal, shartnoma/to'lov, xodimlar). Keyingi qadam.
- Filiali bo'sh (NULL) yozuvlar (masalan filialsiz o'quvchi) filialga biriktirilgan xodimga ko'rinmaydi; ularni faqat egasi/direktor/biriktirilmagan xodim ko'radi.
- Kurslar va ota-ona yozuvlarining o'zi tashkilot darajasida (filialga bog'lanmagan).
- Tashkilot a'zolari ro'yxati, takliflar va audit jurnali hali filial bo'yicha cheklanmagan (ularga ruxsat rollar orqali berilgan).
- «Filiallar orasida o'quvchi/xodimni o'tkazish» uchun alohida nazorat qilinadigan amal hali yo'q: hozir filialni faqat egasi/direktor/biriktirilmagan xodim `PATCH` bilan o'zgartira oladi. Alohida o'tkazish amali (sabab va audit bilan) keyingi qadamda.
- Haqiqiy foydalanuvchilar bilan qo'lda sinov o'tkazilmadi; tekshiruv avtomatik testlar bilan.

## 2-qadam: filial izolyatsiyasi, maktab moduli (1-qism)

1-qadamdagi qoida (`OrganizationScopedMixin`: `branch_scope`, `enforce_branch`) endi maktabga ham qo'llandi. Maktab moduli katta bo'lgani uchun u ikki qismga bo'lindi; bu **1-qism**.

### Qoida (CRM bilan bir xil)
Filialga biriktirilgan va egasi/direktor **bo'lmagan** xodim faqat o'z filiali ma'lumotini ko'radi va o'zgartiradi. Boshqa filial obyekti: `404`. Boshqa filialga yozish, ko'chirish yoki bog'lash: `403 branch_forbidden`. Yaratishda filial ko'rsatilmasa, o'z filiali qo'yiladi. Biriktirilmagan xodim, egasi va direktor butun tashkilot bilan ishlaydi.
Maktabda filial faqat 3 modelda bor (`SchoolClass`, `SchoolStudent`, `Classroom`), qolganlari ular orqali bog'lanadi.

### Bu qismda cheklangan
| Qism | Qanday |
|---|---|
| Sinflar (ro'yxat, tafsilot, o'zgartirish, o'chirish, reja) | `branch` bo'yicha; yaratish/tahrirlashda `enforce_branch` |
| O'qituvchi biriktirish (sinfga, ro'yxat, tafsilot), o'qituvchi yuklamasi | sinf filiali bo'yicha (`school_class__branch_id`) |
| O'quvchilar (ro'yxat, tafsilot, ota-onalar, sinflar tarixi, sinf o'quvchilari) | `branch` bo'yicha; yaratish/tahrirlashda `enforce_branch` |
| Sinfga joylash, o'tkazish, qabul arizasini sinfga yozish | sinf o'z filialida bo'lishi shart, aks holda `403 branch_forbidden` |
| Xonalar | `branch` bo'yicha |
| Dars jadvali (ro'yxat, tafsilot, hafta, sana oralig'i, qoplanish) | sinf filiali bo'yicha; jadvalga qo'yishda sinf va xona o'z filialida bo'lishi shart (filialsiz xona ruxsat etiladi) |

`schedule_range` va `coverage` xizmatlariga ixtiyoriy `branch_id` parametri qo'shildi (berilmasa xulq o'zgarmaydi).
O'qituvchi to'qnashuvi tekshiruvi **filiallar bo'yicha cheklanmaydi**: bir o'qituvchi ikki filialda bir vaqtda dars bera olmaydi, filial xodimi ham shu to'qnashuvni oladi (xato bergan holda boshqa filial ma'lumotini ko'rsatmaydi).

### Testlar
`tests/school/test_branch_isolation.py`: ro'yxatlar faqat o'z filialini ko'rsatadi, boshqa filial obyektlari `404`, o'zgartirib/o'chirib bo'lmaydi, boshqa filialga yaratish/ko'chirish/joylash `403`, jadval va xonaga bog'lash qoidalari, chegarasiz rollar (egasi, direktor, biriktirilmagan admin) hammasini ko'radi, filialsiz yozuvlar filial xodimiga ko'rinmaydi, o'qituvchi to'qnashuvi filiallar bo'yicha saqlanadi.
**Bu testlar sandboxda ishga tushirilmadi** (Django o'rnatilmagan): o'zingizda `python manage.py test tests.school.test_branch_isolation`, so'ng butun to'plamni ishga tushiring.

### Bu qismda ataylab cheklanmagan
- **Tashkilot darajasidagi sozlamalar:** o'quv yillari, davrlar, sinf darajalari, fanlar, o'quv dasturi, qo'ng'iroqlar, bayramlar, maktab sozlamalari (bularni filial emas, tashkilot belgilaydi).
- **Qabul arizalari (`Admission`):** modelda filial yo'q (hali o'quvchi emas), tashkilot darajasida qoladi; filial xodimi uni faqat o'z filiali sinfiga yoza oladi.
- Filialsiz (NULL) sinf, o'quvchi va xonalar filialga biriktirilgan xodimga ko'rinmaydi.
- O'qituvchi yuklamasi filial xodimiga faqat o'z filiali sinflari bo'yicha ko'rinadi (boshqa filialdagi darslar hisobga olinmaydi).

### Keyingi
Uy vazifalari va imtihonlar, shartnoma va o'qish to'lovlari, qarzdorlar, xodimlar/ish haqi, hisobotlar, ota-ona/o'quvchi portali (3-qism). Shundan keyin filiallar orasida o'quvchini alohida nazorat qilinadigan amal bilan o'tkazish (sabab va audit bilan).

## 2-qadam, 2-qism: maktab jurnali

Qoida avvalgidek (`branch_scope`, `check_class_branch`, `check_branch_object`). Jurnal view'lari uchun `JournalMixin` (apps/school/journal_views.py) qo'shildi.

| Qism | Qanday |
|---|---|
| Darslar (ro'yxat, tafsilot, o'zgartirish, o'chirish) | sinf filiali bo'yicha (`school_class__branch_id`); boshqa filial darsi `404` |
| Qo'shimcha dars yaratish | biriktirilgan sinf o'z filialida bo'lishi shart, aks holda `403 branch_forbidden` |
| Jadvaldan darslar yaratish (`lessons/generate`) | filial xodimi uchun faqat o'z filiali sinflari; boshqa filial sinfi `404`. Egasi/direktor/biriktirilmagan xodim uchun hamma sinflar |
| Davomat (belgilash, ro'yxat, sinf xulosasi) | dars/sinf filiali bo'yicha |
| Baholar (ro'yxat, tafsilot, o'zgartirish, o'chirish) | biriktirish sinfi filiali bo'yicha |
| Baho qo'yish | sinf ham, o'quvchi ham o'z filialida bo'lishi shart (`403 branch_forbidden`) |
| Fan jurnali, o'quvchi hisoboti | biriktirish/o'quvchi filiali bo'yicha, boshqasi `404` |

`journal.generate_lessons` ga ixtiyoriy `branch_id` parametri qo'shildi (berilmasa xulq o'zgarmaydi).

### Testlar
`tests/school/test_branch_journal.py` (9 ta): ro'yxatlar, boshqa filial obyektlari `404`, o'zgartirib/o'chirib/belgilab bo'lmasligi, baho va qo'shimcha dars qoidalari, generatsiya, chegarasiz rollar. **Sandboxda ishga tushirilmadi**: o'zingizda `python manage.py test tests.school.test_branch_journal`, so'ng butun to'plam.

## 2-qadam, 3-qism: uy vazifalari va imtihonlar

`HomeworkMixin` (apps/school/homework_views.py) orqali xuddi shu qoida.

| Qism | Qanday |
|---|---|
| Uy vazifalari (ro'yxat, tafsilot, o'zgartirish, o'chirish, natijalar) | sinf filiali bo'yicha (`school_class__branch_id`); boshqa filial `404` |
| Uy vazifasi yaratish | biriktirilgan sinf o'z filialida bo'lishi shart (`403 branch_forbidden`) |
| Imtihonlar (ro'yxat, tafsilot, o'zgartirish, o'chirish, natijalar) | sinf filiali bo'yicha; boshqa filial `404` |
| Imtihon yaratish/o'zgartirish | sinf o'z filialida; ko'rsatilgan xona o'z filialida (filialsiz xona ruxsat etiladi) |
| O'quvchining uy vazifalari | o'quvchi filiali bo'yicha, boshqasi `404` |

### Testlar
`tests/school/test_branch_homework.py` (7 ta). **Sandboxda ishga tushirilmadi**: `python manage.py test tests.school.test_branch_homework`, so'ng butun to'plam.

### Qolgan ishlar (4-qism)
Shartnoma, o'qish to'lovlari va qarzdorlar; xodimlar va ish haqi; hisobotlar; o'quvchi/ota-ona portali (u xodim emas, alohida ko'riladi).

## 2-qadam, 4-qism: shartnoma, to'lov, qarzdorlar, xodimlar, hisobotlar (maktab)

Maktab modulidagi filial izolyatsiyasi shu qism bilan yakunlandi. **Bu qism avval kamchilikni test bilan isbotlab, keyin tuzatildi:** yangi testlarning 13 tasidan 10 tasi tuzatishdan oldin muvaffaqiyatsiz edi
(filialga biriktirilgan xodim boshqa filial shartnomalari, to'lovlari, qarzdorlari, xodimlari va yuklamasini ko'ra hamda o'zgartira olardi).

| Qism | Qanday |
|---|---|
| Shartnomalar (ro'yxat, tafsilot, o'zgartirish, tugatish, hisob-kitob) | o'quvchi filiali bo'yicha (`student__branch_id`); boshqa filial `404` |
| To'lovlar (ro'yxat, tafsilot, bekor qilish, CSV eksport) | o'quvchi filiali bo'yicha; `?student=`, `?contract=` kabi begona ID filtrlari natija bermaydi |
| Shartnoma tuzish / to'lov qabul qilish | o'quvchi / shartnoma o'z filialida bo'lishi shart, aks holda `403 branch_forbidden` (filialsiz o'quvchi ham) |
| Qarzdorlar, CSV eksport, moliya xulosasi | faqat o'z filiali o'quvchilari (`tuition.debtors/summary` ga `branch_id`); bekor qilingan to'lovlar jami ham shunday |
| Xodimlar (ro'yxat, karta, profil, bog'liqliklar) | faqat o'z filialiga biriktirilgan a'zolar; boshqasi `404`; yuklama va sinf rahbarligi faqat o'z filiali sinflari bo'yicha |
| Hisobotlar | filial majburiyati endi `OrganizationScopedMixin.forced_branch_id` dan olinadi (avval view ichida alohida nusxa edi) |
| Ish haqi va xarajatlar (`school/salary`, `school/expenses`) | o'quv markazidagi 1-qadam qoidasi (`staff_scope`, xarajat filiali) shu view'larni ishlatgani uchun avtomatik amal qiladi |

Egasi, direktor va filialga biriktirilmagan xodim — avvalgidek butun tashkilot bilan (testlar bilan tasdiqlangan).

### Testlar
`tests/school/test_branch_finance.py` (13 ta): ro'yxatlar, begona ID filtrlari, boshqa filial obyektlari `404`, o'zgartirish/bekor qilish/tugatish mumkin emasligi, boshqa filialga yaratish `403`,
filialsiz o'quvchi yashirinligi, moliya xulosasi va CSV faqat o'z filialini ko'rsatishi, xodim ro'yxati/yuklamasi/bog'liqliklari, hisobotlar, chegarasiz rollar.
Jami testlar: 1186, hammasi o'tdi (sandboxda ishga tushirilgan); `makemigrations --check`, `spectacular --fail-on-warn`, ruff toza. Model o'zgarmadi, migratsiya yo'q.

### Qolgan ishlar
- **Filiallar orasida o'quvchi/xodimni o'tkazish** uchun alohida nazorat qilinadigan amal (sabab, tarix va audit bilan) hali yo'q — keyingi qadam. Hozir filialni faqat egasi/direktor/biriktirilmagan xodim `PATCH` bilan o'zgartira oladi.
- O'quvchi/ota-ona portali (`portal_views`) xodim emas, o'z farzandlari bilan ishlaydi; alohida ko'riladi.
- Shartnoma raqamlari tashkilot va yil bo'yicha ketma-ket: filial xodimi o'z raqamlarida bo'shliq ko'rishi mumkin (boshqa filial shartnomalari soni haqida taxminiy ma'lumot). Raqamni filial bo'yicha yuritish alohida qaror talab qiladi.
- O'qish haqi stavkalari (`fees`), o'quv dasturi va boshqa tashkilot sozlamalari filialga bog'lanmagan (ataylab; 2-qadam hisobotiga qarang).
- Tashkilot a'zolari ro'yxati, takliflar va audit jurnali filial bo'yicha cheklanmagan (1-qadam hisobotidagi qoldiq).
- 