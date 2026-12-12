from io import StringIO

from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import SimpleTestCase, TestCase, override_settings

from apps.core import prodcheck

GOOD = dict(
    DEBUG=False,
    SECRET_KEY="aZ9#kLm2$QpRt7&vWx4!BnCd8*EfGh1^JsUy6",
    ALLOWED_HOSTS=["crm.example.uz"],
    CSRF_TRUSTED_ORIGINS=["https://crm.example.uz"],
    SECURE_SSL_REDIRECT=True,
    SESSION_COOKIE_SECURE=True,
    CSRF_COOKIE_SECURE=True,
    SECURE_PROXY_SSL_HEADER=("HTTP_X_FORWARDED_PROTO", "https"),
    SECURE_HSTS_SECONDS=31536000,
)


def levels(**kw):
    cfg = dict(GOOD)
    cfg.update(kw)
    with override_settings(**cfg):
        return prodcheck.run_checks(check_database=False)


def has(results, level, fragment):
    return any(lv == level and fragment in t for lv, t in results)


class ProdCheckTests(SimpleTestCase):
    def test_debug_fails(self):
        self.assertTrue(has(levels(DEBUG=True), "FAIL", "DEBUG"))

    def test_weak_secret_fails(self):
        self.assertTrue(has(levels(SECRET_KEY="abc"), "FAIL", "SECRET_KEY"))
        self.assertTrue(has(levels(SECRET_KEY="django-insecure-" + "aZ9kLm2QpRt7vWx4BnCd8EfGh1"), "FAIL", "SECRET_KEY"))

    def test_hosts(self):
        self.assertTrue(has(levels(ALLOWED_HOSTS=["*"]), "FAIL", "ALLOWED_HOSTS"))
        self.assertTrue(has(levels(ALLOWED_HOSTS=[]), "FAIL", "ALLOWED_HOSTS"))
        self.assertTrue(has(levels(), "OK", "ALLOWED_HOSTS"))

    def test_csrf_origin_http_fails(self):
        self.assertTrue(has(levels(CSRF_TRUSTED_ORIGINS=["http://x.uz"]), "FAIL", "CSRF_TRUSTED"))

    def test_hsts_levels(self):
        self.assertTrue(has(levels(SECURE_HSTS_SECONDS=0), "FAIL", "HSTS"))
        self.assertTrue(has(levels(SECURE_HSTS_SECONDS=3600), "WARN", "HSTS"))
        self.assertTrue(has(levels(), "OK", "HSTS"))

    def test_no_secure_cookie_fails(self):
        self.assertTrue(has(levels(SESSION_COOKIE_SECURE=False), "FAIL", "secure"))

    def test_proxy_requires_num_proxies(self):
        rf = {"NUM_PROXIES": 0}
        from django.conf import settings
        base = dict(settings.REST_FRAMEWORK)
        base.update(rf)
        self.assertTrue(has(levels(REST_FRAMEWORK=base), "FAIL", "NUM_PROXIES"))
        base["NUM_PROXIES"] = 1
        self.assertTrue(has(levels(REST_FRAMEWORK=base), "OK", "NUM_PROXIES"))

    def test_proxy_not_set_warns(self):
        self.assertTrue(has(levels(SECURE_PROXY_SSL_HEADER=None), "WARN", "BEHIND_PROXY"))

    def test_short_webhook_secret_fails(self):
        self.assertTrue(has(levels(BILLING_WEBHOOK_SECRETS={"payme": "short"}), "FAIL", "BILLING_WEBHOOK"))

    def test_secret_values_never_printed(self):
        for _, text in levels():
            self.assertNotIn(GOOD["SECRET_KEY"], text)


class ProdCheckCommandTests(TestCase):
    def run_cmd(self, *a, **kw):
        out = StringIO()
        call_command("check_production", *a, stdout=out, **kw)
        return out.getvalue()

    @override_settings(DEBUG=True)
    def test_fail_raises(self):
        with self.assertRaises(CommandError):
            self.run_cmd()

    def test_db_checked_and_migrations_applied(self):
        with override_settings(**GOOD):
            results = prodcheck.run_checks(check_database=True)
        self.assertTrue(has(results, "OK", "migratsiyalar"))

    def test_strict_fails_on_warn(self):
        with override_settings(**GOOD, SMS_PROVIDER="", REDIS_URL=""):
            with self.assertRaises(CommandError):
                self.run_cmd("--strict", "--no-db")
