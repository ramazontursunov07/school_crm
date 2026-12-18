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
- 