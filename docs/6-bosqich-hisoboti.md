# 6-bosqich: O'quv markazi CRM — hisobot (1–3-qadam)

Qadamlar: 1 mijozlar, o'quvchilar, ota-onalar · **2** kurslar, guruhlar, qabul · 3 dars jadvali,
xonalar, davomat · 4 baholar, testlar, vazifalar, materiallar · 5 to'lovlar va qarzdorlik, daromad/xarajat ·
6 o'qituvchi ish haqi · 7 hisobotlar va bildirishnomalar.

## 1-qadam: mijozlar, o'quvchilar, ota-onalar
Yangi ilova `apps/crm`. Faqat **o'quv markazi** tashkilotlari uchun (xususiy maktab — `403 not_learning_center`,
uning CRM'i 7-bosqichda). Yozish uchun faol obuna/sinov kerak (CRM obunasi), ko'rish har doim ochiq.

- **O'quvchilar** (`/organizations/<id>/students/`): yaratish, ro'yxat (`?status=`, `?branch=`, `?q=`), `GET/PATCH <id>/`.
  O'chirilmaydi: holat `active` / `paused` / `archived` (to'lov va davomat tarixi uchun). Standart ro'yxatda arxiv
  ko'rinmaydi. Telefon `+998...` ko'rinishiga keltiriladi; filial shu tashkilotniki va faol bo'lishi shart.
- **Tarif limiti (o'quvchilar soni):** `max_students` endi majburlanadi. Arxivdagilar sanalmaydi, arxivdan qaytarish
  ham limitga kiradi. Parallel so'rovlar limitni oshira olmaydi (testlangan).
- **Ota-onalar** (`/guardians/`): F.I.O. va telefon (bir tashkilotda bir telefon — bitta ota-ona). Bir ota-ona bir
  nechta o'quvchiga bog'lanadi (`POST students/<id>/guardians/`, `DELETE students/<id>/guardians/<guardian_id>/`),
  munosabat (ota, ona, vasiy, boshqa) va bitta «asosiy» aloqa shaxsi.
- **Mijozlar (lid)** (`/leads/`): ism, telefon, manba, qiziqish, izoh, mas'ul xodim (tashkilot xodimi bo'lishi shart).
  Holatlar: `new → contacted → trial`, `lost` (sabab majburiy; qayta ochish mumkin), `converted` faqat `convert` orqali.
  Bir telefon bilan bir vaqtda bitta ochiq mijoz (bazada ham cheklangan, `409 duplicate_lead`).
- **Mijozni o'quvchiga aylantirish:** `POST leads/<id>/convert/`: o'quvchi yaratiladi (limit tekshiriladi), mijoz
  `converted` bo'ladi; xato bo'lsa hech narsa o'zgarmaydi. Takroriy aylantirish `409`.
- **Marketplace arizasini CRMga o'tkazish:** `POST applications/<id>/to-lead/`: ariza mijozga aylanadi (manba
  `marketplace`, qiziqish — e'lon sarlavhasi, izoh — arizachi xabari). Bitta ariza bitta mijoz bo'ladi (takror — `200`).
- **Ruxsatlar:** egasi, direktor, administrator hammasini boshqaradi; hisobchi o'quvchilarni faqat ko'radi;
  o'qituvchiga hozircha yopiq (guruhlar paydo bo'lgach faqat o'z guruhini ko'radi — 2-qadam).
- Audit: `student.*`, `guardian.*`, `lead.*`.

### Tuzatilgan xato (limit poygasi)
`ensure_within_limit` ga son tayyor holda berilganda u qulfdan **oldin** hisoblanardi: parallel so'rovlar bir xil
eski sonni ko'rib, limitdan oshib ketishi mumkin edi. Endi `current` funksiya bo'lishi mumkin va qulfdan keyin
hisoblanadi. Filial qo'shish, xodim taklif qilish va taklifni qabul qilish shunga o'tkazildi.
Test: `tests/organizations/test_limit_race.py`, `tests/crm/test_people.py::ConcurrencyTests`.

