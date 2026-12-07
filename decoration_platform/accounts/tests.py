import re

from django.core import mail
from django.test import TestCase, override_settings
from django.urls import reverse

from .models import PasswordResetOTP, User


@override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
class PasswordResetOTPTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("cli", password="OldPass123!", role="CLIENT", email="cli@example.com")

    def test_eye_toggle_partial_rendered_on_login_and_register(self):
        login = self.client.get(reverse("accounts:login")).content.decode()
        reg = self.client.get(reverse("accounts:register")).content.decode()
        self.assertIn("data-password-toggle", login)
        self.assertIn("data-password-toggle", reg)
        self.assertIn("eye-slash", login)
        self.assertIn("password-toggle", login)

    def test_forgot_password_link_on_login(self):
        c = self.client.get(reverse("accounts:login")).content.decode()
        self.assertIn("Forgot password?", c)
        self.assertIn(reverse("accounts:password_reset"), c)

    def test_request_sends_otp_to_registered_email(self):
        r = self.client.post(reverse("accounts:password_reset"), {"email": "cli@example.com"})
        self.assertEqual(r.status_code, 302)
        self.assertEqual(r.url, reverse("accounts:password_reset_verify"))
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn("cli@example.com", mail.outbox[0].to)
        otp = PasswordResetOTP.objects.get(user=self.user, used=False)
        m = re.search(r"code is: (\d{6})", mail.outbox[0].body)
        self.assertIsNotNone(m)
        # code is stored hashed, not in plain text
        self.assertNotIn(m.group(1), otp.code_hash)
        self.assertFalse(otp.used)

    def test_unknown_email_does_not_reveal_account(self):
        r = self.client.post(reverse("accounts:password_reset"), {"email": "nobody@example.com"})
        self.assertEqual(r.status_code, 302)  # same redirect; no info leak
        self.assertEqual(len(mail.outbox), 0)
        self.assertEqual(PasswordResetOTP.objects.count(), 0)

    def test_verify_resets_password_and_marks_used(self):
        self.client.post(reverse("accounts:password_reset"), {"email": "cli@example.com"})
        code = re.search(r"code is: (\d{6})", mail.outbox[0].body).group(1)
        r = self.client.post(reverse("accounts:password_reset_verify"),
                             {"code": code, "new_password1": "NewStrongPass123!", "new_password2": "NewStrongPass123!"})
        self.assertEqual(r.status_code, 302)
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password("NewStrongPass123!"))
        self.assertTrue(PasswordResetOTP.objects.get(user=self.user).used)
        # old password no longer works
        self.assertFalse(self.client.login(username="cli", password="OldPass123!"))
        self.assertTrue(self.client.login(username="cli", password="NewStrongPass123!"))

    def test_invalid_code_rejected_and_attempts_counted(self):
        self.client.post(reverse("accounts:password_reset"), {"email": "cli@example.com"})
        r = self.client.post(reverse("accounts:password_reset_verify"),
                             {"code": "000000", "new_password1": "NewStrongPass123!", "new_password2": "NewStrongPass123!"})
        self.assertEqual(r.status_code, 200)  # re-render with error
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password("OldPass123!"))  # unchanged
        self.assertEqual(PasswordResetOTP.objects.get(user=self.user).attempts, 1)
