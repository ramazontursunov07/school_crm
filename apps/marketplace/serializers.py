from rest_framework import serializers

from .models import Listing


class ListingSerializer(serializers.ModelSerializer):
    class Meta:
        model = Listing
        fields = [
            "id", "kind", "title", "slug", "description", "region", "city",
            "address", "phone", "price_from", "currency", "status",
            "published_at", "moderation_note", "created_at", "updated_at",
        ]
        read_only_fields = [
            "id", "slug", "status", "published_at", "moderation_note",
            "created_at", "updated_at",
        ]

    def validate_price_from(self, value):
        if value is not None and value < 0:
            raise serializers.ValidationError("Narx manfiy bo'lishi mumkin emas.")
        return value

    def validate_title(self, value):
        value = value.strip()
        if len(value) < 3:
            raise serializers.ValidationError("Sarlavha kamida 3 belgi.")
        return value

    def validate(self, attrs):
        # Tur o'zgarmaydi: e'lon yaratilgach `kind` ni o'zgartirib bo'lmaydi.
        if self.instance is not None and "kind" in attrs and attrs["kind"] != self.instance.kind:
            raise serializers.ValidationError({"kind": "Tur o'zgartirilmaydi."})
        return attrs
