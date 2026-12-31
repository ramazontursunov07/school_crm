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

## 3-qadam: filiallar orasida o'tkazish (o'quvchi va xodim)

### Muammo
Filialni faqat oddiy `PATCH` bilan o'zgartirish mumkin edi: sabab, tarix va audit yo'q, faol guruh/sinfi boshqa filialda qolib ketishi mumkin edi.

### Nima qilindi
| Qism | Qanday |
|---|---|
| Huquq | yangi `branch.transfer`: faqat `owner` va `director` (admin, hisobchi, o'qituvchi, filialga biriktirilgan xodim — `403`) |
| Model | `BranchTransfer` (`apps/organizations`, migratsiya `0002`): tur, obyekt ID va nomi (nusxa), qaysi filialdan/qaysi filialga, sabab, kim bajargan, vaqt. **Faqat qo'shiladi**: o'zgartirish/o'chirish `ValueError` (audit jurnali kabi) |
| Servis | `apps/organizations/transfers.py::transfer_branch`: bitta tranzaksiya, maqsad filial va obyekt qatori qulflanadi, audit (`student.branch_transferred`, `school_student.branch_transferred`, `member.branch_transferred`) |
| Endpointlar | `POST students/<id>/transfer-branch/`, `POST school/students/<id>/transfer-branch/`, `POST members/<id>/transfer-branch/`, `GET branch-transfers/` (`?kind=&target=&branch=`) |

### Qoidalar
- `to_branch` shu tashkilotning **faol** filiali bo'lishi shart (aks holda `400`); `reason` majburiy, ≤ 300 belgi (`400`).
- Obyekt allaqachon shu filialda: `409 same_branch`.
- O'quvchi: faol guruhi (maktabda faol sinfi) **boshqa** filialda bo'lsa `409 has_active_enrollments` / `409 has_active_class`; avval guruhdan chiqariladi (chiqish tarixi, davomat va to'lovlar saqlanadi). Filialsiz guruh/sinf to'sqinlik qilmaydi.
- Xodim: o'zi bilan teng yoki yuqori rolli xodimni o'tkazib bo'lmaydi (`403 role_forbidden`); filialsiz xodimni filialga biriktirish mumkin. Boshqa tashkilot obyekti/filiali: `404`/`400`.

### Testlar
`tests/crm/test_branch_transfer.py` (11), `tests/organizations/test_branch_transfer.py` (7), `tests/school/test_branch_transfer.py` (4).
**Sandboxda ishga tushirilmadi** (Django o'rnatilmagan, tarmoq yopiq): o'zingizda
`python manage.py test tests.crm.test_branch_transfer tests.organizations.test_branch_transfer tests.school.test_branch_transfer`,
so'ng `python manage.py makemigrations --check` (migratsiya qo'lda yozilgan: `No changes detected` chiqishi kerak), `spectacular --fail-on-warn` va butun to'plam.

### Qolgan ishlar
- Eski `PATCH` bilan filialni o'zgartirish (egasi/direktor uchun) hali ochiq: u o'tkazish tarixiga tushmaydi. Keyingi qadamda yopiladi (avval mavjud testlar tekshiriladi).
- Tashkilot a'zolari ro'yxati, takliflar va audit jurnali hali filial bo'yicha cheklanmagan.
- 
## 4-qadam: rollar va huquqlar auditi (texnik topshiriq, 2-bosqich)

### Audit natijasi
| Tekshiruv | Natija |
|---|---|
| Barcha 317 marshrut-usul juftligi `permission_map` ruxsati bilan himoyalangan | ✔ (har rol uchun avtomatik sinaladi) |
| `permission_map` da yo'q usul (masalan, ro'yxatga `PATCH`) hech kimga, egasiga ham ochiq emas | ✔ |
| Rolni o'zgartirish: o'zini o'zgartira olmaydi, faqat o'zidan **past** rolni boshqaradi/beradi, qulflanadi (poyga holati yo'q), obuna tekshiriladi, filialga biriktirilgan xodim faqat o'z filialidagilarni boshqaradi | ✔ avvaldan bor edi |
| Rol/filial/faollik o'zgarishi audit jurnaliga eski va yangi qiymat bilan yoziladi (`membership.updated`) | ✔ avvaldan bor edi |
| Filiallar orasida o'tkazish faqat egasi va direktorda (`branch.transfer`) | ✔ (3-qadam) |
| Yozish huquqlari o'qituvchida (baho, davomat, jurnal, uy vazifasi, imtihon) faqat o'z fani/darsi bilan cheklangan | ✔ avvaldan bor edi (`403 not_your_lesson`) |
| **O'qituvchi maktab modulida boshqa o'qituvchilarning baholari, jurnali, uy vazifalari, imtihonlari va o'quvchi hisobotlarini O'QIY olardi** | ✘ **kamchilik topildi va tuzatildi** |

### Tuzatish: o'qituvchining ko'rish chegarasi (maktab)
`SchoolMixin` ga `is_teacher`, `teacher_scope`, `teacher_class_ids`, `teacher_students` qo'shildi. O'qituvchi (faqat **ko'rish** so'rovlarida) quyidagilarni faqat o'zi dars beradigan sinflar (yoki sinf rahbari bo'lsa o'sha sinf) bo'yicha ko'radi, boshqasi `404`:
- baholar, darslar (o'zi yoki o'rinbosari bo'lgan), davomat belgilash ro'yxati, fan jurnali, sinf davomat xulosasi;
- uy vazifalari va imtihonlar (ro'yxat, tafsilot, natijalar);
- o'quvchi hisoboti va o'quvchining uy vazifalari (faqat o'z sinflaridagi o'quvchilar).
Yozishda avvalgidek xizmat qatlami `403` qaytaradi (boshqa o'qituvchining obyektiga yozish taqiqi o'zgarmadi). Egasi, direktor, admin, hisobchi — o'zgarishsiz.
Dars jadvali, sinflar ro'yxati va xodimlar katalogi o'qituvchiga hamon ochiq (jadval va tanlov uchun kerak).

### Huquqlar jadvali
`docs/rollar-huquqlar-jadvali.md` — rol × ruxsat jadvali; u koddan `python manage.py permission_matrix > docs/rollar-huquqlar-jadvali.md` buyrug'i bilan chiqariladi va **test uni kod bilan solishtiradi** (kod o'zgarib, hujjat eskirsa test yiqiladi).

### Testlar
- `tests/organizations/test_permission_matrix.py` (4): har bir marshrut × usul × rol uchun «ruxsat bo'lmasa aynan 403, bo'lsa 403 emas» (~1500 tekshiruv); ko'rsatilmagan usul rad etiladi; hujjat kod bilan mos; rol ierarxiyasi qoidalari (admin/hisobchi/o'qituvchi `branch.transfer`, `org.manage`, `billing.manage` ga ega emas va h.k.).
- `tests/school/test_teacher_scope.py` (6): o'qituvchi faqat o'z ma'lumotini ko'radi, boshqasi `404`, o'z sinf jurnali va o'quvchilari ochiq, boshqasining obyektiga yozish `403`, sinf rahbari o'z sinfini ko'radi, admin/egasi hammasini ko'radi.

### Qolgan ishlar
- O'qituvchi uchun **o'quv markazi (`apps/crm`)** da guruh/dars/baho cheklovi avvaldan bor; maktabdagi kabi to'liq matritsa testi bilan qamrab olingan (umumiy sinov).
- Tashkilot a'zolari ro'yxati (`members.view`) o'qituvchiga ham ochiq (hamkasblar ro'yxati). Telefon/email ko'rsatilishini cheklash alohida qaror talab qiladi.
- Audit jurnalini ko'rish (`audit.view`) faqat egasi va direktorda; filial bo'yicha cheklanmagan.

## 5-qadam: o'quv markazi CRM auditi (texnik topshiriq, 3-bosqich)

### Audit natijasi
| Talab | Holat |
|---|---|
| O'quvchilar, guruhlar, kurslar filial bilan bog'liq | ✔ (1-qadam; kurslar atayin tashkilot darajasida) |
| Ota-ona–o'quvchi bog'lanishi: bir ota-ona ko'p o'quvchiga, takror bog'lanmaydi, bitta asosiy shaxs, telefon tashkilotda noyob | ✔ (DB cheklovlari + servis) |
| O'qituvchini istalgan ruxsat etilgan filial guruhiga biriktirish (faqat tashkilotning faol xodimi bo'lishi shart) | ✔ |
| Jadval to'qnashuvi: bitta xona, guruh va **o'qituvchi** bir vaqtda ikki joyda bo'la olmaydi (haftalik jadval va konkret darslar, tashkilot qatori qulflanadi); o'qituvchi almashganda ham tekshiriladi | ✔ (filiallar bo'yicha ham: boshqa filialdagi dars ham to'qnashuv hisoblanadi) |
| Guruhdan chiqqanda davomat va to'lovlar yo'qolmaydi (qabul qatori o'chmaydi, `left_at`; davomat ro'yxati dars sanasi bo'yicha) | ✔ (endi test bilan tasdiqlangan) |
| **Guruhdan guruhga o'tkazish amali va tarixi** | ✘ yo'q edi → **qo'shildi** |
| **Davomat o'zgarishi tarixi** (qayta belgilashda eski qiymat yo'qolardi, auditda faqat soni) | ✘ yo'q edi → **qo'shildi** |

