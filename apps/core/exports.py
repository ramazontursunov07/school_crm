"""CSV eksport (Excel'da ochiladigan).

- UTF-8 + BOM: Windows'dagi Excel o'zbek harflarini (o', g', sh) to'g'ri ochadi.
- Nuqtali vergul (`;`) ajratgich: O'zbekiston/Rossiya mintaqa sozlamali Excel shuni kutadi.
- CSV-inyeksiyadan himoya: matn `=`, `+`, `-`, `@`, tab yoki CR bilan boshlansa, oldiga `'` qo'yiladi
  (foydalanuvchi kiritgan ism/izoh Excel'da formula sifatida bajarilmasin). Sonlar (Decimal/int) tegilmaydi.
- Qatorlar soni cheklangan (`MAX_EXPORT_ROWS`): juda kattasi filtrlashni talab qiladi.
- Javob keshlanmaydi (`no-store`), `attachment` va `nosniff`.
"""

import csv
import io
import re
from decimal import Decimal

from django.http import StreamingHttpResponse
from rest_framework.exceptions import ValidationError
from rest_framework.throttling import SimpleRateThrottle

MAX_EXPORT_ROWS = 20_000
DELIMITER = ";"
_FORMULA = ("=", "+", "-", "@", "\t", "\r")


class ExportThrottle(SimpleRateThrottle):
    """Eksport og'ir va ma'lumot olib chiqish yo'li: foydalanuvchi bo'yicha cheklanadi."""

    scope = "export"

    def get_cache_key(self, request, view):
        if not request.user or not request.user.is_authenticated:
            return None
        return self.cache_format % {"scope": self.scope, "ident": request.user.pk}


def safe_cell(value):
    if value is None:
        return ""
    if isinstance(value, bool):
        return "ha" if value else "yo'q"
    if isinstance(value, (int, float, Decimal)):
        return value
    text = str(value)
    return "'" + text if text.startswith(_FORMULA) else text


def ascii_filename(name):
    return re.sub(r"[^A-Za-z0-9._-]", "_", name)[:80] or "export.csv"


def csv_response(filename, header, rows):
    """`rows` — ro'yxat (yoki iterator). Qaytaradi: StreamingHttpResponse."""
    rows = list(rows)
    if len(rows) > MAX_EXPORT_ROWS:
        raise ValidationError({"detail": [f"Qatorlar {MAX_EXPORT_ROWS} tadan oshdi. Filtr bilan toraytiring."]})

    def stream():
        buf = io.StringIO()
        writer = csv.writer(buf, delimiter=DELIMITER, lineterminator="\r\n")
        buf.write("﻿")
        writer.writerow([safe_cell(h) for h in header])
        yield buf.getvalue()
        for row in rows:
            buf.seek(0)
            buf.truncate()
            writer.writerow([safe_cell(c) for c in row])
            yield buf.getvalue()

    response = StreamingHttpResponse(stream(), content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = f'attachment; filename="{ascii_filename(filename)}"'
    response["Cache-Control"] = "no-store"
    response["X-Content-Type-Options"] = "nosniff"
    return response
