import time

import pyotp
from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.hashers import make_password
from django.core import mail
from django.test import TestCase, override_settings
from django.urls import reverse

from . import emails

User = get_user_model()
PASSWORD = "Str0ng!pass99"


class LoginThrottleTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            "cli", password=PASSWORD, role="CLIENT", email="cli@example.com", email_verified=True
        )

    def _fail(self, times=1, username="cli"):
        url = reverse("accounts:login")
        for _ in range(times):
            self.client.post(url, {"username": username, "password": "definitely-wrong"})

    def test_lockout_after_repeated_failures(self):
        self._fail(5)
        response = self.client.post(
            reverse("accounts:login"), {"username": "cli", "password": PASSWORD}
        )
        self.assertEqual(response.status_code, 429)
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_success_before_limit_is_allowed(self):
        self._fail(4)
        response = self.client.post(
            reverse("accounts:login"), {"username": "cli", "password": PASSWORD}
        )
        self.assertRedirects(response, reverse("accounts:dashboard"), fetch_redirect_response=False)

    def test_success_clears_the_counter(self):
        self._fail(4)
        self.client.post(reverse("accounts:login"), {"username": "cli", "password": PASSWORD})
        self.client.logout()
        self._fail(4)
        response = self.client.post(
            reverse("accounts:login"), {"username": "cli", "password": PASSWORD}
        )
        self.assertRedirects(response, reverse("accounts:dashboard"), fetch_redirect_response=False)

    def test_unknown_username_cannot_lock_out_a_real_account(self):
        self._fail(5, username="ghost")
        response = self.client.post(
            reverse("accounts:login"), {"username": "cli", "password": PASSWORD}
        )
        self.assertRedirects(response, reverse("accounts:dashboard"), fetch_redirect_response=False)


@override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
class PasswordResetTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            "cli", password=PASSWORD, email="cli@example.com", email_verified=True
        )

    def test_reset_link_changes_the_password(self):
        response = self.client.post(reverse("accounts:password_reset"), {"email": "cli@example.com"})
        self.assertRedirects(response, reverse("accounts:password_reset_done"))
        self.assertEqual(len(mail.outbox), 1)

        body = mail.outbox[0].body
        path = body.split("http://testserver", 1)[1].split()[0]
        response = self.client.get(path, follow=True)
        self.assertEqual(response.status_code, 200)

        new_password = "N3w!Passw0rd2026"
        response = self.client.post(
            response.redirect_chain[-1][0],
            {"new_password1": new_password, "new_password2": new_password},
        )
        self.assertRedirects(response, reverse("accounts:password_reset_complete"))
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password(new_password))

    def test_unknown_email_gets_the_same_response(self):
        response = self.client.post(reverse("accounts:password_reset"), {"email": "nobody@example.com"})
        self.assertRedirects(response, reverse("accounts:password_reset_done"))
        self.assertEqual(len(mail.outbox), 0)

    def test_reset_requests_are_rate_limited(self):
        for _ in range(5):
            self.client.post(reverse("accounts:password_reset"), {"email": "cli@example.com"})
        self.assertEqual(len(mail.outbox), 5)
        self.client.post(reverse("accounts:password_reset"), {"email": "cli@example.com"})
        self.assertEqual(len(mail.outbox), 5)


@override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
class EmailVerificationTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            "cli", password=PASSWORD, email="cli@example.com", email_verified=False
        )

    def test_token_marks_the_address_verified(self):
        token = emails.make_token(self.user)
        response = self.client.get(reverse("accounts:verify_email", args=[token]))
        self.assertEqual(response.status_code, 302)
        self.user.refresh_from_db()
        self.assertTrue(self.user.email_verified)

    def test_tampered_token_is_rejected(self):
        response = self.client.get(reverse("accounts:verify_email", args=["not-a-real-token"]))
        self.assertEqual(response.status_code, 400)
        self.user.refresh_from_db()
        self.assertFalse(self.user.email_verified)

    def test_token_for_an_old_address_is_rejected(self):
        token = emails.make_token(self.user)
        self.user.email = "changed@example.com"
        self.user.save(update_fields=["email"])
        response = self.client.get(reverse("accounts:verify_email", args=[token]))
        self.assertEqual(response.status_code, 400)
        self.user.refresh_from_db()
        self.assertFalse(self.user.email_verified)

    def test_resend_is_rate_limited(self):
        self.client.force_login(self.user)
        url = reverse("accounts:resend_verification")
        for _ in range(3):
            self.client.post(url, {"next": reverse("accounts:profile")})
        self.assertEqual(len(mail.outbox), 3)
        self.client.post(url, {"next": reverse("accounts:profile")})
        self.assertEqual(len(mail.outbox), 3)

    @override_settings(REQUIRE_EMAIL_VERIFICATION=True)
    def test_unverified_user_is_redirected_to_the_notice(self):
        self.client.force_login(self.user)
        response = self.client.get(reverse("client_portal:dashboard"))
        self.assertRedirects(response, reverse("accounts:email_verification_notice"))

    @override_settings(REQUIRE_EMAIL_VERIFICATION=True)
    def test_verified_user_reaches_the_dashboard(self):
        self.user.email_verified = True
        self.user.save(update_fields=["email_verified"])
        self.client.force_login(self.user)
        response = self.client.get(reverse("client_portal:dashboard"))
        self.assertEqual(response.status_code, 200)


class TwoFactorTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            "owner1", password=PASSWORD, role="OWNER", email="owner@example.com", email_verified=True
        )
        self.login_url = reverse("accounts:login")
        self.setup_url = reverse("accounts:totp_setup")

    def _enable(self):
        self.client.force_login(self.user)
        self.client.get(self.setup_url)
        secret = self.client.session["_totp_pending_secret"]
        response = self.client.post(self.setup_url, {"code": pyotp.TOTP(secret).now()})
        self.assertRedirects(response, reverse("accounts:profile"))
        self.client.logout()
        self.user.refresh_from_db()
        return secret

    def test_enrolment_then_login_requires_a_code(self):
        secret = self._enable()
        self.assertTrue(self.user.totp_enabled)

        response = self.client.post(self.login_url, {"username": "owner1", "password": PASSWORD})
        self.assertRedirects(response, reverse("accounts:two_factor"))
        self.assertNotIn("_auth_user_id", self.client.session)

        response = self.client.post(
            reverse("accounts:two_factor"), {"code": pyotp.TOTP(secret).now()}
        )
        self.assertRedirects(response, reverse("accounts:dashboard"), fetch_redirect_response=False)
        self.assertIn("_auth_user_id", self.client.session)

    def test_invalid_code_does_not_sign_in(self):
        secret = self._enable()
        self.client.post(self.login_url, {"username": "owner1", "password": PASSWORD})
        response = self.client.post(
            reverse("accounts:two_factor"),
            {"code": pyotp.TOTP(secret).at(time.time() - 120)},
        )
        self.assertEqual(response.status_code, 200)
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_challenge_expires(self):
        secret = self._enable()
        self.client.post(self.login_url, {"username": "owner1", "password": PASSWORD})
        session = self.client.session
        session["_otp_started"] = time.time() - 10_000
        session.save()
        response = self.client.post(
            reverse("accounts:two_factor"), {"code": pyotp.TOTP(secret).now()}
        )
        self.assertRedirects(response, reverse("accounts:login"))
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_disable_requires_password_and_code(self):
        secret = self._enable()
        self.client.force_login(self.user)
        response = self.client.post(
            reverse("accounts:totp_disable"),
            {"password": "wrong-password", "code": pyotp.TOTP(secret).now()},
        )
        self.assertRedirects(response, self.setup_url)
        self.user.refresh_from_db()
        self.assertTrue(self.user.totp_enabled)

        response = self.client.post(
            reverse("accounts:totp_disable"),
            {"password": PASSWORD, "code": pyotp.TOTP(secret).now()},
        )
        self.assertRedirects(response, reverse("accounts:profile"))
        self.user.refresh_from_db()
        self.assertFalse(self.user.totp_enabled)
        self.assertEqual(self.user.totp_secret, "")

    @override_settings(REQUIRE_STAFF_2FA=True)
    def test_staff_must_enrol_before_using_the_dashboard(self):
        self.client.force_login(self.user)
        response = self.client.get(reverse("owner_portal:dashboard"))
        self.assertRedirects(response, self.setup_url)
        self.assertEqual(self.client.get(reverse("accounts:profile")).status_code, 200)

    @override_settings(REQUIRE_STAFF_2FA=True)
    def test_privileged_user_cannot_disable_required_two_factor(self):
        secret = self._enable()
        self.client.force_login(self.user)
        self.client.post(
            reverse("accounts:totp_disable"),
            {"password": PASSWORD, "code": pyotp.TOTP(secret).now()},
        )
        self.user.refresh_from_db()
        self.assertTrue(self.user.totp_enabled)


