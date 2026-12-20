
# Rollar va huquqlar jadvali

Bu fayl `python manage.py permission_matrix` buyrug'i bilan koddan avtomatik chiqariladi (`apps/organizations/roles.py`). Qo'lda tahrirlamang.

Rollar darajasi (yuqoridan pastga): Egasi > Direktor > Administrator > Hisobchi > O'qituvchi. Rolni faqat o'zidan **past** darajali foydalanuvchiga berish/o'zgartirish mumkin (egasidan tashqari).

## Tashkilot

| Ruxsat | Egasi | Direktor | Administrator | Hisobchi | O'qituvchi |
|---|---|---|---|---|---|
| `org.manage` | ✔ | — | — | — | — |
| `org.view` | ✔ | ✔ | ✔ | ✔ | ✔ |

## Filiallar

| Ruxsat | Egasi | Direktor | Administrator | Hisobchi | O'qituvchi |
|---|---|---|---|---|---|
| `branch.manage` | ✔ | ✔ | ✔ | — | — |
| `branch.transfer` | ✔ | ✔ | — | — | — |
| `branch.view` | ✔ | ✔ | ✔ | ✔ | ✔ |

## A'zolar va takliflar

| Ruxsat | Egasi | Direktor | Administrator | Hisobchi | O'qituvchi |
|---|---|---|---|---|---|
| `members.invite` | ✔ | ✔ | ✔ | — | — |
| `members.manage` | ✔ | ✔ | ✔ | — | — |
| `members.view` | ✔ | ✔ | ✔ | ✔ | ✔ |

## Audit jurnali

| Ruxsat | Egasi | Direktor | Administrator | Hisobchi | O'qituvchi |
|---|---|---|---|---|---|
| `audit.view` | ✔ | ✔ | — | — | — |

## Obuna va to'lov

| Ruxsat | Egasi | Direktor | Administrator | Hisobchi | O'qituvchi |
|---|---|---|---|---|---|
| `billing.manage` | ✔ | — | — | — | — |
| `billing.view` | ✔ | ✔ | — | ✔ | — |

## Marketplace e'lonlari

| Ruxsat | Egasi | Direktor | Administrator | Hisobchi | O'qituvchi |
|---|---|---|---|---|---|
| `listing.manage` | ✔ | ✔ | ✔ | — | — |
| `listing.view` | ✔ | ✔ | ✔ | ✔ | ✔ |

## Marketplace arizalari

| Ruxsat | Egasi | Direktor | Administrator | Hisobchi | O'qituvchi |
|---|---|---|---|---|---|
| `application.manage` | ✔ | ✔ | ✔ | — | — |
| `application.view` | ✔ | ✔ | ✔ | — | — |

## Reklama

| Ruxsat | Egasi | Direktor | Administrator | Hisobchi | O'qituvchi |
|---|---|---|---|---|---|
| `promotion.manage` | ✔ | ✔ | — | — | — |
| `promotion.view` | ✔ | ✔ | ✔ | ✔ | — |

## O'quvchilar (markaz)

| Ruxsat | Egasi | Direktor | Administrator | Hisobchi | O'qituvchi |
|---|---|---|---|---|---|
| `student.manage` | ✔ | ✔ | ✔ | — | — |
| `student.view` | ✔ | ✔ | ✔ | ✔ | — |

## Mijozlar

| Ruxsat | Egasi | Direktor | Administrator | Hisobchi | O'qituvchi |
|---|---|---|---|---|---|
| `lead.manage` | ✔ | ✔ | ✔ | — | — |
| `lead.view` | ✔ | ✔ | ✔ | — | — |

## Kurslar

| Ruxsat | Egasi | Direktor | Administrator | Hisobchi | O'qituvchi |
|---|---|---|---|---|---|
| `course.manage` | ✔ | ✔ | ✔ | — | — |
| `course.view` | ✔ | ✔ | ✔ | ✔ | ✔ |

## Guruhlar

