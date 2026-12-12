# 7-bosqich: Xususiy maktab CRM — hisobot (1-qadam)

Maktab CRM'i faqat `private_school` turidagi tashkilotlar uchun (`apps/school`, yo'llar `organizations/<id>/school/…`);
o'quv markazi uchun `403 not_private_school`, o'quv markazi CRM'i (`apps/crm`) maktabga `403 not_learning_center`.

## Reja (8 qadam)
1. **Akademik sozlamalar, o'quv yili, davrlar, sinf darajalari, sinflar**
2. **Fanlar, o'quv dasturi, o'qituvchi biriktirish** — shu hisobotning 2-qadam bo'limi
3. **Maktabga qabul va o'quvchilarni sinfga joylash**
4. Dars jadvali va xonalar
5. Elektron jurnal, davomat, baholash
6. Uy vazifalari va imtihonlar
7. Kontraktlar, o'qish to'lovlari, qarzdorlik
8. **Xodimlar, ish haqi, hisobotlar** — shu hisobotning 8-qadam bo'limi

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

## 2-qadam: fanlar, o'quv dasturi, o'qituvchi biriktirish

- **Fanlar** (`school/subjects/`): nom (tashkilot ichida katta-kichik harfsiz noyob), qisqa nom, faollik. Filtrlar: `active`, `q`.
  Dasturda yoki biriktirishda ishlatilgan fanni o'chirib bo'lmaydi (`subject_in_use`) — nofaol qilinadi; nofaol fanni dasturga/biriktirishga qo'shib bo'lmaydi (`subject_inactive`).
- **O'quv dasturi** (`school/levels/<id>/curriculum/`, `school/curriculum/<id>/`): sinf darajasi uchun fan va haftalik soat (1–40).
  Bir fan darajada bir marta (`curriculum_exists`). Soatni `PATCH` bilan o'zgartirish mumkin. Fanda o'qituvchi biriktirilgan bo'lsa, uni dasturdan
  olib tashlab bo'lmaydi (`curriculum_has_assignments`).
- **O'qituvchi biriktirish** (`school/classes/<id>/assignments/`, `school/assignments/<id>/`): sinf + fan uchun bitta o'qituvchi (`assignment_exists`).
  Fan sinf darajasi dasturida bo'lishi shart (`subject_not_in_curriculum`). O'qituvchi tashkilotning **faol** xodimi bo'lishi va roli
  o'qituvchi, direktor yoki egasi bo'lishi kerak (aks holda `400`). `PATCH` faqat o'qituvchini almashtiradi. Sinf o'chirilsa, biriktirishlari ham o'chadi.
- **Sinf rejasi** (`school/classes/<id>/plan/`): daraja dasturi + har fan uchun o'qituvchi (yo'q bo'lsa `null`), jami soat va biriktirilmaganlar soni.
- **Biriktirishlar ro'yxati** (`school/assignments/`): filtrlar `teacher`, `subject`, `school_class`, `year`, `current`.
- **O'qituvchilar yuklamasi** (`school/teachers/load/`): har o'qituvchi uchun sinflar, fanlar va haftalik soat (standart — joriy yil, `?year=`).
- **Ruxsatlar:** o'qish — `school.view` (hisobchi, o'qituvchi ham), yozish — `school.manage` (egasi, direktor, administrator); yozish obunani talab qiladi.
- **Parallel xavfsizlik:** barcha o'zgarishlar tashkilot qatorini qulflab bajariladi; takroriy fan, dastur qatori va biriktirish parallel testlarda tekshirilgan,
  dasturdan olib tashlash va biriktirish o'rtasidagi poyga mos kelmaslik qoldirmaydi.
