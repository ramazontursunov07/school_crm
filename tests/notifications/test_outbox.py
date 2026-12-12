import threading
import time
from datetime import timedelta
from io import StringIO
from unittest import mock

from django.core import mail
from django.core.cache import cache
from django.core.management import call_command
from django.test import TestCase, TransactionTestCase, override_settings
from django.utils import timezone

from apps.accounts.delivery import send_code
from apps.notifications import outbox, sms
from apps.notifications.models import OutboxMessage

ESKIZ = dict(SMS_PROVIDER="eskiz", ESKIZ_EMAIL="a@b.uz", ESKIZ_PASSWORD="secret", ESKIZ_FROM="4546")
LOGIN_OK = (200, {"data": {"token": "T1"}})


def post_script(*responses):
    """`_post` uchun ketma-ket javoblar; Exception bo'lsa ko'tariladi."""
    return mock.patch("apps.notifications.sms._post", side_effect=list(responses))


class PhoneTests(TestCase):
    def test_normalize(self):
        self.assertEqual(sms.normalize_phone("+998 90 123-45-67"), "998901234567")
        self.assertEqual(sms.normalize_phone("901234567"), "998901234567")
        self.assertEqual(sms.normalize_phone("+1 (415) 555-2671"), "14155552671")
        for bad in ("", "123", "abc", "9" * 20):
            with self.assertRaises(sms.SmsError):
                sms.normalize_phone(bad)


class ProviderTests(TestCase):
    def setUp(self):
        cache.clear()

    def test_disabled_without_provider(self):
        with self.assertRaises(sms.SmsDisabled):
            sms.send_sms("+998901234567", "salom")

    @override_settings(**ESKIZ)
    def test_login_once_then_cached_token(self):
        with post_script(LOGIN_OK, (200, {}), (200, {})) as post:
            sms.send_sms("+998 90 123 45 67", "Salom")
            sms.send_sms("+998901234568", "Salom 2")
        self.assertEqual(post.call_count, 3)  # login bir marta
        login, first, second = post.call_args_list
        self.assertTrue(login.args[0].endswith("/auth/login"))
        self.assertEqual(first.args[1], {"mobile_phone": "998901234567", "message": "Salom", "from": "4546"})
        self.assertEqual(first.args[2], {"Authorization": "Bearer T1"})
        self.assertEqual(second.args[1]["mobile_phone"], "998901234568")

    @override_settings(**ESKIZ)
    def test_expired_token_is_refreshed_once(self):
        cache.set(sms.TOKEN_KEY, "OLD")
        with post_script((401, {}), (200, {"data": {"token": "NEW"}}), (200, {})) as post:
            sms.send_sms("+998901234567", "Salom")
        self.assertEqual(post.call_args_list[-1].args[2], {"Authorization": "Bearer NEW"})
        self.assertEqual(cache.get(sms.TOKEN_KEY), "NEW")

    @override_settings(**ESKIZ)
    def test_login_failures(self):
        for status, retryable in ((401, False), (500, True)):
            cache.clear()
            with post_script((status, {})), self.assertLogs("apps.notifications.sms", "ERROR"):
                with self.assertRaises(sms.SmsError) as ctx:
                    sms.send_sms("+998901234567", "Salom")
            self.assertEqual(ctx.exception.retryable, retryable, status)

    @override_settings(**ESKIZ)
    def test_send_errors_retryable_flag_and_no_text_in_logs(self):
        cache.set(sms.TOKEN_KEY, "T1")
        for status, retryable in ((400, False), (422, False), (429, True), (503, True)):
            with post_script((status, {})), self.assertLogs("apps.notifications.sms", "WARNING") as logs:
                with self.assertRaises(sms.SmsError) as ctx:
                    sms.send_sms("+998901234567", "MAXFIY-MATN")
            self.assertEqual(ctx.exception.retryable, retryable, status)
            joined = "\n".join(logs.output)
            self.assertNotIn("MAXFIY-MATN", joined)
            self.assertNotIn("998901234567", joined)

    @override_settings(**ESKIZ)
    def test_network_error_is_retryable_and_bad_inputs_rejected(self):
        cache.set(sms.TOKEN_KEY, "T1")
        with post_script(sms.SmsError("tarmoq", retryable=True)):
            with self.assertRaises(sms.SmsError) as ctx:
                sms.send_sms("+998901234567", "Salom")
        self.assertTrue(ctx.exception.retryable)
        with self.assertRaises(sms.SmsError):
            sms.send_sms("+998901234567", "   ")
        with self.assertRaises(sms.SmsError):
            sms.send_sms("12", "Salom")