| Ruxsat | Egasi | Direktor | Administrator | Hisobchi | O'qituvchi |
|---|---|---|---|---|---|
| `group.manage` | ✔ | ✔ | ✔ | — | — |
| `group.view` | ✔ | ✔ | ✔ | ✔ | ✔ |

## Xonalar

| Ruxsat | Egasi | Direktor | Administrator | Hisobchi | O'qituvchi |
|---|---|---|---|---|---|
| `room.manage` | ✔ | ✔ | ✔ | — | — |
| `room.view` | ✔ | ✔ | ✔ | ✔ | ✔ |

## Dars jadvali

| Ruxsat | Egasi | Direktor | Administrator | Hisobchi | O'qituvchi |
|---|---|---|---|---|---|
| `schedule.manage` | ✔ | ✔ | ✔ | — | — |
| `schedule.view` | ✔ | ✔ | ✔ | ✔ | ✔ |

## Davomat

| Ruxsat | Egasi | Direktor | Administrator | Hisobchi | O'qituvchi |
|---|---|---|---|---|---|
| `attendance.mark` | ✔ | ✔ | ✔ | — | ✔ |
| `attendance.view` | ✔ | ✔ | ✔ | ✔ | ✔ |

## Baho, uy vazifasi, materiallar

| Ruxsat | Egasi | Direktor | Administrator | Hisobchi | O'qituvchi |
|---|---|---|---|---|---|
| `academic.manage` | ✔ | ✔ | ✔ | — | ✔ |
| `academic.view` | ✔ | ✔ | ✔ | — | ✔ |

## To'lovlar

| Ruxsat | Egasi | Direktor | Administrator | Hisobchi | O'qituvchi |
|---|---|---|---|---|---|
| `payment.manage` | ✔ | ✔ | ✔ | ✔ | — |
| `payment.view` | ✔ | ✔ | ✔ | ✔ | — |
| `payment.void` | ✔ | ✔ | — | ✔ | — |

## Xarajatlar

| Ruxsat | Egasi | Direktor | Administrator | Hisobchi | O'qituvchi |
|---|---|---|---|---|---|
| `expense.manage` | ✔ | ✔ | — | ✔ | — |
| `expense.view` | ✔ | ✔ | — | ✔ | — |

## Moliyaviy hisobot

| Ruxsat | Egasi | Direktor | Administrator | Hisobchi | O'qituvchi |
|---|---|---|---|---|---|
| `finance.report` | ✔ | ✔ | — | ✔ | — |

## Ish haqi

| Ruxsat | Egasi | Direktor | Administrator | Hisobchi | O'qituvchi |
|---|---|---|---|---|---|
| `salary.manage` | ✔ | ✔ | — | ✔ | — |
| `salary.self` | ✔ | ✔ | ✔ | ✔ | ✔ |
| `salary.view` | ✔ | ✔ | — | ✔ | — |

## Bildirishnomalar

| Ruxsat | Egasi | Direktor | Administrator | Hisobchi | O'qituvchi |
|---|---|---|---|---|---|
| `notification.self` | ✔ | ✔ | ✔ | ✔ | ✔ |

## Hisobotlar

| Ruxsat | Egasi | Direktor | Administrator | Hisobchi | O'qituvchi |
|---|---|---|---|---|---|
| `report.view` | ✔ | ✔ | ✔ | ✔ | — |

## Maktab

| Ruxsat | Egasi | Direktor | Administrator | Hisobchi | O'qituvchi |
|---|---|---|---|---|---|
| `school.journal` | ✔ | ✔ | ✔ | — | ✔ |
| `school.manage` | ✔ | ✔ | ✔ | — | — |
| `school.settings` | ✔ | ✔ | — | — | — |
| `school.view` | ✔ | ✔ | ✔ | ✔ | ✔ |

## Maktab qabuli

| Ruxsat | Egasi | Direktor | Administrator | Hisobchi | O'qituvchi |
|---|---|---|---|---|---|
| `admission.manage` | ✔ | ✔ | ✔ | — | — |
| `admission.view` | ✔ | ✔ | ✔ | ✔ | — |
