import io
import logging
from contextlib import redirect_stdout

from django.core.mail import EmailMessage
from django.test import SimpleTestCase, override_settings

from apps.accounts import delivery
from apps.core.log_safety import RedactCodesFilter, SafeConsoleEmailBackend, redact

PHONE = "+998901234567"
CODE = "834512"


class RedactTests(SimpleTestCase):
    def test_redact_hides_digits(self):
        self.assertEqual(redact("Tasdiqlash kodi: 123456 yuborildi"), "Tasdiqlash kodi: ****** yuborildi")
        self.assertEqual(redact("kod=987654"), "kod=******")
        self.assertEqual(redact("tartib raqami 123456"), "tartib raqami 123456")

    def test_filter_cleans_record(self):
        record = logging.LogRecord("x", logging.INFO, __file__, 1, "SMS kodi: %s", ("123456",), None)
        RedactCodesFilter().filter(record)
        self.assertNotIn("123456", record.getMessage())


class DeliveryDoesNotLeakCodeTests(SimpleTestCase):
    @override_settings(DEBUG=False, SHOW_CODES_IN_CONSOLE=False)
    def test_sms_without_provider_logs_no_code(self):
        with self.assertLogs("apps.accounts.delivery", level="DEBUG") as logs:
            self.assertFalse(delivery.send_code(target=PHONE, code=CODE))
        output = "\n".join(logs.output)
        self.assertNotIn(CODE, output)
        self.assertNotIn(PHONE, output)

    @override_settings(DEBUG=True, SHOW_CODES_IN_CONSOLE=False)
    def test_debug_alone_does_not_show_code(self):
        with self.assertLogs("apps.accounts.delivery", level="DEBUG") as logs:
            self.assertFalse(delivery.send_code(target=PHONE, code=CODE))
        self.assertNotIn(CODE, "\n".join(logs.output))

    @override_settings(DEBUG=True, SHOW_CODES_IN_CONSOLE=True)
    def test_local_console_option_prints_but_never_logs(self):
        out = io.StringIO()
        with self.assertNoLogs("apps.accounts.delivery", level="DEBUG"), redirect_stdout(out):
            self.assertTrue(delivery.send_code(target=PHONE, code=CODE))
        self.assertIn(CODE, out.getvalue())

    @override_settings(DEBUG=False, SHOW_CODES_IN_CONSOLE=True)
    def test_console_option_ignored_when_not_debug(self):
        out = io.StringIO()
        with self.assertLogs("apps.accounts.delivery", level="DEBUG"), redirect_stdout(out):
            self.assertFalse(delivery.send_code(target=PHONE, code=CODE))
        self.assertNotIn(CODE, out.getvalue())


class SafeConsoleEmailBackendTests(SimpleTestCase):
    def send(self):
        stream = io.StringIO()
        message = EmailMessage("Mavzu", f"Kod: {CODE}", "a@example.com", ["user@example.com"])
        SafeConsoleEmailBackend(stream=stream).send_messages([message])
        return stream.getvalue()

    @override_settings(DEBUG=False)
    def test_production_hides_body(self):
        output = self.send()
        self.assertNotIn(CODE, output)
        self.assertIn("user@example.com", output)

    @override_settings(DEBUG=True)
    def test_debug_shows_body(self):
        self.assertIn(CODE, self.send())