class DeliveryTests(TestCase):
    """Tasdiqlash kodi: provayder orqali yuboriladi, logga tushmaydi."""

    def setUp(self):
        cache.clear()

    def test_without_provider_returns_false(self):
        with self.assertLogs("apps.accounts.delivery", "ERROR") as logs:
            self.assertFalse(send_code(target="+998901234567", code="482913"))
        self.assertNotIn("482913", "\n".join(logs.output))

    @override_settings(**ESKIZ)
    def test_sms_code_sent_through_provider(self):
        with post_script(LOGIN_OK, (200, {})) as post:
            self.assertTrue(send_code(target="+998901234567", code="482913"))
        self.assertIn("482913", post.call_args_list[-1].args[1]["message"])

    @override_settings(**ESKIZ)
    def test_provider_failure_returns_false_without_code_in_logs(self):
        cache.set(sms.TOKEN_KEY, "T1")
        with post_script((503, {})), self.assertLogs("apps", "WARNING") as logs:
            self.assertFalse(send_code(target="+998901234567", code="482913"))
        joined = "\n".join(logs.output)
        self.assertNotIn("482913", joined)
        self.assertNotIn("998901234567", joined)

    def test_email_unchanged(self):
        self.assertTrue(send_code(target="a@example.com", code="111222"))
        self.assertIn("111222", mail.outbox[-1].body)


