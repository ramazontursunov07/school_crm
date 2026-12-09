from django.conf import settings
from django.db import models

from apps.organizations.models import Organization


class Notification(models.Model):
    """Ilova ichidagi bildirishnoma: tashkilot ichida bitta foydalanuvchiga.

    Email/SMS/push 8-bosqichda shu yozuvlar asosida yuboriladi.
    """

    organization = models.ForeignKey(Organization, on_delete=models.CASCADE, related_name="notifications")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="notifications")
    kind = models.CharField(max_length=40)
    title = models.CharField(max_length=200)
    body = models.CharField(max_length=500, blank=True)
    # Qaysi obyektga tegishli (frontend shu orqali sahifaga o'tkazadi): masalan lead / 15
    target_type = models.CharField(max_length=50, blank=True)
    target_id = models.PositiveBigIntegerField(null=True, blank=True)
    is_read = models.BooleanField(default=False)
    read_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        indexes = [
            models.Index(fields=["organization", "user", "is_read", "-created_at"], name="notif_user_unread_idx"),
        ]
        