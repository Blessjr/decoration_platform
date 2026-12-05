"""Phase B: unique email, consent history, data export and account deletion."""
import json
import re

from django.contrib.auth import get_user_model
from django.core import mail
from django.test import TestCase, override_settings
from django.urls import reverse

from . import privacy
from .consent import record
from .models import PolicyConsent

User = get_user_model()
PASSWORD = "Str0ng!pass99"


class UniqueEmailTests(TestCase):
    def test_registration_rejects_an_address_used_in_another_case(self):
        User.objects.create_user("taken", password=PASSWORD, email="taken@example.com")
        response = self.client.post(
            reverse("accounts:register"),
            {
                "username": "newcomer",
                "first_name": "New",
                "last_name": "Comer",
                "email": "TAKEN@example.com",
                "phone": "",
                "password1": PASSWORD,
                "password2": PASSWORD,
                "agree_terms": "on",
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "already exists")
        self.assertFalse(User.objects.filter(username="newcomer").exists())

    def test_profile_cannot_steal_another_accounts_address(self):
        me = User.objects.create_user("me", password=PASSWORD, email="me@example.com")
        User.objects.create_user("other", password=PASSWORD, email="other@example.com")
        self.client.force_login(me)

        response = self.client.post(
            reverse("accounts:profile"),
            {"first_name": "", "last_name": "", "email": "OTHER@example.com", "phone": ""},
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "already uses this email")
        me.refresh_from_db()
        self.assertEqual(me.email, "me@example.com")

    def test_keeping_your_own_address_is_allowed(self):
        me = User.objects.create_user("me2", password=PASSWORD, email="me2@example.com")
        self.client.force_login(me)
        response = self.client.post(
            reverse("accounts:profile"),
            {"first_name": "Me", "last_name": "Two", "email": "ME2@example.com", "phone": ""},
        )
        self.assertRedirects(response, reverse("accounts:profile"))
        me.refresh_from_db()
        self.assertEqual(me.first_name, "Me")


class ConsentTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            "consenting", password=PASSWORD, email="consent@example.com"
        )

    def test_registration_records_both_policies(self):
        self.client.post(
            reverse("accounts:register"),
            {
                "username": "fresh",
                "first_name": "Fresh",
                "last_name": "User",
                "email": "fresh@example.com",
                "phone": "",
                "password1": PASSWORD,
                "password2": PASSWORD,
                "agree_terms": "on",
            },
        )
        user = User.objects.get(username="fresh")
        kinds = set(PolicyConsent.objects.filter(user=user).values_list("kind", flat=True))
        self.assertEqual(kinds, {"terms", "privacy"})

    def test_profile_shows_history_and_asks_again_for_a_new_version(self):
        record(self.user, version="2025-01-01")
        self.client.force_login(self.user)

        page = self.client.get(reverse("accounts:profile"))
        self.assertContains(page, "2025-01-01")
        self.assertContains(page, "policies were updated")

        response = self.client.post(reverse("accounts:accept_policies"))
        self.assertRedirects(response, reverse("accounts:profile"))

        versions = set(
            PolicyConsent.objects.filter(user=self.user).values_list("version", flat=True)
        )
        self.assertEqual(len(versions), 2)  # old row kept, new version added
        page = self.client.get(reverse("accounts:profile"))
        self.assertNotContains(page, "policies were updated")


class DataExportTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            "exporter", password=PASSWORD, email="export@example.com", first_name="Ex"
        )

    def test_login_required(self):
        response = self.client.post(reverse("accounts:data_export"))
        self.assertEqual(response.status_code, 302)
        self.assertIn(reverse("accounts:login"), response["Location"])

    def test_export_is_a_json_attachment_with_the_users_own_data(self):
        self.client.force_login(self.user)
        response = self.client.post(reverse("accounts:data_export"))

        self.assertEqual(response.status_code, 200)
        self.assertIn("attachment;", response["Content-Disposition"])
        self.assertEqual(response["Content-Type"], "application/json; charset=utf-8")

        payload = json.loads(response.content)
        self.assertEqual(payload["account"]["email"], "export@example.com")
        self.assertIn("policy_acceptances", payload)
        self.assertNotIn("password", json.dumps(payload["account"]))

    def test_get_renders_the_explanation_page(self):
        self.client.force_login(self.user)
        response = self.client.get(reverse("accounts:data_export"))
        self.assertContains(response, "Download my data")


class AccountDeletionTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            "leaver", password=PASSWORD, email="leave@example.com", first_name="Lea"
        )

    def _request_deletion(self):
        return self.client.post(
            reverse("accounts:delete_account"),
            {"password": PASSWORD, "confirm": "on"},
        )

    def _confirm_url(self):
        body = mail.outbox[-1].body
        path = re.search(r"http://testserver(/accounts/privacy/delete/\S+/)", body).group(1)
        return path

    def test_wrong_password_sends_nothing(self):
        self.client.force_login(self.user)
        response = self.client.post(
            reverse("accounts:delete_account"),
            {"password": "not-the-password", "confirm": "on"},
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "password is not correct")
        self.assertEqual(len(mail.outbox), 0)

    def test_confirmation_email_anonymises_only_after_the_link_is_opened(self):
        self.client.force_login(self.user)
        response = self._request_deletion()
        self.assertRedirects(response, reverse("accounts:delete_account_sent"))
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, ["leave@example.com"])

        url = self._confirm_url()
        page = self.client.get(url)
        self.assertContains(page, "Confirm account deletion")

        self.user.refresh_from_db()
        self.assertTrue(self.user.is_active)  # still open until the final POST

        response = self.client.post(url)
        self.assertRedirects(response, reverse("core:home"), fetch_redirect_response=False)

        self.user.refresh_from_db()
        self.assertFalse(self.user.is_active)
        self.assertEqual(self.user.email, "")
        self.assertEqual(self.user.first_name, "")
        self.assertTrue(self.user.username.startswith("deleted-"))
        self.assertIsNotNone(self.user.deleted_at)
        self.assertFalse(self.user.has_usable_password())
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_link_for_another_account_is_rejected(self):
        other = User.objects.create_user("thief", password=PASSWORD, email="thief@example.com")
        token = privacy_token_for(self.user)
        self.client.force_login(other)
        response = self.client.get(reverse("accounts:delete_account_confirm", args=[token]))
        self.assertRedirects(response, reverse("accounts:delete_account"))
        other.refresh_from_db()
        self.assertTrue(other.is_active)

    def test_superusers_cannot_delete_themselves(self):
        admin = User.objects.create_superuser("boss", password=PASSWORD, email="boss@example.com")
        self.client.force_login(admin)
        response = self.client.get(reverse("accounts:delete_account"))
        self.assertRedirects(response, reverse("accounts:profile"))


def privacy_token_for(user):
    from . import emails

    return emails.make_deletion_token(user)


@override_settings(POLICY_VERSION="2026-12-05")
class LegalPageTests(TestCase):
    def test_policy_pages_render_with_the_version(self):
        for name in ("terms", "privacy", "cookies", "retention"):
            response = self.client.get(reverse(f"core:{name}"))
            self.assertEqual(response.status_code, 200, name)
            self.assertContains(response, "2026-12-05")