class OutboxTests(TestCase):
    def setUp(self):
        cache.clear()

    def sms_msg(self, **kw):
        data = dict(channel="sms", recipient="+998901234567", body="Eslatma", kind="debt")
        data.update(kw)
        return outbox.enqueue(**data)

    def test_enqueue_rules(self):
        self.assertIsNotNone(self.sms_msg())
        self.assertIsNone(self.sms_msg(recipient=" "))
        self.assertIsNone(self.sms_msg(body=""))
        self.assertIsNone(self.sms_msg(channel="push"))
        self.assertIsNotNone(self.sms_msg(dedupe_key="debt:1:2026-12"))
        self.assertIsNone(self.sms_msg(dedupe_key="debt:1:2026-12"))  # takror
        self.assertEqual(OutboxMessage.objects.count(), 2)

    def test_hourly_limit_per_recipient(self):
        for _ in range(outbox.PER_RECIPIENT_HOURLY):
            self.assertIsNotNone(self.sms_msg())
        self.assertIsNone(self.sms_msg())
        self.assertIsNotNone(self.sms_msg(recipient="+998901111111"))  # boshqa qabul qiluvchi

    def test_sms_sent(self):
        m = self.sms_msg()
        with mock.patch("apps.notifications.sms.send_sms") as send:
            stats = outbox.process_outbox()
        send.assert_called_once_with("+998901234567", "Eslatma")
        m.refresh_from_db()
        self.assertEqual((stats, m.status, m.attempts), ({"sent": 1, "retry": 0, "dead": 0}, "sent", 1))
        self.assertIsNotNone(m.sent_at)
        with mock.patch("apps.notifications.sms.send_sms") as send:
            outbox.process_outbox()
        send.assert_not_called()  # qayta yuborilmaydi

    def test_email_sent_and_email_failure_retries(self):
        outbox.enqueue(channel="email", recipient="a@example.com", subject="Mavzu", body="Matn", kind="x")
        outbox.process_outbox()
        self.assertEqual((mail.outbox[-1].subject, mail.outbox[-1].to), ("Mavzu", ["a@example.com"]))
        m = outbox.enqueue(channel="email", recipient="b@example.com", body="Matn", kind="x")
        with mock.patch("apps.notifications.outbox.send_mail", side_effect=OSError("smtp")):
            stats = outbox.process_outbox()
        m.refresh_from_db()
        self.assertEqual((stats["retry"], m.status, m.attempts), (1, "pending", 1))

    def test_backoff_then_dead(self):
        m = self.sms_msg()
        start = timezone.now()
        error = sms.SmsError("vaqtincha", retryable=True)
        with mock.patch("apps.notifications.sms.send_sms", side_effect=error) as send:
            now = start
            for attempt, minutes in enumerate(outbox.BACKOFF_MINUTES, start=1):
                outbox.process_outbox(now=now)
                m.refresh_from_db()
                self.assertEqual((m.status, m.attempts), ("pending", attempt))
                self.assertEqual(m.next_attempt_at, now + timedelta(minutes=minutes))
                outbox.process_outbox(now=now)  # hali vaqti kelmagan: urinish bo'lmaydi
                self.assertEqual(send.call_count, attempt)
                now = m.next_attempt_at
            stats = outbox.process_outbox(now=now)
        m.refresh_from_db()
        self.assertEqual((stats["dead"], m.status, m.attempts), (1, "dead", outbox.MAX_ATTEMPTS))
        self.assertEqual(m.last_error, "vaqtincha")

    def test_non_retryable_and_unexpected_errors(self):
        a = self.sms_msg(recipient="+998901111111")
        with mock.patch("apps.notifications.sms.send_sms", side_effect=sms.SmsError("noto'g'ri raqam")):
            outbox.process_outbox()
        a.refresh_from_db()
        self.assertEqual((a.status, a.attempts), ("dead", 1))
        b = self.sms_msg(recipient="+998902222222")
        c = self.sms_msg(recipient="+998903333333")
        with mock.patch("apps.notifications.sms.send_sms", side_effect=[RuntimeError("bug"), None]):
            with self.assertLogs("apps.notifications.outbox", "ERROR"):
                stats = outbox.process_outbox()
        b.refresh_from_db()
        c.refresh_from_db()
        self.assertEqual((b.status, c.status, stats["sent"]), ("pending", "sent", 1))  # bitta xato boshqalarni to'xtatmaydi

    def test_provider_disabled_marks_dead(self):
        m = self.sms_msg()
        outbox.process_outbox()  # SMS_PROVIDER bo'sh
        m.refresh_from_db()
        self.assertEqual(m.status, "dead")

    def test_limit(self):
        for i in range(5):
            self.sms_msg(recipient=f"+99890000000{i}")
        with mock.patch("apps.notifications.sms.send_sms"):
            self.assertEqual(outbox.process_outbox(limit=3)["sent"], 3)
        self.assertEqual(OutboxMessage.objects.filter(status="pending").count(), 2)

    def test_purge_and_command(self):
        old_sent = self.sms_msg(recipient="+998900000001")
        old_pending = self.sms_msg(recipient="+998900000002")
        self.sms_msg(recipient="+998900000003")  # yangi, yuboriladi
        old = timezone.now() - timedelta(days=40)
        OutboxMessage.objects.filter(pk=old_sent.pk).update(status="sent", created_at=old)
        OutboxMessage.objects.filter(pk=old_pending.pk).update(
            created_at=old, next_attempt_at=timezone.now() + timedelta(days=1))
        out = StringIO()
        with mock.patch("apps.notifications.sms.send_sms"):
            call_command("process_outbox", stdout=out)
        self.assertIn("Yuborildi: 1", out.getvalue())
        self.assertIn("tozalandi: 1", out.getvalue())
        self.assertFalse(OutboxMessage.objects.filter(pk=old_sent.pk).exists())
        self.assertTrue(OutboxMessage.objects.filter(pk=old_pending.pk).exists())  # navbatdagisi tozalanmaydi


class OutboxConcurrencyTests(TransactionTestCase):
    def test_message_is_sent_once_when_workers_run_in_parallel(self):
        outbox.enqueue(channel="sms", recipient="+998901234567", body="Bir marta", kind="debt")
        calls = []

        def slow_send(phone, text):
            calls.append(phone)
            time.sleep(0.3)

        def worker():
            try:
                outbox.process_outbox()
            finally:
                from django.db import connection

                connection.close()

        with mock.patch("apps.notifications.sms.send_sms", side_effect=slow_send):
            threads = [threading.Thread(target=worker) for _ in range(4)]
            [t.start() for t in threads]
            [t.join() for t in threads]
        self.assertEqual(len(calls), 1)
        self.assertEqual(OutboxMessage.objects.get().status, "sent")
        