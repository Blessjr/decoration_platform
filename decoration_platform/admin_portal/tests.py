from django.test import TestCase
from django.urls import reverse

from accounts.models import User
from bookings.models import Review
from catalog.models import Service


class AdminPortalTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_user("adm", password="pw12345!x", role="ADMIN")
        self.root = User.objects.create_superuser("root", "r@x.com", "pw12345!x")
        self.owner = User.objects.create_user("own", password="pw12345!x", role="OWNER")
        self.cli = User.objects.create_user("cli", password="pw12345!x", role="CLIENT")

    def test_admin_creates_owner_account(self):
        self.client.force_login(self.admin)
        r = self.client.post(reverse("admin_portal:user_create"), {
            "username": "newowner", "first_name": "N", "last_name": "O", "email": "n@x.com", "role": "OWNER",
            "password1": "Str0ng!pass99", "password2": "Str0ng!pass99"})
        self.assertEqual(r.status_code, 302)
        self.assertEqual(User.objects.get(username="newowner").role, "OWNER")

    def test_non_superuser_admin_cannot_mint_admins(self):
        self.client.force_login(self.admin)
        self.client.post(reverse("admin_portal:user_create"), {
            "username": "sneaky", "first_name": "S", "last_name": "N", "email": "s@x.com", "role": "ADMIN",
            "password1": "Str0ng!pass99", "password2": "Str0ng!pass99"})
        self.assertFalse(User.objects.filter(username="sneaky").exists())
        self.client.post(reverse("admin_portal:user_set_role", args=[self.cli.pk]), {"role": "ADMIN"})
        self.cli.refresh_from_db()
        self.assertEqual(self.cli.role, "CLIENT")

    def test_change_role_and_deactivate(self):
        self.client.force_login(self.admin)
        self.client.post(reverse("admin_portal:user_set_role", args=[self.cli.pk]), {"role": "OWNER"})
        self.cli.refresh_from_db()
        self.assertEqual(self.cli.role, "OWNER")
        self.client.post(reverse("admin_portal:user_toggle", args=[self.cli.pk]))
        self.cli.refresh_from_db()
        self.assertFalse(self.cli.is_active)

    def test_deactivated_user_cannot_log_in(self):
        self.cli.is_active = False
        self.cli.save()
        self.assertFalse(self.client.login(username="cli", password="pw12345!x"))

    def test_cannot_deactivate_self_or_other_admins_without_superuser(self):
        self.client.force_login(self.admin)
        self.client.post(reverse("admin_portal:user_toggle", args=[self.admin.pk]))
        self.client.post(reverse("admin_portal:user_toggle", args=[self.root.pk]))
        self.admin.refresh_from_db(); self.root.refresh_from_db()
        self.assertTrue(self.admin.is_active and self.root.is_active)

    def test_superuser_counts_as_admin(self):
        self.client.force_login(self.root)
        self.assertEqual(self.client.get(reverse("admin_portal:dashboard")).status_code, 200)
        self.assertEqual(self.client.get(reverse("accounts:dashboard")).status_code, 302)

    def test_review_moderation(self):
        svc = Service.objects.create(name="S", description="d")
        rev = Review.objects.create(service=svc, client=self.cli, rating=1, comment="Spammy review text")
        self.client.force_login(self.admin)
        self.client.post(reverse("admin_portal:review_toggle", args=[rev.pk]))
        rev.refresh_from_db()
        self.assertFalse(rev.is_visible)
        self.client.post(reverse("admin_portal:review_delete", args=[rev.pk]))
        self.assertEqual(Review.objects.count(), 0)

    def test_owner_cannot_use_admin_actions(self):
        self.client.force_login(self.owner)
        self.client.post(reverse("admin_portal:user_set_role", args=[self.cli.pk]), {"role": "OWNER"})
        self.cli.refresh_from_db()
        self.assertEqual(self.cli.role, "CLIENT")