### 1) Guruhdan guruhga o'tkazish
`POST groups/<id>/enrollments/<enrollment_id>/transfer/` — `{to_group, reason?, joined_at?, price_monthly?}` (ruxsat: `group.manage`).
- Bitta tranzaksiyada: eski qabul yopiladi (`left`, sabab: berilgan yoki «Boshqa guruhga o'tkazildi: …»), yangi qabul ochiladi va `Enrollment.transferred_from` bilan eskisiga bog'lanadi. Xato bo'lsa hammasi bekor (eski qabul yopilmaydi).
- Chegirma (`price_monthly`) avtomatik ko'chadi; boshqa narx yoki `null` (guruh narxi) berish mumkin.
- Qoidalar: bir xil guruh `400`; eski qabul yopiq, o'quvchi maqsad guruhda allaqachon bor, guruh to'la/tugagan `409`; filialga biriktirilgan xodim faqat o'z filiali guruhlari orasida (boshqasi `404`); o'qituvchi va hisobchi `403`.
- Davomat va to'lovlar eski guruhda qoladi; o'tgan darslar ro'yxatida o'quvchi saqlanadi. Tarix: `students/<id>/enrollments/` (yangi `transferred_from` maydoni). Audit: `enrollment.transferred`.
- Model: `Enrollment.transferred_from` (migratsiya `0007`).

### 2) Davomat o'zgarishlari tarixi
Yangi `AttendanceChange` modeli (faqat qo'shiladi, o'zgartirish/o'chirish `ValueError`): har yangi belgi va har o'zgarish uchun eski/yangi holat va izoh, kim va qachon. O'zgarmagan qayta yuborish tarixga yozilmaydi. Audit `attendance.marked` metadata'siga `changed` soni qo'shildi.
`GET lessons/<id>/attendance/history/?student=` (ruxsat `attendance.view`; o'qituvchi faqat o'z guruhi, filial xodimi faqat o'z filiali, aks holda `404`).
Eski (migratsiyadan oldingi) belgilar uchun tarix yo'q: tarix migratsiyadan boshlanadi.

### Testlar
`tests/crm/test_transfer_history.py` (14): o'tkazish tarixi va narx, davomat/to'lov saqlanishi, guruhdan chiqish, xatoda qaytarilish, rollar va begona tashkilot, filial chegarasi; davomat tarixi (faqat o'zgarishlar yoziladi, append-only, kirish qoidalari, filial); o'qituvchi to'qnashuvi (filiallar bo'yicha ham).

### Qolgan ishlar
- To'qnashuv xabari boshqa filial guruhining nomini ko'rsatishi mumkin (filial xodimiga). Xabarni yashirish alohida qaror.
- Maktab modulida (`apps/school`) o'tkazish tarixi sinf qabuli (`ClassEnrollment`) orqali avvaldan bor; davomat tarixi maktabda hali yo'q.
- Davomatni o'zgartirishni qayta ochish (o'qituvchi uchun 3 kunlik oyna) o'zgarmadi.

## 6-qadam: maktab davomati o'zgarishlari tarixi
5-qadamdagi markaz tarixi maktab moduliga ham qo'shildi.
- Yangi `SchoolAttendanceChange` modeli (faqat qo'shiladi; migratsiya `school/0012`): har yangi belgi, har o'zgarish va `default_status` bilan avtomatik belgilash — eski/yangi holat va izoh, kim, qachon. O'zgarmagan qayta yuborish yozilmaydi.
- `GET lessons/<id>/attendance/history/?student=` (`school.view`). O'qituvchi faqat o'z darsi tarixini ko'radi, filial xodimi faqat o'z filialini (aks holda `404`).
- Migratsiyadan oldingi belgilar uchun tarix yo'q.
- Testlar: `tests/school/test_attendance_history.py` (4).

## 7-qadam: ikkita kichik ma'lumot sizishini yopish
- **Jadval to'qnashuvi xabari**: boshqa filial guruhi bilan to'qnashganda xabarda guruh nomi o'rniga «boshqa filialdagi (filial nomi) guruh» yoziladi. To'qnashuv tekshiruvi avvalgidek tashkilot bo'yicha ishlaydi (o'qituvchi filiallar orasida ham ikki joyda bo'la olmaydi). O'z filialidagi to'qnashuvda guruh nomi ko'rinadi.
- **A'zolar ro'yxati**: o'qituvchi hamkasblarning `email` va `phone` maydonlarini ko'rmaydi (bo'sh qator qaytadi); o'zinikini va ismlarni ko'radi. Egasi, direktor, admin, hisobchi — o'zgarishsiz.
- Testlar: `tests/crm/test_privacy_leaks.py` (4).
- Qolgan: audit jurnali faqat egasi/direktorga ochiq (filial bo'yicha bo'lish kerak emas).

## 8-qadam: qulf tartibi (deadlock xavfi)
- **Topilma**: `accept_invitation` avval a'zolik qatorini, keyin (limit tekshiruvida) tashkilot qatorini qulflardi; `update_membership` (qayta faollashtirish) esa teskari: avval tashkilot, keyin a'zolik. Chiqib ketgan xodim yangi taklifni qabul qilayotgan paytda administrator uni qayta faollashtirsa, ikki so'rov bir-birini kutib qolardi (PostgreSQL bittasini xato bilan to'xtatardi).
- **Tuzatish**: `accept_invitation` endi a'zolik qatoridan oldin tashkilot qatorini qulflaydi — barcha joyda tartib bir xil: tashkilot → a'zolik.
- **Test**: `tests/organizations/test_lock_order.py` (2) — haqiqiy `FOR UPDATE` so'rovlari tartibini tekshiradi (eski kodda yiqiladi).
- **Flaky payroll testi** (`test_teachers_report_substitutions_and_missing_attendance`): 6 marta alohida, teskari tartibda parallel ham o'tdi; sana/tartib/vaqtga bog'liqlik topilmadi. Sababi noma'lum, kuzatuvda qoladi (qayta yiqilsa, to'liq xato matnini yuboring).

## 9. Qolgan uchta kamchilikni yopish

1. **Direktor tashkilot va filiallarni boshqaradi.** Direktor endi `org.manage` huquqiga ega (faqat `billing.manage` — to'lov/tarif — egasida qoldi). Tashkilot *turini* (`type`) faqat Egasi o'zgartiradi (`owner_only`).
2. **Administrator huquqlari direktor belgilagan chegarada.** `Organization.admin_denied_permissions` (migratsiya `organizations/0003`). Direktor/Egasi `GET/PUT /organizations/<id>/admin-permissions/` orqali administratordan olinadigan huquqlarni belgilaydi (`branch.manage`, `members.manage`, ... — faqat yozuv huquqlari; o'qish huquqlari olinmaydi, `org.manage` ro'yxatda yo'q). O'zgarish auditga yoziladi (`organization.admin_permissions_changed`). Tekshiruv: `roles.has_org_permission`.
3. **Kurslar filiallar bilan bog'landi.** `Course.branch` (NULL = barcha filiallar uchun; migratsiya `crm/0008`). Filialga bog'langan kursdan faqat shu filialda guruh ochiladi (yaratish va guruh filialini o'zgartirishda tekshiriladi). Filialga biriktirilgan xodim faqat umumiy va o'z filiali kurslarini ko'radi; yangi kurs o'z filialiga bog'lanadi; umumiy kursni o'zgartira olmaydi (`branch_forbidden`). Boshqa filial/filialsiz guruhlari bor kursni filialga bog'lab bo'lmaydi.

Testlar: `tests/organizations/test_admin_policy.py`, `tests/crm/test_course_branch.py`; jami 1270 test.

## 10. 3-bosqich oxiri va 4-bosqich (moliya, maosh) — 1-bo'lak

**Baholar tarixi.** CRM: `GradeChange` (`GET assessments/<id>/grades/history/`); maktab: `SchoolGradeChange` (`GET grades/history/`, filtrlar: `student`, `assignment`, `grade`). Har qo'yish, o'zgartirish va olib tashlash faqat qo'shiladigan yozuv; o'zgarmagan saqlash yozuv yaratmaydi; baho yoki test o'chirilsa ham tarix qoladi. Filial va o'qituvchi chegarasi baholar bilan bir xil.

**Qidiruv/filtrlar.** O'quvchilar ro'yxati: `group`, `course` (hozir o'qiyotganlar), kurslar: `branch`. Filialga biriktirilgan xodim filtr bilan chegarani kengaytira olmaydi (`tests/crm/test_search_filters.py`). To'liq jarayon testi: `tests/crm/test_full_flow.py`.

**To'lovni qaytarish.** `TuitionRefund` (`POST finance/payments/<id>/refund/`, `GET finance/refunds/`, `POST finance/refunds/<id>/void/`; huquq `payment.void`). To'lov o'zgarmaydi; qaytarish sabab bilan, `client_ref` orqali takrorlanmaydi, jami qaytarilgan summa to'lovdan oshmaydi, xato bo'lsa bekor qilinadi. Qarz hisobi, moliyaviy xulosa (`refunded`, `net`), filial hisobotlari va foizli maosh bazasi qaytarishni hisobga oladi.

**Takroriy to'lovdan himoya.** `client_ref`siz so'rov bilan 2 daqiqa ichida xuddi shunday to'lov kelsa — `409 possible_duplicate` (`confirm_duplicate: true` bilan tasdiqlanadi).

**O'qituvchi almashtirilganda maosh.** `Lesson.taught_by` (dars o'tgan paytdagi o'qituvchi) va `TuitionPayment.teacher` (to'lov paytidagi o'qituvchi) saqlanadi; maosh shularga qarab hisoblanadi. Migratsiya mavjud yozuvlarni hozirgi guruh o'qituvchisi bilan to'ldiradi (boshqa ma'lumot yo'q).

**Maosh tarixi.** `SalarySheetChange` (`GET salary/sheets/<id>/history/`): yaratish, qayta hisoblash, tuzatish, tasdiqlash; faqat qo'shiladi, o'zgarmagan qayta hisoblash yozuv yaratmaydi.

**Hali bajarilmagan (4-bosqich, 2-bo'lak):** bo'lib to'lash va to'lov muddati / muddati o'tgan to'lovlar, narx o'zgarishi tarixi (hozir o'tgan oylar qarzi yangi narx bilan qayta hisoblanadi), individual maosh kelishuvi.

Testlar: jami 1296.
