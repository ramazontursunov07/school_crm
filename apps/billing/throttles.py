from rest_framework.throttling import SimpleRateThrottle


class CatalogThrottle(SimpleRateThrottle):
    """Ochiq tariflar ro'yxati: IP bo'yicha."""

    scope = "public_catalog"

    def get_cache_key(self, request, view):
        return self.cache_format % {"scope": self.scope, "ident": self.get_ident(request)}


class _UserThrottle(SimpleRateThrottle):
    def get_cache_key(self, request, view):
        if not request.user or not request.user.is_authenticated:
            return None
        return self.cache_format % {"scope": self.scope, "ident": request.user.pk}


class InvoiceCreateThrottle(_UserThrottle):
    """Hisob ochib-bekor qilib bazani to'ldirishdan himoya."""

    scope = "invoice_create"


class WebhookThrottle(SimpleRateThrottle):
    """Imzosiz so'rovlar bilan urinishdan himoya (IP bo'yicha)."""

    scope = "billing_webhook"

    def get_cache_key(self, request, view):
        return self.cache_format % {"scope": self.scope, "ident": self.get_ident(request)}
