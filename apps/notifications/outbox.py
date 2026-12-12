"""Chiquvchi email/SMS navbati: yuborilmaganini qayta urinadi, takroriy xabarni oldini oladi.

Tasdiqlash kodlari bu yerga YOZILMAYDI (darhol yuboriladi, saqlanmaydi). Navbat — eslatma va xabarnomalar uchun.
"""

import logging
from datetime import timedelta

from django.core.mail import send_mail
from django.db import IntegrityError, transaction
from django.utils import timezone

from . import sms
from .models import OutboxMessage

logger = logging.getLogger(__name__)

BACKOFF_MINUTES = (1, 5, 15, 60, 240)
MAX_ATTEMPTS = len(BACKOFF_MINUTES) + 1
PER_RECIPIENT_HOURLY = 20


def enqueue(*, channel, recipient, body, kind, subject="", organization=None, user=None, dedupe_key=None):
    """Navbatga qo'yadi. Qaytaradi: yozuv yoki None (takror, limit oshgan yoki manzil yo'q).
    Hech qachon xato ko'tarmaydi: xabar yuborilmasligi asosiy amalni to'xtatmasligi kerak."""
    recipient = (recipient or "").strip()
    if not recipient or not body or channel not in OutboxMessage.Channel.values:
        return None
    try:
        since = timezone.now() - timedelta(hours=1)
        if OutboxMessage.objects.filter(recipient=recipient, created_at__gte=since).count() >= PER_RECIPIENT_HOURLY:
            logger.warning("Outbox: soatlik limit oshdi (%s, %s).", kind, sms.mask(recipient))
            return None
        with transaction.atomic():
            return OutboxMessage.objects.create(
                channel=channel, recipient=recipient, subject=subject[:200], body=body[:sms.MAX_TEXT * 4],
                kind=kind[:40], organization=organization, user=user, dedupe_key=dedupe_key)
    except IntegrityError:  # dedupe_key band: shu xabar allaqachon navbatda/yuborilgan
        return None
    except Exception:  # noqa: BLE001
        logger.exception("Outbox: navbatga qo'yib bo'lmadi (%s).", kind)
        return None


def _deliver(message):
    if message.channel == OutboxMessage.Channel.SMS:
        try:
            sms.send_sms(message.recipient, message.body)
        except sms.SmsError:
            raise
        except Exception:  # noqa: BLE001
            logger.exception("Outbox: SMS yuborishda kutilmagan xato.")
            raise sms.SmsError("SMS yuborishda kutilmagan xato.", retryable=True)
    else:
        try:
            send_mail(message.subject or "School CRM", message.body, None, [message.recipient])
        except Exception:  # noqa: BLE001
            raise sms.SmsError("Email yuborilmadi.", retryable=True)


def _fail(message, error, now):
    Status = OutboxMessage.Status
    message.attempts += 1
    message.last_error = str(error)[:200]
    if error.retryable and message.attempts < MAX_ATTEMPTS:
        message.next_attempt_at = now + timedelta(minutes=BACKOFF_MINUTES[message.attempts - 1])
    else:
        message.status = Status.DEAD


def process_outbox(*, limit=100, now=None):
    """Vaqti kelgan xabarlarni yuboradi. Parallel ishga tushirilsa ham har xabar bir marta yuboriladi
    (qator qulflanadi, band qatorlar o'tkazib yuboriladi). Qaytaradi: {"sent", "retry", "dead"}."""
    now = now or timezone.now()
    stats = {"sent": 0, "retry": 0, "dead": 0}
    Status = OutboxMessage.Status
    done = set()
    for _ in range(limit):
        with transaction.atomic():
            message = (
                OutboxMessage.objects.select_for_update(skip_locked=True)
                .filter(status=Status.PENDING, next_attempt_at__lte=now).exclude(pk__in=done).order_by("id").first()
            )
            if message is None:
                break
            done.add(message.pk)
            try:
                _deliver(message)
            except sms.SmsError as error:
                _fail(message, error, now)
                stats["dead" if message.status == Status.DEAD else "retry"] += 1
            else:
                message.status, message.sent_at, message.last_error = Status.SENT, now, ""
                message.attempts += 1
                stats["sent"] += 1
            message.save()
    return stats


def purge_outbox(*, days=30, now=None):
    """Yuborilgan va o'lik xabarlarni (matn bilan) `days` kundan keyin o'chiradi."""
    cutoff = (now or timezone.now()) - timedelta(days=days)
    deleted, _ = OutboxMessage.objects.exclude(status=OutboxMessage.Status.PENDING).filter(
        created_at__lt=cutoff).delete()
    return deleted
