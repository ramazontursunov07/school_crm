"""Davlatlar bo'yicha akademik sozlamalar andozalari va baholash shkalalari.

Andoza — maktab sozlamalarini birinchi marta to'ldirish uchun tavsiya; maktab keyin hammasini o'zgartira oladi.
Shkala — bahoning qabul qilinadigan qiymatlari (5-qadamda elektron jurnal shu bo'yicha tekshiradi).
"""

FIVE_POINT = "five_point"
TEN_POINT = "ten_point"
HUNDRED_POINT = "hundred_point"
LETTER_US = "letter_us"

# kind: numeric (min..max, step) yoki letter (harflar -> qiymat)
SCALES = {
    FIVE_POINT: {"kind": "numeric", "min": 1, "max": 5, "step": 1, "default_pass": 3,
                 "label": "5 ballik (1–5)"},
    TEN_POINT: {"kind": "numeric", "min": 1, "max": 10, "step": 1, "default_pass": 5,
                "label": "10 ballik (1–10)"},
    HUNDRED_POINT: {"kind": "numeric", "min": 0, "max": 100, "step": 1, "default_pass": 56,
                    "label": "100 ballik (0–100)"},
    LETTER_US: {"kind": "letter", "letters": {"A": 4.0, "B": 3.0, "C": 2.0, "D": 1.0, "F": 0.0},
                "default_pass": 1.0, "label": "Harfli (A–F, GPA 0–4)"},
}

PRESETS = {
    "uz": {"label": "O'zbekiston", "grading_scale": FIVE_POINT, "pass_score": 3, "period_type": "quarter",
           "school_week_days": 6, "lesson_minutes": 45, "currency": "UZS"},
    "ru": {"label": "Rossiya", "grading_scale": FIVE_POINT, "pass_score": 3, "period_type": "quarter",
           "school_week_days": 5, "lesson_minutes": 45, "currency": "RUB"},
    "kz": {"label": "Qozog'iston", "grading_scale": FIVE_POINT, "pass_score": 3, "period_type": "quarter",
           "school_week_days": 5, "lesson_minutes": 45, "currency": "KZT"},
    "tj": {"label": "Tojikiston", "grading_scale": FIVE_POINT, "pass_score": 3, "period_type": "quarter",
           "school_week_days": 6, "lesson_minutes": 45, "currency": "TJS"},
    "us": {"label": "AQSh", "grading_scale": LETTER_US, "pass_score": 1, "period_type": "semester",
           "school_week_days": 5, "lesson_minutes": 50, "currency": "USD"},
    "uk": {"label": "Buyuk Britaniya", "grading_scale": HUNDRED_POINT, "pass_score": 40, "period_type": "trimester",
           "school_week_days": 5, "lesson_minutes": 50, "currency": "GBP"},
    "other": {"label": "Boshqa", "grading_scale": HUNDRED_POINT, "pass_score": 50, "period_type": "semester",
              "school_week_days": 5, "lesson_minutes": 45, "currency": "USD"},
}

PERIOD_COUNTS = {"quarter": 4, "trimester": 3, "semester": 2}
