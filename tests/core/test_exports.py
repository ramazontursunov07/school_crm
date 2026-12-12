from decimal import Decimal

from django.test import SimpleTestCase
from rest_framework.exceptions import ValidationError

from apps.core import exports
from apps.core.exports import csv_response, safe_cell


def body(response):
    return b"".join(response.streaming_content).decode("utf-8")


class CsvTests(SimpleTestCase):
    def test_formula_injection_is_neutralised_but_numbers_are_kept(self):
        for bad in ("=1+1", "+998901234567", "-2", "@SUM(A1)", "\tx", "\rx"):
            self.assertEqual(safe_cell(bad), "'" + bad)
        self.assertEqual(safe_cell(Decimal("-5.00")), Decimal("-5.00"))
        self.assertEqual(safe_cell(-3), -3)
        self.assertEqual((safe_cell(None), safe_cell("Ali"), safe_cell(True)), ("", "Ali", "ha"))

    def test_response_format_and_headers(self):
        r = csv_response("a b/ç.csv", ["Ism", "Summa"], [["O'ktam; \"X\"", Decimal("10.50")], ["=cmd", 3]])
        text = body(r)
        self.assertTrue(text.startswith("﻿Ism;Summa\r\n"))
        self.assertIn('"O\'ktam; ""X""";10.50', text)
        self.assertIn("'=cmd;3", text)
        self.assertEqual(r["Content-Disposition"], 'attachment; filename="a_b__.csv"')
        self.assertEqual((r["Cache-Control"], r["X-Content-Type-Options"]), ("no-store", "nosniff"))
        self.assertTrue(r["Content-Type"].startswith("text/csv"))

    def test_row_cap(self):
        csv_response("x.csv", ["a"], [[1]] * exports.MAX_EXPORT_ROWS)
        with self.assertRaises(ValidationError):
            csv_response("x.csv", ["a"], [[1]] * (exports.MAX_EXPORT_ROWS + 1))
            