class PasswordPolicyTests(TestCase):
    def test_argon2_is_the_default_hasher(self):
        self.assertTrue(make_password("something-long").startswith("argon2$"))

    def test_change_password_form_rejects_short_passwords(self):
        user = User.objects.create_user("cli", password=PASSWORD, email="cli@example.com")
        self.client.force_login(user)
        response = self.client.post(
            reverse("accounts:password_change"),
            {"old_password": PASSWORD, "new_password1": "short", "new_password2": "short"},
        )
        self.assertEqual(response.status_code, 200)
        user.refresh_from_db()
        self.assertTrue(user.check_password(PASSWORD))

    def test_change_password_updates_the_credential(self):
        user = User.objects.create_user("cli", password=PASSWORD, email="cli@example.com")
        self.client.force_login(user)
        new_password = "An0ther!Passw0rd"
        response = self.client.post(
            reverse("accounts:password_change"),
            {"old_password": PASSWORD, "new_password1": new_password, "new_password2": new_password},
        )
        self.assertRedirects(response, reverse("accounts:password_change_done"))
        user.refresh_from_db()
        self.assertTrue(user.check_password(new_password))


@override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
class EmailFlowEndToEndTests(TestCase):
    """Walk the flows the way a user does: submit form -> read email -> follow its link."""

    REGISTER = {
        "username": "newbie", "first_name": "New", "last_name": "Client",
        "email": "newbie@example.com", "phone": "+1 555 0100",
        "password1": "Epic!Passw0rd2026", "password2": "Epic!Passw0rd2026",
        "agree_terms": "on",
    }

    def _link_from(self, message):
        self.assertIn("http://testserver", message.body)
        return message.body.split("http://testserver", 1)[1].split()[0]

    @override_settings(REQUIRE_EMAIL_VERIFICATION=True)
    def test_registration_email_link_verifies_the_account(self):
        response = self.client.post(reverse("accounts:register"), self.REGISTER)
        self.assertRedirects(response, reverse("accounts:dashboard"), fetch_redirect_response=False)

        self.assertEqual(len(mail.outbox), 1)
        message = mail.outbox[0]
        self.assertEqual(message.to, ["newbie@example.com"])
        self.assertIn("Verify your email", message.subject)

        user = User.objects.get(username="newbie")
        self.assertFalse(user.email_verified)
        # Unverified accounts are held at the notice page while enforcement is on.
        self.assertRedirects(
            self.client.get(reverse("client_portal:dashboard")),
            reverse("accounts:email_verification_notice"),
        )

        response = self.client.get(self._link_from(message), follow=True)
        self.assertEqual(response.status_code, 200)
        user.refresh_from_db()
        self.assertTrue(user.email_verified)
        self.assertEqual(self.client.get(reverse("client_portal:dashboard")).status_code, 200)

    @override_settings(EMAIL_VERIFICATION_MAX_AGE=-1)
    def test_expired_verification_link_is_rejected(self):
        user = User.objects.create_user("late", password=PASSWORD, email="late@example.com", email_verified=False)
        token = emails.make_token(user)
        response = self.client.get(reverse("accounts:verify_email", args=[token]))
        self.assertEqual(response.status_code, 400)
        user.refresh_from_db()
        self.assertFalse(user.email_verified)

    @override_settings(
        EMAIL_BACKEND="django.core.mail.backends.smtp.EmailBackend",
        EMAIL_HOST="127.0.0.1", EMAIL_PORT=1, EMAIL_USE_TLS=False, EMAIL_TIMEOUT=2,
    )
    def test_resend_reports_smtp_failure_instead_of_claiming_success(self):
        user = User.objects.create_user("broken", password=PASSWORD, email="broken@example.com", email_verified=False)
        self.client.force_login(user)
        response = self.client.post(
            reverse("accounts:resend_verification"), {"next": reverse("accounts:profile")}, follow=True
        )
        self.assertContains(response, "could not send the verification email")

    def test_reset_email_carries_the_configured_sender(self):
        user = User.objects.create_user("send", password=PASSWORD, email="send@example.com", email_verified=True)
        self.client.post(reverse("accounts:password_reset"), {"email": user.email})
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].from_email, settings.DEFAULT_FROM_EMAIL)
        self.assertIn("/accounts/password-reset/", mail.outbox[0].body)
