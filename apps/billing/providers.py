"""To'lov xizmati xabarlarini (webhook) qabul qilish.

DIQQAT: bu YAGONA umumiy shartnoma (Payme, Click va boshqalarning rasmiy
protokoli emas). Haqiqiy xizmatga ulashda uning rasmiy hujjatiga moslab
`parse_payload` va imzo tekshiruvi almashtiriladi; qolgan qism
(`services.record_payment`: takrorlanmaslik, summa va hisobni tekshirish,
obunani faollashtirish) o'zgarmaydi. Kalitlar faqat .env da turadi.

Xabar: JSON `{"invoice_number", "amount", "currency", "transaction_id",
"timestamp"}`. Sarlavha `X-Signature`: tanadan olingan HMAC-SHA256 (hex), kalit
`BILLING_WEBHOOK_SECRETS` dagi shu xizmat kaliti.
"""

import hashlib
import hmac
import json
import time
from decimal import Decimal, InvalidOperation

from django.conf import settings
from django.http import Http404
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.response import Response

from . import services
from .models import SubscriptionInvoice, SubscriptionPayment


def sign(secret, body):
    return hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()


def parse_payload(body):
    try:
        data = json.loads(body)
        invoice_number = str(data["invoice_number"])
        transaction_id = str(data["transaction_id"]).strip()
        currency = str(data["currency"])
        timestamp = float(data["timestamp"])
        amount = Decimal(str(data["amount"]))
    except (ValueError, KeyError, TypeError, InvalidOperation):
        raise ValidationError({"detail": ["Xabar tuzilishi noto'g'ri."]})
    if not amount.is_finite() or not transaction_id or len(transaction_id) > 100:
        raise ValidationError({"detail": ["Xabar tuzilishi noto'g'ri."]})
    return invoice_number, amount, currency, transaction_id, timestamp


def handle_webhook(provider, request):
    secret = settings.BILLING_WEBHOOK_SECRETS.get(provider)
    if not secret:
        raise Http404()
    body = request.body
    signature = request.META.get("HTTP_X_SIGNATURE", "")
    if not hmac.compare_digest(sign(secret, body), signature):
        raise PermissionDenied("Imzo noto'g'ri.")
    invoice_number, amount, currency, transaction_id, timestamp = parse_payload(body)
    if abs(time.time() - timestamp) > settings.BILLING_WEBHOOK_TOLERANCE_SECONDS:
        raise PermissionDenied("Xabar eskirgan.")
    invoice = SubscriptionInvoice.objects.filter(number=invoice_number).first()
    if invoice is None:
        raise ValidationError({"invoice_number": ["Hisob topilmadi."]})
    _, created = services.record_payment(
        invoice=invoice,
        amount=amount,
        currency=currency,
        method=SubscriptionPayment.Method.ONLINE,
        external_id=transaction_id,
        provider=provider,
    )
    # Takroriy xabarga ham 200: xizmat qayta yuborishni to'xtatadi.
    return Response({"status": "ok", "created": created})