- Audit: `subject.*`, `curriculum.added/updated/removed`, `assignment.created/updated/removed`.
- **Cheklovlar:** dastur sinf darajasi uchun umumiy (o'quv yilidan mustaqil); xodim keyin nofaol qilinsa, mavjud biriktirishlar qoladi
  (jadval/jurnal qadamlarida faol xodim tekshiriladi); o'qituvchi yuklamasi chegarasi (maks. soat) hozircha yo'q.

## 3-qadam: qabul va o'quvchilar

- **O'quvchilar** (`school/students/`): ism, familiya, otasining ismi, tug'ilgan sana (kelajakda emas, ≤25 yil), jins, telefon (normallashadi), manzil, filial,
  maktabga kirgan sana. Yaratishda ixtiyoriy `school_class` — shu zahoti sinfga joylanadi. Holat yaratishda doim `active`; `PATCH` bilan `left`/`graduated`
  qilinsa, sinfdagi o'rni yopiladi; qayta `active` qilish tarif limitiga kiradi va sinfga qayta joylash kerak. O'quvchi o'chirilmaydi (tarix saqlanadi).
  Filtrlar: `status` (standart `active`, `all`), `school_class`, `branch`, `q`. Tarif limiti faqat o'qiyotganlarni sanaydi (`plan_limit_reached`).
- **Ota-onalar** (`students/<id>/guardians/`): `crm.Guardian` aloqa ma'lumotlari qayta ishlatiladi (telefon bo'yicha); birinchisi avtomatik asosiy, o'chirilsa
  keyingisi asosiy bo'ladi.
- **Sinfga joylash** (`students/<id>/enroll/`, `.../transfer/`, `.../enrollments/`, `classes/<id>/students/`): bir o'quv yilida bitta faol sinf
  (`already_in_class`, bazada ham cheklov); sig'im to'lsa `class_full`; nofaol sinf — `class_inactive`; ko'chirishda eski o'rin yopiladi (`transfer`),
  tarix saqlanadi. Sinflar ro'yxatida `students_count` va `free_slots`. Sig'imni o'quvchilar sonidan kamaytirib bo'lmaydi (`capacity_below_students`);
  o'quvchilari bor sinfning yilini o'zgartirib yoki o'chirib bo'lmaydi (`class_has_students`).
- **Qabul arizalari** (`school/admissions/`): o'quv yili, sinf darajasi, bola va ota-ona ma'lumoti, manba, mas'ul xodim. Holatlar: `new → interview → accepted → enrolled`,
  `rejected`/`withdrawn` (rad etishda sabab, suhbatda vaqt shart; yopilganini `new` ga qaytarish mumkin). Bir bola (ota-ona telefoni + ism + tug'ilgan sana) uchun
  bir yilda bitta ochiq ariza (`duplicate_admission`, bazada ham). `POST admissions/<id>/status/` — holat o'zgartirish; `POST admissions/<id>/enroll/` —
  qabul qilingan arizadan o'quvchi + asosiy ota-ona + sinfga joylash bir tranzaksiyada (xato bo'lsa hech narsa o'zgarmaydi). Yopilgan arizani tahrirlab bo'lmaydi.
  Sinf arizadagi o'quv yiliga tegishli bo'lishi shart. Arizasi bor yil/daraja o'chirilmaydi.
- **Ruxsatlar:** o'quvchilar — `student.view/manage` (egasi, direktor, administrator; hisobchi ko'radi); arizalar — yangi `admission.view/manage`
  (hisobchi ko'radi). O'qituvchi o'quvchilar ro'yxatini hozircha ko'rmaydi (o'z sinfi bo'yicha ko'rish jurnal qadamida).
- **Parallel xavfsizlik:** barcha o'zgarishlar tashkilot qatorini qulflab bajariladi; parallel testlar: sinf sig'imi, o'quvchi limiti, bitta o'quvchini ikki sinfga
  joylash, bitta arizani ikki marta o'quvchi qilish.
- Audit: `school.student_*`, `school.guardian_*`, `school.student_enrolled/transferred`, `school.admission_*`.
- **Cheklovlar:** sinflarni keyingi yilga ko'chirish/yuqori sinfga o'tkazish keyinroq; qabul arizasiga hujjat fayllari biriktirilmaydi.

## 4-qadam: xonalar, qo'ng'iroq jadvali, haftalik dars jadvali, bayramlar

