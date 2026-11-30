from django.test import TestCase

from apps.audit.models import AuditLog


class AuditLogImmutabilityTests(TestCase):
    def setUp(self):
        self.entry = AuditLog.objects.create(action="test.created")

    def test_save_of_existing_entry_is_rejected(self):
        self.entry.action = "test.changed"
        with self.assertRaises(ValueError):
            self.entry.save()

    def test_instance_delete_is_rejected(self):
        with self.assertRaises(ValueError):
            self.entry.delete()

    def test_queryset_update_is_rejected(self):
        with self.assertRaises(ValueError):
            AuditLog.objects.filter(pk=self.entry.pk).update(action="x")

    def test_queryset_delete_is_rejected(self):
        with self.assertRaises(ValueError):
            AuditLog.objects.all().delete()

    def test_bulk_update_is_rejected(self):
        self.entry.action = "x"
        with self.assertRaises(ValueError):
            AuditLog.objects.bulk_update([self.entry], ["action"])

    def test_entry_is_unchanged_and_new_entries_still_work(self):
        AuditLog.objects.create(action="test.second")
        self.assertEqual(AuditLog.objects.count(), 2)
        self.entry.refresh_from_db()
        self.assertEqual(self.entry.action, "test.created")