### Ma'lum cheklovlar
- Filial bo'yicha ruxsat cheklovi (administrator faqat o'z filialini ko'rishi) hali yo'q: hamma filial ko'rinadi.
- O'quvchi akkaunti va ota-onaning ilovaga kirishi (mavjud `family` bilan bog'lash) 8-bosqichda.
- Taklifni qabul qilish va a'zolikni o'zgartirish qulf tartibi bir-biriga teskari (taklif → tashkilot / tashkilot →
  a'zolik); juda kam hollarda PostgreSQL bir so'rovni «deadlock» deb to'xtatishi mumkin (ma'lumot buzilmaydi).
  Alohida tuzatish sifatida rejalashtirilgan.
- Testlar: 586 ta, hammasi o'tdi.

## 2-qadam: kurslar, guruhlar, guruhga qabul
- **Kurslar** (`/courses/`): nom (tashkilotda unikal, harf katta-kichikligi farq qilmaydi), tavsif, oylik narx, faol/nofaol.
  O'chirilmaydi, faolsizlantiriladi; nofaol kursga yangi guruh ochib bo'lmaydi.
- **Guruhlar** (`/groups/`): kurs (keyin o'zgarmaydi), filial, o'qituvchi (tashkilot xodimi bo'lishi shart), sig'im,
  oylik narx (bo'sh bo'lsa kurs narxi), boshlanish/tugash sanasi, holat `planned → active → finished/archived`.
  Javobda `students_count`, `free_slots`, `effective_price`. Sig'imni hozirgi o'quvchilar sonidan kamaytirib bo'lmaydi.
  Tugagan guruhni qayta ochib bo'lmaydi; guruh tugasa faol qabullar `finished` bo'ladi.
- **Guruhga qabul** (`POST groups/<id>/enrollments/`): o'quvchi faol bo'lishi, guruh `planned`/`active` bo'lishi kerak.
  Sig'im qulf ostida tekshiriladi (oxirgi o'rin ikki kishiga berilmaydi, parallel test bilan tekshirilgan).
  Bir o'quvchi bir nechta guruhda o'qiy oladi, lekin bir guruhda bir vaqtda bitta faol qabul (bazada ham).
  Qabulda individual narx (chegirma) berish mumkin; 5-bosqichdagi to'lov hisobi shundan olinadi.
- **Chiqish** (`POST .../enrollments/<id>/leave/`): qator o'chmaydi, `left` holatiga o'tadi (sana va sabab saqlanadi),
  keyin qayta qabul qilish mumkin. O'quvchi arxivlansa, uning faol qabullari avtomatik yopiladi.
  O'quvchining guruhlari tarixi: `GET students/<id>/enrollments/`.
- **Ruxsatlar:** egasi, direktor, administrator boshqaradi; hisobchi hammasini ko'radi; **o'qituvchi faqat o'z
  guruhlarini va ularning o'quvchilarini ko'radi** (boshqa guruh — `404`), boshqarolmaydi va umumiy o'quvchilar
  ro'yxatiga kira olmaydi.
- Audit: `course.*`, `group.*`, `enrollment.created`, `enrollment.left`.
- Testlar: 609 ta (2-qadam oxirida).

## 3-qadam: xonalar, dars jadvali, darslar, davomat

- **Xonalar** (`rooms/`): nom (tashkilot ichida katta-kichik harfsiz noyob), sig'im ≥ 1, faol/nofaol.
- **Haftalik jadval** (`groups/<id>/slots/`): hafta kuni (0=Dushanba), boshlanish/tugash vaqti (tugash > boshlanish), xona.
  Xona, o'qituvchi va guruhning o'z vaqti bo'yicha **to'qnashuv** tekshiriladi (`409 schedule_conflict`, xabarda sabab).
  Tekshiruv tashkilot qatori qulfi ostida — parallel so'rovlar bitta xonani ikki guruhga bera olmaydi (parallel test bor).
  Chegara (11:30 da tugab 11:30 da boshlanish) to'qnashuv emas. Tugagan/arxiv guruh jadvali xonani band qilmaydi.
  Guruh o'qituvchisini almashtirishda ham yangi o'qituvchi jadvali tekshiriladi.
- **Darslarni yaratish** (`POST groups/<id>/lessons/generate/`, `{"date_from","date_to"}`): jadvaldan darslar,
  maks. 92 kun, guruh sanalari bilan kesiladi. Qayta chaqirish xavfsiz (`existing`), to'qnashgan kunlar
  `conflicts` ro'yxatida qaytadi (qolganlari yaratiladi). Jadval yo'q bo'lsa `409 no_slots`.
- **Darslar** (`lessons/`): bir martalik dars qo'shish, ko'chirish, mavzu, bekor qilish (sabab bilan; o'tgan dars bekor
  bo'lmaydi). Ro'yxat: `from`/`to` (standart — bugundan 14 kun oldinga, maks. 62 kun), filtrlar group/room/teacher/status.
- **Davomat** (`lessons/<id>/attendance/`): GET — ro'yxat (dars kuni guruhda bo'lgan o'quvchilar), PUT — belgilash/yangilash
  (`present/absent/late/excused`). Kelajak darsga belgilab bo'lmaydi, bekor qilingan darsga ham; belgilangach dars `held`.
  **O'qituvchi** faqat o'z guruhi darsiga va faqat oxirgi 3 kun ichida belgilaydi; boshqaruvchilar cheklovsiz.
- **Hisobotlar:** `groups/<id>/attendance-summary/`, `students/<id>/attendance-summary/` (standart — oxirgi 30 kun).
  Davomat foizi = (kelgan + kechikkan) / (kelgan + kechikkan + kelmagan); sababli kelmaganlar hisobga olinmaydi.
- **Ruxsatlar:** boshqaruv — egasi/direktor/administrator; hisobchi ko'radi; o'qituvchi o'z guruhlarini ko'radi va davomat qiladi.
- Audit: `room.*`, `slot.*`, `lesson.*`, `attendance.marked`.
- Testlar: jami 640 ta, hammasi o'tdi; `makemigrations --check` va `spectacular --fail-on-warn` toza.
- 
## 4-qadam: baholar, testlar, uy vazifalari, materiallar

- **Test/nazorat/imtihon** (`assessments/`): guruh, nom, tur (`test/quiz/exam/other`), sana, maksimal ball (> 0).
  Baho qo'yish: `PUT assessments/<id>/grades/` (`{"records":[{"student","score","comment"}]}`); `score: null` bahoni olib tashlaydi.
  Ball 0 dan maksimalgacha; baho faqat test sanasida guruhda o'qigan o'quvchiga qo'yiladi. Bitta noto'g'ri qator
  butun so'rovni rad etadi (qisman yozilmaydi). `GET` — ro'yxat, statistika (o'rtacha, min, max, o'rtacha foiz).
  Baho qo'yilgan testning maksimal balli baholardan pastga tushirilmaydi (`max_score_below_grades`) va o'chirilmaydi (`has_grades`).
- **Jurnal:** `groups/<id>/gradebook/` (o'quvchilar bo'yicha o'rtacha foiz, `from/to` bilan), `students/<id>/grades/` (o'quvchining barcha baholari).
- **Uy vazifalari** (`homework/`): sarlavha, berilgan sana, muddat, ixtiyoriy maksimal ball, ixtiyoriy dars (shu guruhniki bo'lishi shart).
  Tekshirish: `PUT homework/<id>/results/` — holat `done/partial/not_done`, ixtiyoriy ball (maksimal ball bo'lsa), izoh.
  Natija belgilangan vazifa o'chirilmaydi (`has_results`).
- **Materiallar** (`materials/`): fayl (multipart) yoki havola (faqat http/https). Fayl `core/uploads.py` orqali tekshiriladi
  (kengaytma + signatura, PDF/docx/xlsx/rasm, 5 MB), diskka tasodifiy nom bilan `MEDIA_ROOT/crm/org_<id>/materials/` ga yoziladi.
  Yuklab olish `materials/<id>/download/` — faqat tizimga kirgan ruxsatli xodimga, `attachment` + `nosniff`. Bir guruhga 200 tagacha material
  (qulf ostida tekshiriladi). Material o'chirilsa fayl ham o'chadi.
- **Ruxsatlar:** yangi `academic.view/manage`: egasi, direktor, administrator hammasini; **o'qituvchi faqat o'z guruhlarida** boshqaradi
  (boshqa guruh — `404`); hisobchiga yopiq. Yozish CRM obunasini talab qiladi, o'qish doim ochiq.
- Audit: `assessment.*`, `grades.saved`, `homework.*`, `material.*`.
- **Cheklovlar:** o'quvchi/ota-ona ilovasi orqali ko'rish va topshirish 8-bosqichda; fayllar hozir mahalliy diskda
  (S3/zaxira va antivirus — 9-bosqich); o'qituvchi uchun baho tahrir muddati (davomatdagi 3 kun kabi) qo'yilmagan.
- Testlar: jami 724 ta, hammasi o'tdi; `makemigrations --check` va `spectacular --fail-on-warn` toza.

## 5-qadam: to'lovlar, qarzdorlik, daromad va xarajat

- **To'lov qabul qilish** (`POST finance/payments/`): o'quvchi + guruh (qabul qilingan bo'lishi shart), summa > 0, usul
  (`cash/card/transfer/other`), sana (kelajakda bo'lmaydi; bo'sh bo'lsa bugun), izoh. Eslatma: `organizations/<id>/payments/`
  — bu CRM obunasi to'lovlari (4-bosqich), o'quvchi to'lovlari esa `finance/payments/` ostida.
- **Takroriy so'rovdan himoya:** ixtiyoriy `client_ref` (mijoz beradigan noyob belgi). Tarmoq uzilib so'rov qayta yuborilsa,
  ikkinchi to'lov yozilmaydi — avvalgisi `200` bilan qaytadi; bir vaqtda kelgan so'rovlarda ham (bazadagi noyoblik + parallel test).
  Xuddi shu `client_ref` boshqa summa/o'quvchi bilan kelsa — `409 client_ref_mismatch`.
- **Bekor qilish:** to'lov va xarajat o'chirilmaydi, `void` qilinadi (sabab majburiy, kim va qachon saqlanadi, audit). Bekor qilingan
  to'lov qarzdorlik hisobiga kirmaydi. To'lovni bekor qilish — egasi, direktor, hisobchi; administrator faqat qabul qiladi.
- **Qarzdorlik** (saqlanmaydi, har safar hisoblanadi): qabul oyidan boshlab chiqish sanasi (yoki bugun) oyigacha har kalendar oy
  uchun **to'liq** oylik narx (qabulning individual narxi yoki guruh/kurs narxi); bir oyda ikki marta qabul bitta oy hisoblanadi;
  kelajakdagi qabul hisoblanmaydi. Qarz = hisoblangan − to'langan; ortiqcha to'lov oldindan to'lov (`balance > 0`).
  `GET students/<id>/balance/` (guruhlar kesimida), `GET finance/debtors/` (qarzdorlar, qarz bo'yicha kamayish tartibida;
  `group`, `q`, `min_debt`, `limit` ≤ 500).
- **Xarajatlar** (`finance/expenses/`): kategoriya (ijara, ish haqi, kommunal, marketing, jihoz, boshqa), summa, sana, filial, izoh;
  o'zgartirish va bekor qilish. Egasi, direktor, hisobchi boshqaradi.
- **Xulosa** (`GET finance/summary/?from&to`, standart — joriy oy, maks. 366 kun): daromad, xarajat, sof natija, usullar va kategoriyalar
  bo'yicha, oylar kesimida. Faqat egasi, direktor, hisobchi.
- **Ruxsatlar:** o'qituvchiga hamma moliya yopiq; administrator to'lov qabul qiladi va to'lov/qarzdorlarni ko'radi; hisobchi va yuqori
  rollar hammasi. Yozish CRM obunasini talab qiladi, o'qish doim ochiq.
- Audit: `tuition_payment.created/voided`, `expense.created/updated/voided`.
- **Cheklovlar:** narx o'zgartirilsa, o'tmish oylar ham yangi narx bilan qayta hisoblanadi; oy kunlarga bo'linmaydi (to'liq oy);
  to'lov oyga emas, (o'quvchi, guruh) ga bog'lanadi; chek/kvitansiya PDF, real Payme/Click orqali to'lov, filial bo'yicha rol
  cheklovi va valyuta tanlash yo'q; qarzdorlar ro'yxati xotirada hisoblanadi (minglab o'quvchigacha mos, kattasi uchun 9-bosqichda keshlanadi).
- Testlar: jami 748 ta, hammasi o'tdi; `makemigrations --check` va `spectacular --fail-on-warn` toza.

## 6-qadam: xodimlar (o'qituvchilar) ish haqi

- **Sxema** (`salary/schemes/`): xodim, tur, sana (`effective_from`). Turlar: `fixed` (qat'iy oylik), `per_lesson` (bitta dars narxi),
  `percent` (tushumdan foiz, 0–100). Tarix saqlanadi: oy uchun **oyning oxirgi kunida** amalda bo'lgan sxema olinadi
  (oy o'rtasida boshlangan sxema butun oyga qo'llanadi). Xodim tashkilotning faol a'zosi bo'lishi shart.
- **Hisoblash:** `fixed` — summa; `per_lesson` — oy ichidagi o'tgan (`held`) darslar × narx; `percent` — oy ichida xodim o'qituvchi
  bo'lgan guruhlarga qabul qilingan amaldagi (bekor qilinmagan) o'quvchi to'lovlari × foiz (tiyingacha yaxlitlanadi).
- **Oylik hisob-kitob** (`salary/sheets/`): `POST salary/sheets/generate/ {"month":"2026-11","user":ixtiyoriy}` — qoralama yaratadi
  yoki yangilaydi (qayta chaqirish xavfsiz; tuzatish saqlanadi). Natija: `created/updated/skipped` (sabab: `no_scheme`,
  `approved`, `negative_total`). Kelajak oyi uchun hisoblab bo'lmaydi. `PATCH` — mukofot (+) / ushlab qolish (−) va izoh (qoralamada;
  jami manfiy bo'lolmaydi). `POST .../approve/` — faqat **oy tugagach** (`month_not_finished`); tasdiqlashdan oldin oxirgi marta
  qayta hisoblanadi, keyin qotadi (`sheet_approved`).
- **Avans va to'lovlar** (`salary/payments/`): `kind` = `advance`/`salary`, summa > 0, usul, sana (kelajakda emas). Har to'lov bilan
  avtomatik **xarajat** (kategoriya `salary`) yoziladi, shu sabab moliyaviy xulosaga kiradi. `client_ref` bilan takroriy so'rovdan himoya
  (parallel test bor). Bekor qilish (`.../void/`, sabab majburiy) bog'langan xarajatni ham bekor qiladi. Bunday xarajatni
  `finance/expenses/` orqali o'zgartirib/bekor qilib bo'lmaydi (`managed_by_salary`).
- **Qoldiq** (`salary/balances/`): hisoblangan (faqat tasdiqlangan) − to'langan (avans ham kiradi) = `owed` (manfiy bo'lsa — oldindan
  berilgan), `draft` — hali tasdiqlanmagan qoralamalar yig'indisi.
- **Xodimning o'zi** (`salary/my/`): faqat tasdiqlangan hisob-kitoblari, o'z to'lovlari va qoldig'i; qoralama ko'rinmaydi.
- **Ruxsatlar:** egasi, direktor, hisobchi boshqaradi va hammasini ko'radi; administrator va o'qituvchiga boshqalarning maoshi yopiq.
  Yozish CRM obunasini talab qiladi, o'qish doim ochiq.
- Audit: `salary_scheme.*`, `salary_sheets.generated`, `salary_sheet.updated/approved`, `salary_payment.created/voided`.
- **Cheklovlar:** dars va guruh hisobi guruhning **hozirgi** o'qituvchisiga qarab: o'qituvchi almashtirilsa, eski oylar qayta hisoblanganda
  yangisiga yoziladi (tasdiqlangan oylarga ta'sir qilmaydi); soliq/ushlanmalar (daromad solig'i, pensiya) hisoblanmaydi; dars davomiyligi
  yoki o'rinbosar o'qituvchi hisobga olinmaydi; ish haqi varaqasi PDF/kvitansiya yo'q.
- Testlar: jami 778 ta, hammasi o'tdi; `makemigrations --check` va `spectacular --fail-on-warn` toza.

## 7-qadam: filiallar kesimidagi hisobotlar va bildirishnomalar

**Hisobotlar** (`reports/…`, davr `from/to`, standart — joriy oy, maks. 366 kun; `branch` filtri):
- `reports/overview/` — o'quvchilar (faol/to'xtatilgan/arxiv/davrdagi yangi), guruhlar, mijozlar (yangi/o'quvchi bo'lgan/ochiq), davomat foizi
  va (moliya ruxsati bo'lsa) tushum, xarajat, sof natija, umumiy qarz.
- `reports/branches/` — har filial uchun faol o'quvchi/guruh, tushum, xarajat, sof natija; "Umumiy (filialsiz)" qatori alohida.
- `reports/leads/` — mijozlar voronkasi: davrda yaratilganlar holat va manba bo'yicha, konversiya foizi.
- `reports/groups/` — faol va rejalashtirilgan guruhlar: o'quvchilar soni, to'lish foizi, davomat foizi, qarz (moliya ruxsati bo'lsa).
- Filialga tegishlilik: o'quvchi/mijoz/guruh/xarajat — o'z `branch` maydoni; to'lov va davomat — guruh filiali.
- **Ruxsatlar:** egasi, direktor, administrator, hisobchi umumiy ko'rsatkichlarni ko'radi; pul ko'rsatkichlari (`finance`, `debt`, `reports/branches/`)
  faqat egasi, direktor, hisobchiga; o'qituvchiga hisobotlar yopiq. **Filialga biriktirilgan** (`membership.branch`) va egasi/direktor bo'lmagan xodim
  hisobotlarda faqat o'z filialini ko'radi; boshqa filialni so'rasa `403 branch_forbidden`.

**Bildirishnomalar** (yangi `apps/notifications`, `notifications/…`): ilova ichidagi xabarlar, har foydalanuvchiga tashkilot ichida.
- `GET notifications/` (`unread`, `kind` filtri), `GET notifications/unread-count/`, `POST notifications/<id>/read/`, `POST notifications/read-all/`.
  Faqat o'zining bildirishnomalarini ko'radi/belgilaydi (boshqasiniki — 404); obuna tugagan bo'lsa ham ishlaydi.
- Hodisalar: Marketplace'dan yangi ariza (egasi, direktor, administratorga), o'quvchi to'lovi bekor qilindi (egasi, direktorga; bajaruvchiga emas),
  ish haqi hisob-kitobi tasdiqlandi va avans/ish haqi berildi (shu xodimga). Bildirishnoma xatosi asosiy amalni (ariza, to'lov) bekor qilmaydi (jurnalga yoziladi).
- Email/SMS/push 8-bosqichda shu yozuvlar asosida yuboriladi.

**Cheklovlar:** filial bo'yicha cheklash faqat hisobotlarda; o'quvchilar, to'lovlar, guruhlar ro'yxatlari hamma filiallarni ko'rsatadi (filial bo'yicha
rol cheklovi keyingi bosqichlarga qoldi); mijozning "o'quvchi bo'lgan" sanasi alohida saqlanmaydi, voronka davrda yaratilgan mijozlar bo'yicha;
eski bildirishnomalarni tozalash va qarz haqida avtomatik eslatmalar fon vazifalari bilan 9-bosqichda; qarz/umumiy ko'rsatkichlar xotirada hisoblanadi.
- Testlar: jami 810 ta, hammasi o'tdi; `makemigrations --check` va `spectacular --fail-on-warn` toza.

## 6-bosqich yakuni

Reja bo'yicha barcha bandlar bajarildi: mijozlar/o'quvchilar/ota-onalar, kurslar/guruhlar/qabul, jadval/xonalar/davomat,
baholar/testlar/vazifalar/materiallar, to'lovlar/qarzdorlik/daromad-xarajat, o'qituvchi ish haqi, filiallar/hisobotlar/bildirishnomalar,
Marketplace arizalarini CRM'ga o'tkazish (1-qadam). Ma'lum cheklovlar har qadam bo'limida yozilgan.