- **Xonalar** (`school/classrooms/`): nom (noyob), tur (sinf xonasi/laboratoriya/sport zali/zal/boshqa), filial, sig'im, faollik. Jadvalda ishlatilgan xonani
  o'chirib bo'lmaydi (`classroom_in_use`) — nofaol qilinadi. Filtrlar: `active`, `branch`.
- **Qo'ng'iroq jadvali** (`school/bells/`): kun davomidagi dars raqami (1–12) va vaqti, hamma sinflar uchun umumiy. Vaqtlar kesishmaydi (`period_overlap`),
  raqam tartibi vaqt tartibiga mos (`period_order`), raqam takrorlanmaydi (`period_exists`). `POST bells/generate/` — sozlamadagi dars davomiyligi bo'yicha
  tayyor jadval (`first_start`, `count`, `break_minutes`, ixtiyoriy `long_break_after`/`long_break_minutes`); jadval bor bo'lsa `periods_exist`.
  Jadvalda ishlatilgan darsni o'chirib yoki uning raqamini o'zgartirib bo'lmaydi (`period_in_use`).
- **Haftalik jadval** (`school/timetable/`): qator = sinfning (fan + o'qituvchi biriktirilishi) + hafta kuni + qo'ng'iroq raqami + ixtiyoriy xona. Tekshiruvlar:
  `class_busy` (sinfda shu vaqtda boshqa dars), `teacher_busy` (o'qituvchi boshqa sinfda — xabarda qaysi sinf ko'rsatiladi), `classroom_busy`,
  `hours_exceeded` (fan o'quv dasturidagi haftalik soatdan ko'p qo'yilmaydi), `class_inactive`, `classroom_inactive`; kun maktab haftasidan (sozlama) tashqarida
  bo'lsa `400`; xona va sinf filiali mos bo'lishi kerak. `PATCH timetable/<id>/` — darsni boshqa kun/qo'ng'iroq/xonaga ko'chiradi (xuddi shu tekshiruvlar bilan).
  Filtrlar: `year` (standart — joriy), `school_class`, `teacher`, `classroom`, `weekday`, `subject`.
- **Boshqa qadamlar bilan bog'lanish:** jadvalda turgan fanni sinfdan olib tashlab bo'lmaydi (`assignment_has_timetable`); o'qituvchini almashtirganda yangi
  o'qituvchining jadvali tekshiriladi (`teacher_busy`); dastur soatini jadvaldagidan kam qilib bo'lmaydi (`hours_below_timetable`); jadvali bor sinfning
  o'quv yilini o'zgartirib bo'lmaydi (`class_has_timetable`); sinf o'chirilsa jadvali ham o'chadi.
- **Ko'rinishlar:** `timetable/week/?school_class=|teacher=|classroom=` — bitta ob'ekt uchun kunlar bo'yicha haftalik jadval; `timetable/schedule/?from=&to=` (≤ 62 kun,
  standart — bugundan 7 kun) — aniq sanalar bo'yicha dars rejasi: o'quv yili chegarasi va bayramlar hisobga olinadi (`off_reason`: `holiday` / `no_academic_year`),
  sinf/o'qituvchi/xona bo'yicha filtr; `timetable/coverage/` — har sinfda dasturdagi va qo'yilgan soatlar, yetishmayotgan soat, o'qituvchisiz fanlar soati, `complete`.
- **Bayram va ta'tillar** (`school/holidays/`): nom, tur (bayram/ta'til/boshqa), sanalar oralig'i (ikkala chegara kiradi); bir sanada bir nom takrorlanmaydi. Filtr `from`/`to`.
- **Ruxsatlar:** o'qish — `school.view` (o'qituvchi, hisobchi ham), yozish — `school.manage`; yozish obunani talab qiladi. Barcha o'zgarishlar tashkilot qatorini
  qulflab bajariladi; o'qituvchi/xona qo'sh band bo'lishi, soat limiti va o'qituvchi almashtirish poygasi parallel testlarda tekshirilgan.
