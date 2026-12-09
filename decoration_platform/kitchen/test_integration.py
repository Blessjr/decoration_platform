from django.test import TestCase
from django.urls import reverse

from accounts.models import User


class SharedDashboardKitchenIntegrationTests(TestCase):
    def test_client_owner_admin_sidebar_global_back_and_role_dispatch(self):
        shared_dashboards = [
            ("CLIENT", reverse("client_portal:dashboard"), reverse("kitchen:client_dashboard"), "clientcustomer"),
            ("OWNER", reverse("owner_portal:dashboard"), reverse("kitchen:owner_dashboard"), "kitchenowner"),
            ("ADMIN", reverse("admin_portal:dashboard"), reverse("kitchen:admin_dashboard"), "kitchenadmin"),
        ]
        for role, shared_url, kitchen_url, username in shared_dashboards:
            with self.subTest(role=role):
                user = User.objects.create_user(username=username, password="x12345678!", role=role, email=f"{username}@example.com", is_superuser=role == "ADMIN")
                self.client.force_login(user)
                response = self.client.get(shared_url)
                self.assertEqual(response.status_code, 200)
                content = response.content.decode(); self.assertIn("Imma's Exotic Kitchen", content); self.assertIn("Back", content); self.assertIn(reverse("kitchen:kitchen_dispatch"), content); self.assertRegex(content, r"back-navigation(?:\.[a-f0-9]+)?\.js")
                dispatched = self.client.get(reverse("kitchen:kitchen_dispatch"))
                self.assertRedirects(dispatched, kitchen_url, fetch_redirect_response=False)
                kitchen = self.client.get(kitchen_url); self.assertEqual(kitchen.status_code, 200); self.assertIn("Back", kitchen.content.decode())
                self.client.logout()

    def test_standalone_kitchen_home_is_retired_but_module_pages_remain(self):
        response = self.client.get(reverse("kitchen:landing"))
        self.assertRedirects(response, reverse("core:home"), fetch_redirect_response=False); self.assertEqual(self.client.get(reverse("kitchen:menu")).status_code, 200); self.assertIn("Back", self.client.get(reverse("kitchen:menu")).content.decode())
