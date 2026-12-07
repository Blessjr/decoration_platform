from django.test import TestCase
from django.urls import reverse

from accounts.models import User
from core.models import AuditLog


class AuditLogTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_user("a", password="x12345678!", role="ADMIN", is_superuser=True)
        self.cli = User.objects.create_user("c", password="x12345678!", role="CLIENT", email="c@x.com")

    def test_role_change_is_audited(self):
        self.client.force_login(self.admin)
        r = self.client.post(reverse("admin_portal:user_set_role", args=[self.cli.pk]), {"role": "OWNER"})
        self.assertEqual(r.status_code, 302)
        self.cli.refresh_from_db()
        self.assertEqual(self.cli.role, "OWNER")
        entry = AuditLog.objects.filter(action="user.role_change").first()
        self.assertIsNotNone(entry)
        self.assertEqual(entry.actor, self.admin)
        self.assertIn("OWNER", entry.summary)

    def test_deactivate_is_audited(self):
        self.client.force_login(self.admin)
        self.client.post(reverse("admin_portal:user_toggle", args=[self.cli.pk]))
        self.cli.refresh_from_db()
        self.assertFalse(self.cli.is_active)
        self.assertTrue(AuditLog.objects.filter(action="user.deactivate").exists())

    def test_only_admins_see_audit_log(self):
        self.client.force_login(self.cli)
        self.assertEqual(self.client.get(reverse("admin_portal:audit_log")).status_code, 302)
        self.client.force_login(self.admin)
        self.assertEqual(self.client.get(reverse("admin_portal:audit_log")).status_code, 200)


class UserDeleteTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_user("a", password="x12345678!", role="ADMIN", is_superuser=True)
        self.cli = User.objects.create_user("c", password="x12345678!", role="CLIENT", email="c@x.com")

    def test_admin_can_delete_user_and_it_is_audited(self):
        from core.models import AuditLog
        self.client.force_login(self.admin)
        r = self.client.post(reverse("admin_portal:user_delete", args=[self.cli.pk]))
        self.assertEqual(r.status_code, 302)
        self.assertFalse(User.objects.filter(pk=self.cli.pk).exists())
        self.assertTrue(AuditLog.objects.filter(action="user.delete").exists())

    def test_cannot_delete_self(self):
        self.client.force_login(self.admin)
        self.client.post(reverse("admin_portal:user_delete", args=[self.admin.pk]))
        self.assertTrue(User.objects.filter(pk=self.admin.pk).exists())

    def test_non_admin_cannot_delete(self):
        self.client.force_login(self.cli)
        self.client.post(reverse("admin_portal:user_delete", args=[self.admin.pk]))
        self.assertTrue(User.objects.filter(pk=self.admin.pk).exists())
