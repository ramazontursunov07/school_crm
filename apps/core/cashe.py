"""Redis ishlamay qolganda sayt yiqilmasligi uchun kesh.

Muammo: throttle (login, ro'yxatdan o'tish, parolni tiklash, admin login...), SMS tokeni va ko'rishlar hisobi
umumiy keshda (Redis) turadi. Redis o'chsa, oddiy `RedisCache` har so'rovda xato beradi: login ham, ro'yxatdan
o'tish ham 500 bo'lib qoladi.

Yechim: Redis xato bersa kesh vaqtincha JARAYON XOTIRASIGA o'tadi (fail-open, lekin cheklov saqlanadi):
- throttle ishlashda davom etadi, ammo hisob har gunicorn jarayoni uchun alohida (3 jarayonda limit taxminan
  3 baravar yumshaydi). Parolni tanlashdan himoya butunlay o'chib qolmaydi;
- har so'rov Redis timeout'ini (2 soniya) kutmasligi uchun xatodan keyin `CACHE_FALLBACK_RETRY_SECONDS`
  (standart 10) soniya Redis'ga murojaat qilinmaydi, so'ng bitta so'rov qayta sinaydi;
- uzilish logga bir marta yoziladi, tiklanganda ham bir marta (Redis manzili logga chiqmaydi,
  unda parol bo'lishi mumkin);
- `ValueError` kabi oddiy xatolar (masalan `incr` mavjud bo'lmagan kalitda) yashirilmaydi.

Cheklov: Redis qaytgach fallback'dagi hisob Redis'ga ko'chirilmaydi (hisob noldan boshlanadi).
"""

import logging
import time
import uuid

from django.conf import settings
from django.core.cache.backends.locmem import LocMemCache
from django.core.cache.backends.redis import RedisCache

try:
    from redis.exceptions import RedisError

    CACHE_ERRORS = (RedisError, OSError)
except ImportError:  # pragma: no cover - redis o'rnatilmagan bo'lsa bu backend ishlatilmaydi
    CACHE_ERRORS = (OSError,)

logger = logging.getLogger(__name__)

DEFAULT_RETRY_SECONDS = 10


def _resilient(name):
    def method(self, *args, **kwargs):
        if time.monotonic() < self._down_until:
            return getattr(self._fallback, name)(*args, **kwargs)
        try:
            result = getattr(RedisCache, name)(self, *args, **kwargs)
        except CACHE_ERRORS as exc:
            self._trip(exc)
            return getattr(self._fallback, name)(*args, **kwargs)
        self._recovered()
        return result

    method.__name__ = name
    method.__doc__ = f"`RedisCache.{name}`; Redis ishlamasa jarayon xotirasidagi kesh."
    return method


class ResilientRedisCache(RedisCache):
    def __init__(self, server, params):
        super().__init__(server, params)
        self._fallback = LocMemCache(f"redis-fallback-{uuid.uuid4().hex}", {"KEY_PREFIX": self.key_prefix})
        self._down_until = 0.0
        self._was_down = False

    @property
    def degraded(self):
        """Hozir kesh jarayon xotirasida ishlayaptimi (Redis ishlamayapti)."""
        return time.monotonic() < self._down_until

    def _trip(self, exc):
        retry = getattr(settings, "CACHE_FALLBACK_RETRY_SECONDS", DEFAULT_RETRY_SECONDS)
        self._down_until = time.monotonic() + retry
        if not self._was_down:
            self._was_down = True
            logger.error(
                "Redis keshi ishlamayapti (%s). Vaqtincha jarayon xotirasiga o'tildi: throttle hisobi har jarayon "
                "uchun alohida yuritiladi.", type(exc).__name__)

    def _recovered(self):
        if self._was_down:
            self._was_down = False
            logger.warning("Redis keshi qayta ishlayapti.")

    def probe(self):
        """Redis hozir javob beryaptimi? (Kutish oralig'ini hisobga olmay tekshiradi.)"""
        try:
            RedisCache.get(self, "__probe__")
        except CACHE_ERRORS as exc:
            self._trip(exc)
            return False
        self._down_until = 0.0
        self._recovered()
        return True


# RedisCache'ning o'zi aniqlagan amallar. `decr`, `get_or_set`, `incr_version` kabilar shularga tayanadi.
for _name in ("add", "get", "set", "touch", "delete", "get_many", "has_key", "incr", "set_many", "delete_many",
              "clear"):
    setattr(ResilientRedisCache, _name, _resilient(_name))
    x