- Audit: `classroom.*`, `bell_period.*`, `bell_periods.generated`, `timetable.added/moved/removed`, `holiday.*`.
- **Cheklovlar:** jadval haftalik takrorlanadi (davr/chorak bo'yicha alohida jadval yo'q); bir sinfga bir vaqtda bitta dars (kichik guruhlarga bo'lish — keyin);
  almashtirish (bir kunlik o'qituvchi/xona o'zgarishi) 5-qadamda jurnal bilan birga; aniq sanali darslar (jurnal yozuvlari) 5-qadamda `timetable/schedule/` asosida
  yaratiladi; xona sig'imi va sinf o'quvchilari soni solishtirilmaydi; o'qituvchining maksimal kunlik/haftalik yuklamasi chegarasi yo'q.
- Testlar: jami 913 ta, hammasi o'tdi; `makemigrations --check` va `spectacular --fail-on-warn` toza (3-qadamdagi `StudentGuardian`/`Enrollment`/`EnrollInput` schema
  nom to'qnashuvlari ham tuzatildi: `SchoolStudentGuardianSerializer`, `SchoolEnrollmentSerializer`, `SchoolEnrollInputSerializer`).
-

## 5-qadam: elektron jurnal — darslar, davomat, baholar

- **Darslar** (`school/lessons/`): aniq sanali dars. `POST lessons/generate/` (`from_date`, `to_date` ≤ 62 kun, ixtiyoriy `school_class`) haftalik jadvaldan darslar
  yaratadi: bayramlar va o'quv yili tashqarisi o'tkazib yuboriladi, takroriy chaqiruv xavfsiz (mavjudlariga tegmaydi). `POST lessons/` — jadvaldan tashqari qo'shimcha dars
  (`lesson_exists`, `teacher_busy`, bayram kuni `holiday`). `PATCH lessons/<id>/` — mavzu, holat (rejalashtirilgan/o'tkazilgan/bekor), xona; **almashtiruvchi o'qituvchi**
  (`teacher`) faqat boshqaruvchi tomonidan belgilanadi; dars o'tgach `teacher` haqiqatda o'tkazgan o'qituvchi bo'lib qoladi (`is_substitute`). Davomat/bahosi bor darsni
  bekor qilish yoki o'chirish mumkin emas (`lesson_has_records`).
- **Davomat** (`lessons/<id>/attendance/`): `GET` — sana bo'yicha sinf ro'yxati (ro'yxatga olish tarixiga ko'ra: keyin kelgan/ertaroq chiqqan o'quvchi chiqmaydi) va holatlari;
  `PUT` — `records` (keldi/kelmadi/kechikdi/sababli + izoh) va/yoki `default_status` (faqat hali belgilanmaganlarga). Qayta yuborish yangilaydi. Birinchi belgilashda dars
  «o'tkazilgan» bo'ladi. Kelajakdagi (`lesson_in_future`) va bekor qilingan (`lesson_cancelled`) darsga yozib bo'lmaydi. `attendance/summary/?school_class=&from=&to=` — sinf bo'yicha
  holatlar soni va qatnashish foizi (keldi+kechikdi; bekor darslar hisobga olinmaydi).
- **Baholar** (`school/grades/`): shkala maktab sozlamasidan (5/10/100 ballik — butun son, chegara bilan; harfli A–F → GPA, `label` harf). Turlari: dars, uy vazifasi, nazorat,
  imtihon, **chorak/davr bahosi** (davr majburiy, har o'quvchi+fan+davrga bitta) va **yillik baho** (bitta). Davr oddiy bahoda sanadan avtomatik aniqlanadi. Tekshiruvlar:
  o'quvchi shu sanada sinfda bo'lishi, sana o'quv yili ichida va kelajakda emas (`date_in_future`), bog'langan dars shu fan/sana bo'lishi. `PATCH`/`DELETE` — o'zgartirish, hammasi auditda
  (eski va yangi qiymat).
- **Ko'rinishlar:** `journal/?assignment=&term=|from=&to=` — fan jurnali (darslar × o'quvchilar: davomat, baholar, o'rtacha; o'rtachaga yakuniy baholar kirmaydi);
  `students/<id>/report/?year=&term=` — o'quvchi hisoboti: fanlar bo'yicha baholar, o'rtachalar, chorak/yillik baholar va davomat soni (ota-ona/mobil ilova uchun asos).
- **Ruxsatlar:** yangi `school.journal` (egasi, direktor, administrator, o'qituvchi). **O'qituvchi faqat o'z fani/darsida** yoza oladi (o'zgalar — `403 not_your_lesson`),
  almashtirilgan dars esa almashtiruvchiniki. Hisobchi faqat ko'radi. Yozish obunani talab qiladi.
- **Boshqa qadamlar bilan bog'lanish:** jurnalda darsi/bahosi bor biriktirishni olib tashlab (`assignment_has_journal`), sinfni o'chirib yoki yilini o'zgartirib (`class_has_lessons`),
  qo'ng'iroq darsini o'chirib (`period_in_use`) bo'lmaydi. Jadvaldagi keyingi o'zgarishlar allaqachon yaratilgan darslarga ta'sir qilmaydi.
- **Parallel xavfsizlik:** dars qatori qulflanadi (davomat), yakuniy baholar bazadagi noyoblik bilan himoyalangan, dars yaratish tashkilot qulfi ostida — parallel testlarda tekshirilgan.
- **Cheklovlar:** davomat/baho tahrirlash muddati chegarasi yo'q (keyin sozlamaga chiqariladi); sababsiz kelmaganlik haqida ota-onaga xabar 8-bosqichda; uy vazifasi va imtihon
  jadvali 6-bosqichda; baholar o'rtachasi oddiy (vaznsiz); o'tish balli bo'yicha «qoniqarsiz» belgisi hozircha hisoblanmaydi.
- Testlar: jami 945 ta, hammasi o'tdi; `makemigrations --check` va `spectacular --fail-on-warn` toza.

## 6-qadam: uy vazifalari va imtihonlar

- **Uy vazifasi** (`school/homework/`): sinf+fan (biriktirish) uchun sarlavha, tavsif, berilgan sana (standart — bugun), topshirish muddati (berilgan sanadan oldin bo'lmaydi,
  o'quv yili ichida), ixtiyoriy bog'langan dars. `PATCH` — sarlavha/tavsif/muddat; natijasi kiritilgan vazifani o'chirib bo'lmaydi (`homework_has_results`).
  `homework/<id>/results/`: `GET` — sinf ro'yxati va holatlari; `PUT` — `records` (topshirdi / kech topshirdi / topshirmadi / sababli / kutilmoqda + izoh) va/yoki `default_status`
  (faqat hali belgilanmaganlarga). Yozuvga `value`/`letter` berilsa, **jurnaldagi baho** (`uy vazifasi` turi) yaratiladi va vazifa natijasiga bog'lanadi; qayta baholash o'sha bahoni
  yangilaydi (ikkinchisi paydo bo'lmaydi). `students/<id>/homework/?status=` — o'quvchi sinfidagi vazifalar va uning holati/bahosi (ota-ona/mobil uchun).
- **Imtihonlar** (`school/exams/`): tur — nazorat ishi / oraliq / yakuniy imtihon; sana, ixtiyoriy dars vaqti, xona, davomiyligi. Bir sinfda bir kunda **bitta** oraliq yoki yakuniy
  imtihon yoki ko'pi bilan **ikkita** nazorat ishi (`exam_day_busy`); bayram kuniga qo'yib bo'lmaydi (`holiday`). Natijalari kiritilgan imtihonning sanasi/turini o'zgartirib
  yoki o'chirib bo'lmaydi (`exam_has_results`).
- **Natijalar** (`exams/<id>/results/`): `GET` — imtihon kunidagi sinf tarkibi; `PUT` — har o'quvchi uchun `graded` (baho majburiy, shkalaga mos), `absent` yoki `excused`. Baho jurnalning umumiy
  baholariga yoziladi (nazorat ishi → `test`, oraliq/yakuniy → `exam`; davr sanadan aniqlanadi), imtihonga bog'lanadi va fan jurnali/o'quvchi hisobotida ko'rinadi. Baholangan o'quvchi
  keyin `absent`/`excused` qilinsa, uning bahosi o'chadi. O'tmagan (kelajakdagi) imtihonga natija kiritib bo'lmaydi (`exam_not_held`).
- **Ruxsatlar:** yozish `school.journal` (o'qituvchi faqat o'z fanida — `403 not_your_lesson`), ko'rish `school.view` (hisobchi ham). Yozish obunani talab qiladi.
- **Bog'lanishlar:** uy vazifasi/imtihoni bor biriktirishni olib tashlab, sinfni o'chirib yoki yilini o'zgartirib bo'lmaydi.
- **Parallel xavfsizlik:** imtihon yaratish tashkilot qulfi ostida (bir kunda ikkita yakuniy imtihon yoki uchta nazorat paydo bo'lmaydi); vazifa va imtihon natijalari qator qulfi va
  noyoblik cheklovlari bilan himoyalangan — parallel testlarda tekshirilgan.
- **Cheklovlar:** fayl biriktirish (rasm/PDF) 9-bosqichdagi fayl saqlash bilan qo'shiladi; bitta kunda sinfga beriladigan vazifalar soni cheklanmagan; imtihon jadvali bo'yicha
  o'qituvchi/xona to'qnashuvi tekshirilmaydi (xona faqat belgi sifatida); ota-onaga vazifa/baho haqida xabar 8-bosqichda.
- Testlar: jami 970 ta, hammasi o'tdi; `makemigrations --check` va `spectacular --fail-on-warn` toza.

## 7-qadam: shartnomalar, o'qish haqi va qarzdorlik

- **O'qish haqi** (`school/fees/`): o'quv yili + sinf darajasi uchun oylik summa (`PUT` — yaratadi yoki yangilaydi, `DELETE`). Faqat egasi va direktor. Shartnomada summa berilmasa shundan olinadi.
- **Shartnoma** (`school/contracts/`): o'quvchi + o'quv yili, avtomatik raqam (`SH-2026-0001`) yoki qo'lda, to'lovchi ismi/telefoni, oylik summa, chegirma foizi, boshlanish va tugash oyi
  (standart — o'quv yili chegarasi). Bir o'quvchida bir yilda **bitta amaldagi** shartnoma (`active_contract_exists`). `PATCH` — summa/chegirma/to'lovchi/oylar (faqat amaldagi).
  `contracts/<id>/terminate/` — bekor qilish (sana, sabab): shundan keyingi oylar hisoblanmaydi, yangi shartnoma tuzish mumkin.
- **Qarz saqlanmaydi, hisoblanadi:** boshlanish oyidan (tugash/bekor qilingan oy yoki joriy oygacha, shu oy ham) to'liq kalendar oylari × (oylik summa − chegirma, tiyingacha yaxlitlanadi) − amaldagi
  to'lovlar. Ortiqcha to'lov `prepaid` sifatida ko'rinadi. `contracts/<id>/` — qoldiq; `contracts/<id>/statement/` — oylar kesimida (to'lovlar eng eski oydan yopiladi) va to'lovlar ro'yxati.
- **To'lovlar** (`school/payments/`): summa > 0, usul (naqd/karta/o'tkazma/boshqa), sana (kelajakda bo'lmaydi), izoh, `client_ref` — takroriy so'rovdan himoya (qayta yuborilsa `200` va avvalgi
  to'lov; boshqa summa/shartnoma bo'lsa `409 client_ref_mismatch`). To'lov o'chirilmaydi: `payments/<id>/void/` sabab bilan bekor qiladi (`already_voided` — 409), egasi va direktorga
  bildirishnoma boradi (bekor qilgan o'zidan tashqari), audit yoziladi.
- **Hisobotlar:** `finance/debtors/?year=&school_class=&q=&min_debt=&limit=` — qarzdorlar (katta qarzdan boshlab); `finance/summary/?start=&end=` — davr tushumi: usullar, oylar, sinflar kesimida,
  bekor qilinganlar alohida (tushumga kirmaydi).
- **Ruxsatlar:** mavjud moliya huquqlari: ko'rish va qarzdorlar — `payment.view`; shartnoma va to'lov yozish — `payment.manage` (administrator, hisobchi, direktor, egasi); to'lovni bekor qilish —
  `payment.void` (hisobchi, direktor, egasi; administrator emas); tushum hisoboti — `finance.report`; o'qish haqini belgilash — `school.settings`. Yozish obunani talab qiladi.
- **Parallel xavfsizlik:** shartnoma yaratish/o'zgartirish tashkilot qulfi ostida, bitta amaldagi shartnoma bazadagi noyoblik bilan himoyalangan; bir xil `client_ref` bilan parallel to'lov faqat bitta yozuv
  yaratadi; parallel bekor qilish faqat bir marta ishlaydi — testlarda tekshirilgan.
- **Cheklovlar:** qo'shimcha to'lovlar (kitob, forma, ro'yxatdan o'tish) va qarz eslatmasi (SMS/push) 8-bosqichda; onlayn to'lov (Payme/Click) yo'q; shartnoma PDF/chop etish 9-bosqichdagi fayl
  saqlash bilan; oylik summa o'zgarsa, o'tgan oylar ham yangi summa bilan hisoblanadi (tarix saqlanmaydi).
- Testlar: jami 995 ta, hammasi o'tdi; `makemigrations --check` va `spectacular --fail-on-warn` toza.
- 

## 8-qadam: xodimlar, ish haqi, xarajatlar va hisobotlar

- **Xodimlar** (`school/staff/`): rol, filial va faollik `Membership` dan (taklif qilish va rolni o'zgartirish avvalgidek `organizations/<id>/members/`),
  ustiga kadrlar profili (`StaffProfile`: lavozim, ish turi — to'liq/yarim stavka/shartnoma, qabul sanasi, malaka, izoh) va yil bo'yicha dars yuklamasi
  (sinflar, fanlar, haftalik soat, sinf rahbarligi). Filtrlar: `year` (standart — joriy), `role`, `q` (ism/email/telefon/lavozim),
  `active=1|0|all` (standart — faqat faollar). `GET staff/<user_id>/` — to'liq karta; `PATCH` — profilni o'zgartiradi (`school.manage`; o'zgarmagan qiymat auditga yozilmaydi).
  **Joriy ish haqi sxemasi (`salary`) faqat ish haqini ko'rish huquqi borlarga** (egasi, direktor, hisobchi) chiqadi; administrator va o'qituvchi javobida bu kalit umuman yo'q.
- **Nofaol qilishdan oldingi tekshiruv** (`school/staff/<user_id>/dependencies/`): xodimga bog'liq biriktirishlar, sinf rahbarligi, jadval qatorlari va hali o'tmagan rejadagi darslar;
  `clear: true` — hech narsa bog'liq emas. Faqat `school.manage`. (Xodimni nofaol qilish o'zi `members` orqali; bu ko'rinish qaysi sinf/fanga yangi o'qituvchi kerakligini ko'rsatadi.)
- **Ish haqi** (`school/salary/…`) — o'quv markazidagi ish haqi mexanizmi (sxema → oylik qoralama → tasdiqlash → avans/to'lov → qoldiq, `salary/my/`) maktab uchun ham ishlaydi.
  Eski yo'llar (`organizations/<id>/salary/…`) ham ochiq. Farq faqat **hisoblashda**: maktabda dars soni jurnaldagi **haqiqatda o'tkazilgan** (`held`) darslardan olinadi
  va dars **o'tkazgan** o'qituvchiga yoziladi — almashtiruvchi o'z oyligiga oladi, almashtirilgan o'qituvchi olmaydi; bekor qilingan va rejadagi darslar sanalmaydi.
  Sxema turlari: qat'iy oylik va dars soni bo'yicha; **tushumdan foiz maktabda yo'q** (`400`). Ruxsatlar o'zgarmagan: `salary.view/manage` — direktor, hisobchi, egasi; administrator ko'rmaydi.
- **Xarajatlar** (`school/expenses/…`): o'quv markazidagi xarajat view'lari maktab uchun ham (ijara, kommunal, jihoz...). Ish haqi to'lovi avtomatik «ish haqi» xarajati sifatida yoziladi,
  shu sabab moliya hisobotiga kiradi. Bekor qilish — sabab bilan (o'chirilmaydi).
- **Hisobotlar** (`school/reports/…`, davr `from`/`to` — standart: shu oy, ≤ 366 kun; `branch`; filialga biriktirilgan xodim faqat o'z filialini ko'radi, boshqasi `403 branch_forbidden`):
  - `overview/` (`report.view`) — o'quvchilar (holat bo'yicha, davrda kelganlar), sinflar (to'lish foizi, o'quvchisiz sinflar), darslar (o'tkazilgan/bekor/rejada, **yopilmagan o'tgan darslar**),
    davomat foizi, xodimlar roli bo'yicha; **`finance` bo'limi faqat `finance.report` huquqi borlarga** (tushum, xarajat, shundan ish haqi, foyda, jami qarz).
  - `classes/` (`report.view`, `?year=`) — har sinf: o'quvchilar/sig'im, o'tgan va bekor darslar, davomat foizi, baholar soni va o'rtachasi.
  - `teachers/` (`report.view`) — har o'qituvchi: o'tkazgan/bekor/yopilmagan darslar, almashtirgan va almashtirilgan darslar, **davomatsiz «o'tkazilgan» darslar** (ish haqi nazorati uchun:
    «o'tkazilgan» soni dars-soni oyligi hisobidagi son bilan bir xil).
  - `finance/` (`finance.report`) — tushum (usullar bo'yicha, bekor qilinganlar alohida), xarajat (kategoriya bo'yicha), ish haqi, foyda, oylar kesimi va hozirgi jami qarz.
- **Filial qoidasi:** o'quvchi/sinf/xarajat — o'z filiali; to'lov — o'quvchining filiali; filialsiz («umumiy») yozuvlar faqat filtrsiz hisobotda ko'rinadi.
- **Parallel xavfsizlik:** profil yangilash tashkilot qulfi ostida (parallel so'rovlarda bitta profil); ish haqi tomoni 6-bosqichdagi qulf va noyoblik cheklovlaridan foydalanadi.
- Audit: `staff_profile.updated` (o'zgargan maydonlar nomi bilan); ish haqi/xarajat amallari avvalgi `salary_*`, `expense.*` yozuvlari.
- **O'zgargan eski xulq:** `salary/*` va `finance/expenses/*` endi maktab tashkilotlari uchun `403 not_learning_center` qaytarmaydi (ikki eski test shunga moslandi);
  qolgan CRM yo'llari (o'quvchilar, guruhlar, to'lovlar) o'quv markaziga xosligicha qoldi.
- **Cheklovlar:** xodimni nofaol qilganda biriktirishlar avtomatik ko'chmaydi (`dependencies/` ro'yxatini ko'rib, qo'lda almashtiriladi; ommaviy ko'chirish keyin);
  o'quv markazidagi «tushumdan foiz» maktabda yo'q; ish haqida soatbay stavka, qo'shimcha dars/sinf rahbarligi uchun alohida ustama avtomatik hisoblanmaydi (`adjustment` bilan qo'lda);
  soliq/ushlanmalar (NDFL, INPS) yuritilmaydi; hisobotlar JSON — Excel/PDF eksporti 9-bosqichdagi fayl saqlash bilan; qarz hisobotida filial filtri o'quvchining filiali bo'yicha.
- Testlar: jami 1017 ta, hammasi o'tdi (shundan 22 tasi yangi: `tests/school/test_staff_payroll.py`); `makemigrations --check` va `spectacular --fail-on-warn` toza.
