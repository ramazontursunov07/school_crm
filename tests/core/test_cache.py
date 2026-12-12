from io import StringIO
from unittest import mock, skipUnless

from django.core.cache import caches
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import reverse
from rest_framework.test import APIClient

try:
    import redis.exceptions as redis_exceptions
    from django.core.cache.backends.redis import RedisCache

    from apps.core.cache import ResilientRedisCache
except ImportError:  # redis o'rnatilmagan: bu testlar o'tkazib yuboriladi
    redis_exceptions = None

DEAD = "redis://127.0.0.1:1/0"  # hech narsa tinglamaydi: ulanish darhol rad etiladi
OPTIONS = {"socket_connect_timeout": 0.2, "socket_timeout": 0.2}
DEAD_CACHES = {"default": {"BACKEND": "apps.core.cache.ResilientRedisCache", "LOCATION": DEAD,
                           "KEY_PREFIX": "test", "OPTIONS": OPTIONS}}


def make_cache():
    return ResilientRedisCache(DEAD, {"KEY_PREFIX": "test", "OPTIONS": OPTIONS})


def refused():
    return redis_exceptions.ConnectionError("Connection refused")


@skipUnless(redis_exceptions, "redis o'rnatilmagan")
class ResilientCacheTests(SimpleTestCase):
    def test_operations_work_in_process_memory_when_redis_is_down(self):
        cache = make_cache()
        cache.set("a", 1, 60)  # xato ko'tarilmaydi
        self.assertTrue(cache.degraded)
        self.assertEqual(cache.get("a"), 1)
        self.assertFalse(cache.add("a", 2, 60))
        self.assertTrue(cache.add("b", 5, 60))
        self.assertEqual(cache.incr("a"), 2)
        self.assertEqual(cache.get_many(["a", "b", "c"]), {"a": 2, "b": 5})
        cache.delete("a")
        self.assertIsNone(cache.get("a"))
        self.assertEqual(cache.get("zzz", "bo'sh"), "bo'sh")

    def test_redis_is_not_called_during_cooldown_and_is_retried_after(self):
        cache = make_cache()
        with mock.patch.object(RedisCache, "get", side_effect=refused()) as redis_get:
            for _ in range(5):
                cache.get("k")
            self.assertEqual(redis_get.call_count, 1)  # qolgan 4 tasi kutmasdan fallback'ga ketdi
            cache._down_until = 0.0  # kutish tugadi
            redis_get.side_effect = None
            redis_get.return_value = "qiymat"
            self.assertEqual(cache.get("k"), "qiymat")
            self.assertEqual(redis_get.call_count, 2)
        self.assertFalse(cache.degraded)

    def test_outage_and_recovery_are_logged_once_without_address(self):
        cache = make_cache()
        with mock.patch.object(RedisCache, "get", side_effect=refused()) as redis_get:
            with self.assertLogs("apps.core.cache", "ERROR") as logs:
                cache.get("k")
                cache._down_until = 0.0
                cache.get("k")  # yana xato: ikkinchi log yozilmaydi
            self.assertEqual(len(logs.output), 1)
            self.assertNotIn("127.0.0.1", logs.output[0])
            self.assertIn("ConnectionError", logs.output[0])
            cache._down_until = 0.0
            redis_get.side_effect = None
            redis_get.return_value = None
            with self.assertLogs("apps.core.cache", "WARNING") as logs:
                cache.get("k")
            self.assertIn("qayta ishlayapti", logs.output[0])

    def test_ordinary_errors_are_not_swallowed(self):
        cache = make_cache()
        with mock.patch.object(RedisCache, "incr", side_effect=ValueError("Key 'x' not found")):
            with self.assertRaises(ValueError):
                cache.incr("x")
        self.assertFalse(cache.degraded)

    def test_probe(self):
        cache = make_cache()
        self.assertFalse(cache.probe())
        self.assertTrue(cache.degraded)
        with mock.patch.object(RedisCache, "get", return_value=None):
            self.assertTrue(cache.probe())  # kutish oralig'iga qaramay qayta tekshiradi
        self.assertFalse(cache.degraded)


@skipUnless(redis_exceptions, "redis o'rnatilmagan")
@override_settings(CACHES=DEAD_CACHES)
class ThrottleWithoutRedisTests(TestCase):
    """Redis o'chiq bo'lsa ham login 500 bermaydi va urinishlar cheklanishda davom etadi."""

    def post(self):
        return APIClient().post(reverse("auth-token-login"), {"identifier": "yoq", "password": "x"}, format="json")

    def test_login_still_works_and_is_still_throttled(self):
        statuses = [self.post().status_code for _ in range(12)]

        self.assertNotIn(500, statuses)
        self.assertEqual(statuses[10:], [429, 429])  # akkaunt bo'yicha 10/soat limiti jarayon xotirasida ishlaydi
        self.assertTrue(caches["default"].degraded)

    def test_check_cache_command_fails_when_redis_is_down(self):
        with self.assertRaises(CommandError):
            call_command("check_cache", stdout=StringIO())


class CheckCacheWithoutRedisTests(SimpleTestCase):
    def test_reports_local_memory_when_redis_is_not_configured(self):
        out = StringIO()
        call_command("check_cache", stdout=out)
        self.assertIn("jarayon xotirasi", out.getvalue())
