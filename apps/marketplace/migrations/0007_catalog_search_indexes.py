from django.contrib.postgres.operations import TrigramExtension
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("marketplace", "0006_listingdailystat"),
    ]

    operations = [
        # Qidiruv uchun `pg_trgm` kerak (Postgres 13+ da DB egasi yarata oladi).
        TrigramExtension(),
        migrations.AddIndex(
            model_name="listing",
            index=models.Index(
                fields=["-published_at", "-id"],
                condition=models.Q(status="published"),
                name="listing_pub_newest_idx",
            ),
        ),
        migrations.AddIndex(
            model_name="listing",
            index=models.Index(
                fields=["price_from", "id"],
                condition=models.Q(status="published"),
                name="listing_pub_price_asc_idx",
            ),
        ),
        migrations.AddIndex(
            model_name="listing",
            index=models.Index(
                fields=["-price_from", "id"],
                condition=models.Q(status="published"),
                name="listing_pub_price_desc_idx",
            ),
        ),
        # `icontains` -> UPPER(col) LIKE UPPER('%q%'): indeks shu ifodaga qurilgan.
        # (Django'ning OpClass+UPPER ifodasi qavssiz SQL yaratadi, shuning uchun RunSQL.)
        migrations.RunSQL(
            sql=[
                "CREATE INDEX listing_title_trgm ON marketplace_listing USING gin ((UPPER(title)) gin_trgm_ops);",
                "CREATE INDEX listing_desc_trgm ON marketplace_listing USING gin ((UPPER(description)) gin_trgm_ops);",
                "CREATE INDEX listing_city_trgm ON marketplace_listing USING gin ((UPPER(city)) gin_trgm_ops);",
            ],
            reverse_sql=[
                "DROP INDEX IF EXISTS listing_title_trgm;",
                "DROP INDEX IF EXISTS listing_desc_trgm;",
                "DROP INDEX IF EXISTS listing_city_trgm;",
            ],
        ),
        migrations.AddIndex(
            model_name="promotion",
            index=models.Index(
                fields=["listing", "status", "ends_at"], name="promotion_listing_live_idx"
            ),
        ),
    ]
