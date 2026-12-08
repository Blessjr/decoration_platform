"""Smoke tests: every page renders for the right role, and the three dashboards are isolated."""
from datetime import timedelta
import io
from io import StringIO

from django.core.exceptions import ImproperlyConfigured
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.db import connection
from django.core.management.base import CommandError
from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from PIL import Image
import tempfile

from accounts.models import ThrottleCounter, User
from bookings.models import Booking, Review
from catalog.models import PortfolioItem, Service, ServiceCategory
from chatbot.models import FAQ
from config.production import email_warning, enforce_production_settings, production_errors
from core.audit_chain import verify_audit_chain
from core.models import AuditLog

MEDIA = tempfile.mkdtemp()


def png_file(name="x.png"):
    buf = io.BytesIO()
    Image.new("RGB", (20, 20), "red").save(buf, "PNG")
    return SimpleUploadedFile(name, buf.getvalue(), content_type="image/png")


@override_settings(MEDIA_ROOT=MEDIA)
class BaseCase(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.client_user = User.objects.create_user("cli", password="pw12345!x", role="CLIENT", first_name="Cli", email="c@x.com")
        cls.owner = User.objects.create_user("own", password="pw12345!x", role="OWNER", first_name="Own", email="o@x.com")
        cls.admin = User.objects.create_user("adm", password="pw12345!x", role="ADMIN")
        cls.cat = ServiceCategory.objects.create(name="Weddings")
        cls.service = Service.objects.create(name="Hall Deco", category=cls.cat, description="Nice", starting_price=1000)
        cls.booking = Booking.objects.create(client=cls.client_user, service=cls.service,
                                             event_date=timezone.localdate() + timedelta(days=5), event_location="Yaoundé")
        FAQ.objects.create(question="Do you travel?", answer="Yes we travel.")

    def login(self, user):
        self.client.force_login(user)


class SmokeTests(BaseCase):
    def test_public_pages(self):
        for name, args in [("core:home", []), ("core:about", []), ("core:contact", []), ("core:reviews", []),
                           ("catalog:services", []), ("catalog:gallery", []), ("catalog:detail", [self.service.pk]),
                           ("accounts:login", []), ("accounts:register", [])]:
            r = self.client.get(reverse(name, args=args))
            self.assertEqual(r.status_code, 200, name)

    def test_home_uses_featured_portfolio_photo_when_no_hero_is_set(self):
        featured = PortfolioItem.objects.create(
            title="Featured", media_type=PortfolioItem.MediaType.IMAGE,
            media_file=png_file("featured.png"), is_featured=True,
        )

        response = self.client.get(reverse("core:home"))

        self.assertEqual(response.context["hero_portfolio"], featured)
        self.assertContains(response, 'class="hero-visual"')
        self.assertContains(response, f'src="{featured.cover_url}"')

    def test_client_pages(self):
        self.login(self.client_user)
        for name, args in [("client_portal:dashboard", []), ("client_portal:booking_list", []),
                           ("client_portal:booking_detail", [self.booking.pk]),
                           ("client_portal:booking_create", [self.service.pk]), ("client_portal:my_reviews", []),
                           ("client_portal:review_create", [self.service.pk]), ("core:notifications", []),
                           ("accounts:profile", [])]:
            self.assertEqual(self.client.get(reverse(name, args=args)).status_code, 200, name)

    def test_owner_pages(self):
        self.login(self.owner)
        for name, args in [("owner_portal:dashboard", []), ("owner_portal:booking_list", []),
                           ("owner_portal:booking_detail", [self.booking.pk]), ("owner_portal:calendar", []),
                           ("owner_portal:service_list", []), ("owner_portal:service_create", []),
                           ("owner_portal:service_edit", [self.service.pk]), ("owner_portal:portfolio_list", []),
                           ("owner_portal:reviews", []), ("owner_portal:branding", []),
                           ("chatbot:manage", []), ("chatbot:conversations", []), ("core:notifications", []),
                           ("accounts:profile", [])]:
            self.assertEqual(self.client.get(reverse(name, args=args)).status_code, 200, name)

    def test_admin_pages(self):
        self.login(self.admin)
        for name, args in [("admin_portal:dashboard", []), ("admin_portal:user_list", []),
                           ("admin_portal:user_create", []), ("admin_portal:booking_list", []),
                           ("admin_portal:review_list", []), ("chatbot:manage", []), ("core:notifications", []),
                           ("accounts:profile", [])]:
            self.assertEqual(self.client.get(reverse(name, args=args)).status_code, 200, name)


class SecurityHeaderTests(BaseCase):
    def test_public_pages_send_strict_csp_and_companion_headers(self):
        response = self.client.get(reverse("core:home"))
        csp = response.headers["Content-Security-Policy"]
        self.assertIn("script-src 'self'", csp)
        self.assertIn("frame-ancestors 'none'", csp)
        self.assertIn("object-src 'none'", csp)
        self.assertEqual(
            response.headers["Cross-Origin-Resource-Policy"], "same-origin"
        )
        self.assertIn("camera=()", response.headers["Permissions-Policy"])


@override_settings(STAFF_SESSION_IDLE_SECONDS=60)
class StaffSessionTimeoutTests(TestCase):
    def test_idle_staff_session_is_logged_out(self):
        root = User.objects.create_superuser("root", "root@example.com", "pw12345!x")
        self.client.force_login(root)
        session = self.client.session
        session["_staff_last_seen"] = timezone.now().timestamp() - 120
        session.save()

        response = self.client.get(reverse("admin_portal:dashboard"))

        self.assertEqual(response.status_code, 302)
        self.assertIn("/accounts/login/", response["Location"])


class AuditSignalTests(TestCase):
    def test_sign_in_and_failed_sign_in_are_audited(self):
        User.objects.create_user("audited", password="pw12345!x")

        self.assertTrue(self.client.login(username="audited", password="pw12345!x"))
        self.assertTrue(
            AuditLog.objects.filter(action="auth.login", actor__username="audited").exists()
        )

        self.client.logout()
        self.assertFalse(self.client.login(username="audited", password="wrong"))
        self.assertTrue(AuditLog.objects.filter(action="auth.login_failed").exists())

    def test_audit_entries_cannot_be_edited(self):
        entry = AuditLog.objects.create(action="test", summary="original")
        entry.summary = "changed"
        with self.assertRaises(ValueError):
            entry.save()
        with self.assertRaises(ValueError):
            AuditLog.objects.filter(pk=entry.pk).update(summary="changed")


class IsolationTests(BaseCase):
    def test_anonymous_redirected_to_login(self):
        for name in ["client_portal:dashboard", "owner_portal:dashboard", "admin_portal:dashboard"]:
            r = self.client.get(reverse(name))
            self.assertEqual(r.status_code, 302)
            self.assertIn("/accounts/login/", r["Location"])

    def test_client_cannot_enter_owner_or_admin(self):
        self.login(self.client_user)
        for name in ["owner_portal:dashboard", "owner_portal:branding", "admin_portal:dashboard", "chatbot:manage"]:
            self.assertEqual(self.client.get(reverse(name)).status_code, 302, name)

    def test_owner_cannot_enter_admin_or_client(self):
        self.login(self.owner)
        self.assertEqual(self.client.get(reverse("admin_portal:dashboard")).status_code, 302)
        self.assertEqual(self.client.get(reverse("client_portal:dashboard")).status_code, 302)

    def test_login_redirects_each_role_to_own_dashboard(self):
        for user, target in [(self.client_user, "client_portal:dashboard"), (self.owner, "owner_portal:dashboard"),
                             (self.admin, "admin_portal:dashboard")]:
            self.login(user)
            r = self.client.get(reverse("accounts:dashboard"))
            self.assertRedirects(r, reverse(target), fetch_redirect_response=False)

    def test_public_signup_only_creates_client(self):
        self.client.post(reverse("accounts:register"), {
            "username": "newbie", "first_name": "N", "last_name": "B", "email": "n@x.com",
            "password1": "Str0ng!pass99", "password2": "Str0ng!pass99", "role": "OWNER", "is_superuser": "on", "agree_terms": "on"})
        u = User.objects.get(username="newbie")
        self.assertEqual(u.role, "CLIENT")
        self.assertFalse(u.is_superuser)

    def test_owner_actions_need_post_and_owner_role(self):
        self.login(self.client_user)
        r = self.client.post(reverse("owner_portal:booking_decide", args=[self.booking.pk]), {"action": "accept"})
        self.assertEqual(r.status_code, 302)
        self.booking.refresh_from_db()
        self.assertEqual(self.booking.status, "PENDING")


class BrandingTests(BaseCase):
    def test_owner_changes_name_color_and_logo(self):
        self.login(self.owner)
        data = {"site_name": "Royal Touch", "tagline": "Luxury events", "brand_color": "#112233",
                "about_text": "About", "chatbot_enabled": "on", "chatbot_welcome": "Hi!", "logo": png_file("logo.png")}
        r = self.client.post(reverse("owner_portal:branding"), data)
        self.assertEqual(r.status_code, 302)
        home = self.client.get(reverse("core:home")).content.decode()
        self.assertIn("Royal Touch", home)
        self.assertIn("#112233", home)
        self.assertIn("branding/logo", home)

    def test_invalid_color_rejected(self):
        self.login(self.owner)
        r = self.client.post(reverse("owner_portal:branding"), {"site_name": "X", "brand_color": "red", "about_text": "a",
                                                                "chatbot_welcome": "Hi"})
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "hex color")

    def test_client_cannot_change_branding(self):
        self.login(self.client_user)
        self.client.post(reverse("owner_portal:branding"), {"site_name": "Hacked", "brand_color": "#000000",
                                                            "about_text": "a", "chatbot_welcome": "Hi"})
        self.assertNotIn("Hacked", self.client.get(reverse("core:home")).content.decode())


class PortfolioTests(BaseCase):
    def test_owner_publishes_photo_snapshot_and_video_link(self):
        self.login(self.owner)
        url = reverse("owner_portal:portfolio_list")
        r = self.client.post(url, {"title": "Wedding", "media_type": "IMAGE", "media_file": png_file("a.png"), "is_published": "on"})
        self.assertEqual(r.status_code, 302)
        self.client.post(url, {"title": "At work", "media_type": "SNAPSHOT", "media_file": png_file("b.png"), "is_published": "on"})
        self.client.post(url, {"title": "Reel", "media_type": "VIDEO", "video_url": "https://youtu.be/dQw4w9WgXcQ", "is_published": "on"})
        self.assertEqual(PortfolioItem.objects.count(), 3)
        gallery = self.client.get(reverse("catalog:gallery")).content.decode()
        self.assertIn("Wedding", gallery)
        self.assertIn("youtube.com/embed/dQw4w9WgXcQ", gallery)

    def test_fake_image_and_wrong_extension_rejected(self):
        self.login(self.owner)
        url = reverse("owner_portal:portfolio_list")
        bad = SimpleUploadedFile("evil.png", b"not an image", content_type="image/png")
        self.client.post(url, {"title": "Bad", "media_type": "IMAGE", "media_file": bad, "is_published": "on"})
        exe = SimpleUploadedFile("run.exe", b"MZ", content_type="application/octet-stream")
        self.client.post(url, {"title": "Exe", "media_type": "IMAGE", "media_file": exe, "is_published": "on"})
        self.assertEqual(PortfolioItem.objects.count(), 0)

    def test_hidden_item_not_public(self):
        PortfolioItem.objects.create(title="Secret", media_type="IMAGE", is_published=False)
        self.assertNotIn("Secret", self.client.get(reverse("catalog:gallery")).content.decode())


class ProductionSettingsGuardTests(SimpleTestCase):
    """The guard must block every development default and accept a real config."""

    def settings_kwargs(self, **overrides):
        values = {
            "secret_key": "s" * 64,
            "allowed_hosts": ["example.com", "www.example.com"],
            "database_engine": "django.db.backends.postgresql",
            "allow_sqlite": False,
        }
        values.update(overrides)
        return values

    def test_configured_production_passes(self):
        self.assertEqual(production_errors(**self.settings_kwargs()), [])
        enforce_production_settings(**self.settings_kwargs())  # must not raise

    def test_dev_secret_key_rejected(self):
        errors = production_errors(**self.settings_kwargs(secret_key="dev-only-change-this-secret-key-please"))
        self.assertEqual(len(errors), 1)
        self.assertIn("SECRET_KEY", errors[0])

    def test_short_secret_key_rejected(self):
        errors = production_errors(**self.settings_kwargs(secret_key="too-short-secret"))
        self.assertTrue(any("50" in e for e in errors))

    def test_local_only_allowed_hosts_rejected(self):
        errors = production_errors(**self.settings_kwargs(allowed_hosts=["127.0.0.1", "localhost", "testserver"]))
        self.assertTrue(any("ALLOWED_HOSTS" in e for e in errors))

    def test_wildcard_allowed_hosts_rejected_even_beside_real_host(self):
        errors = production_errors(**self.settings_kwargs(allowed_hosts=["example.com", "*"]))
        self.assertTrue(any("'*'" in e for e in errors))

    def test_sqlite_rejected_without_opt_in(self):
        errors = production_errors(**self.settings_kwargs(database_engine="django.db.backends.sqlite3"))
        self.assertTrue(any("DATABASE_URL" in e for e in errors))

    def test_sqlite_allowed_with_explicit_opt_in(self):
        errors = production_errors(**self.settings_kwargs(database_engine="django.db.backends.sqlite3", allow_sqlite=True))
        self.assertEqual(errors, [])

    def test_enforce_reports_every_problem_at_once(self):
        with self.assertRaises(ImproperlyConfigured) as ctx:
            enforce_production_settings(
                secret_key="dev-only-change-this-secret-key-please",
                allowed_hosts=["localhost"],
                database_engine="django.db.backends.sqlite3",
                allow_sqlite=False,
            )
        message = str(ctx.exception)
        self.assertIn("SECRET_KEY", message)
        self.assertIn("ALLOWED_HOSTS", message)
        self.assertIn("DATABASE_URL", message)

    def test_console_email_backend_warns(self):
        self.assertIn("EMAIL_BACKEND", email_warning("django.core.mail.backends.console.EmailBackend"))
        self.assertIn("EMAIL_BACKEND", email_warning("django.core.mail.backends.locmem.EmailBackend"))

    def test_smtp_email_backend_is_quiet(self):
        self.assertIsNone(email_warning("django.core.mail.backends.smtp.EmailBackend"))


class SeedManifestImageTests(TestCase):
    """The seeder must prefer the crawled photos under SEED_MEDIA_ROOT and fall back to
    the generated gradient when a file is missing, so tests stay hermetic."""

    def test_seeder_source_references_real_image_helper(self):
        from django.conf import settings

        source = (settings.BASE_DIR / "core" / "management" / "commands" / "seed_demo.py").read_text()
        self.assertIn("def real_image(", source)
        self.assertIn("SEED_MEDIA_ROOT", source)
        # The gradient generator must survive as the fallback path.
        self.assertIn("def make_image(", source)

    def test_real_image_reads_from_seed_media_root(self):
        from django.conf import settings

        from core.management.commands.seed_demo import real_image

        # A file that does not exist must fall back, not raise.
        with override_settings(SEED_MEDIA_ROOT=settings.BASE_DIR / "does-not-exist"):
            img = real_image("hero/hero_ballroom.jpg", seed=7)
            self.assertEqual(img.format, "JPEG")

        # A real crawled file must be opened from disk.
        with override_settings(SEED_MEDIA_ROOT=settings.BASE_DIR / "assets" / "media"):
            img = real_image("hero/hero_ballroom.jpg", seed=7)
            self.assertIsNotNone(img)
            self.assertGreaterEqual(img.width, 1000)

    @override_settings(MEDIA_ROOT=MEDIA)
    def test_seeded_services_use_market_prices_and_covers(self):
        call_command("seed_demo", "--force")
        expected = {
            "Wedding Hall Decoration": 1_250_000,
            "Corporate Event Staging": 600_000,
            "Birthday Balloon Party": 200_000,
            "Children Birthday Party": 250_000,
            "Baby Shower Package": 250_000,
            "Living Room Refresh": 100_000,
        }
        self.assertEqual(Service.objects.count(), len(expected))
        for name, price in expected.items():
            service = Service.objects.get(name=name)
            self.assertEqual(service.starting_price, price, name)
            self.assertTrue(service.cover_image.name, f"{name} has no cover image")

    @override_settings(MEDIA_ROOT=MEDIA)
    def test_seeded_portfolio_items_have_media(self):
        call_command("seed_demo", "--force")
        items = list(PortfolioItem.objects.all())
        self.assertEqual(len(items), 8)
        for item in items:
            self.assertTrue(item.media_file.name, f"{item.title} has no media_file")
            self.assertTrue(item.thumbnail.name, f"{item.title} has no thumbnail")


class SeedDemoCredentialTests(TestCase):
    """Demo seeding must never ship a fixed password or run on a production flag."""

    @override_settings(DEBUG=False)
    def test_refused_when_debug_is_off(self):
        with self.assertRaises(CommandError):
            call_command("seed_demo")
        self.assertEqual(User.objects.count(), 0)

    @override_settings(DEBUG=False, MEDIA_ROOT=MEDIA)
    def test_force_allows_explicit_override(self):
        # --force only lifts the DEBUG check; a supplied password must still pass
        # the policy, and no fixed demo password is ever used.
        call_command("seed_demo", "--force", "--password", "Correct-Horse-Battery-9")
        admin = User.objects.get(username="admin")
        self.assertTrue(admin.is_superuser)
        self.assertTrue(admin.check_password("Correct-Horse-Battery-9"))
        self.assertFalse(admin.check_password("Demo12345!"))

    @override_settings(DEBUG=True)
    def test_weak_password_argument_rejected(self):
        with self.assertRaises(CommandError):
            call_command("seed_demo", "--password", "short")
        self.assertEqual(User.objects.count(), 0)

    @override_settings(DEBUG=True, MEDIA_ROOT=MEDIA)
    def test_seeded_admin_never_uses_the_old_demo_password(self):
        call_command("seed_demo")
        admin = User.objects.get(username="admin")
        self.assertFalse(admin.check_password("Demo12345!"))
        self.assertTrue(admin.is_superuser)
        # demo.test cannot receive mail, so these accounts are pre-verified.
        self.assertTrue(admin.email_verified)


class SendTestEmailCommandTests(TestCase):
    """`manage.py send_test_email` must report the backend's real answer."""

    @override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
    def test_sends_one_message(self):
        from io import StringIO

        from django.core import mail

        out = StringIO()
        call_command("send_test_email", "--to", "ops@example.com", stdout=out)
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, ["ops@example.com"])
        self.assertIn("Accepted for delivery", out.getvalue())

    @override_settings(
        EMAIL_BACKEND="django.core.mail.backends.smtp.EmailBackend",
        EMAIL_HOST="127.0.0.1", EMAIL_PORT=1, EMAIL_USE_TLS=False, EMAIL_TIMEOUT=2,
    )
    def test_reports_smtp_failure_with_the_underlying_error(self):
        with self.assertRaises(CommandError) as ctx:
            call_command("send_test_email", "--to", "ops@example.com")
        self.assertIn("Email was not accepted", str(ctx.exception))


class EmailConfigurationGuardTests(SimpleTestCase):
    def test_smtp_backend_needs_a_host(self):
        errors = production_errors(
            secret_key="s" * 64, allowed_hosts=["example.com"],
            database_engine="django.db.backends.postgresql", allow_sqlite=False,
            email_backend="django.core.mail.backends.smtp.EmailBackend",
            email_host="", email_use_tls=True, email_use_ssl=False,
        )
        self.assertTrue(any("EMAIL_HOST" in e for e in errors))

    def test_tls_and_ssl_together_are_rejected(self):
        errors = production_errors(
            secret_key="s" * 64, allowed_hosts=["example.com"],
            database_engine="django.db.backends.postgresql", allow_sqlite=False,
            email_backend="django.core.mail.backends.smtp.EmailBackend",
            email_host="smtp.example.com", email_use_tls=True, email_use_ssl=True,
        )
        self.assertTrue(any("EMAIL_USE_TLS" in e for e in errors))

    def test_configured_smtp_passes(self):
        errors = production_errors(
            secret_key="s" * 64, allowed_hosts=["example.com"],
            database_engine="django.db.backends.postgresql", allow_sqlite=False,
            email_backend="django.core.mail.backends.smtp.EmailBackend",
            email_host="smtp.example.com", email_use_tls=True, email_use_ssl=False,
        )
        self.assertEqual(errors, [])

    def test_placeholder_sender_domain_warns(self):
        self.assertIn("DEFAULT_FROM_EMAIL", email_warning("django.core.mail.backends.smtp.EmailBackend",
                                                         "no-reply@decoration.local"))
        self.assertIsNone(email_warning("django.core.mail.backends.smtp.EmailBackend", "no-reply@elegance-decor.com"))


class PruneThrottleCommandTests(TestCase):
    """Stale counters are removed; active or recent ones are kept."""

    def make_counter(self, key, age_days):
        row = ThrottleCounter.objects.create(key=key, count=1)
        old = timezone.now() - timedelta(days=age_days)
        ThrottleCounter.objects.filter(pk=row.pk).update(window_started=old, updated_at=old)
        return row

    def test_deletes_only_counters_past_the_window(self):
        old = self.make_counter("login-user:" + "a" * 64, 40)
        recent = self.make_counter("login-user:" + "b" * 64, 2)

        call_command("prune_throttle", stdout=StringIO())

        self.assertFalse(ThrottleCounter.objects.filter(pk=old.pk).exists())
        self.assertTrue(ThrottleCounter.objects.filter(pk=recent.pk).exists())

    def test_dry_run_keeps_everything(self):
        row = self.make_counter("otp-user:" + "c" * 64, 400)
        out = StringIO()
        call_command("prune_throttle", "--dry-run", stdout=out)
        self.assertTrue(ThrottleCounter.objects.filter(pk=row.pk).exists())
        self.assertIn("1 throttle counters", out.getvalue())

    def test_days_argument_overrides_the_default(self):
        row = self.make_counter("login-ip:" + "d" * 64, 5)
        call_command("prune_throttle", "--days", "1", stdout=StringIO())
        self.assertFalse(ThrottleCounter.objects.filter(pk=row.pk).exists())


class AuditChainTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            "auditor", password="Str0ng!pass99", email="audit@example.com"
        )

    def make_entries(self, count=3):
        return [
            AuditLog.objects.create(
                actor=self.user, actor_label="auditor", action=f"test.event{i}", summary=f"Event {i}"
            )
            for i in range(count)
        ]

    def test_entries_chain_and_verify(self):
        entries = self.make_entries()
        self.assertEqual(entries[0].prev_hash, "")
        self.assertEqual(entries[1].prev_hash, entries[0].entry_hash)
        self.assertEqual(entries[2].prev_hash, entries[1].entry_hash)
        for entry in entries:
            self.assertEqual(len(entry.entry_hash), 64)

        result = verify_audit_chain()
        self.assertTrue(result.ok, result.reason)
        self.assertEqual(result.checked, 3)

    def test_edited_row_is_detected(self):
        entries = self.make_entries()
        with connection.cursor() as cursor:
            cursor.execute(
                "UPDATE core_auditlog SET summary = %s WHERE id = %s",
                ["Quietly rewritten", entries[1].pk],
            )

        result = verify_audit_chain()
        self.assertFalse(result.ok)
        self.assertEqual(result.broken_id, entries[1].pk)

        with self.assertRaises(SystemExit):
            call_command("verify_audit_log", stderr=StringIO())

    def test_deleted_row_breaks_the_link(self):
        entries = self.make_entries()
        with connection.cursor() as cursor:
            cursor.execute("DELETE FROM core_auditlog WHERE id = %s", [entries[1].pk])

        result = verify_audit_chain()
        self.assertFalse(result.ok)
        self.assertEqual(result.broken_id, entries[2].pk)
        self.assertIn("does not link", result.reason)

    def test_command_reports_success(self):
        self.make_entries()
        out = StringIO()
        call_command("verify_audit_log", stdout=out)
        self.assertIn("Audit chain intact: 3 entries verified.", out.getvalue())

    def test_since_id_still_checks_the_link(self):
        entries = self.make_entries()
        with connection.cursor() as cursor:
            cursor.execute("DELETE FROM core_auditlog WHERE id = %s", [entries[1].pk])
        result = verify_audit_chain(since_id=entries[0].pk)
        self.assertFalse(result.ok)
        self.assertEqual(result.broken_id, entries[2].pk)


class HealthCheckTests(TestCase):
    def test_ready_reports_ok(self):
        response = self.client.get(reverse("healthz"))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["status"], "ok")
        self.assertEqual(response.json()["checks"], {"database": "ok", "cache": "ok"})
        self.assertEqual(response["Cache-Control"], "no-store")

    def test_database_failure_returns_503(self):
        from unittest import mock

        with mock.patch("core.health.check_database", return_value="error"):
            response = self.client.get(reverse("healthz"))
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json()["checks"]["database"], "error")

    def test_cache_failure_returns_503(self):
        from unittest import mock

        with mock.patch("core.health.check_cache", return_value="error"):
            response = self.client.get(reverse("healthz"))
        self.assertEqual(response.status_code, 503)


class SiteSettingsCacheTests(TestCase):
    def setUp(self):
        from django.core.cache import cache

        cache.clear()
        self.addCleanup(cache.clear)

    def test_save_invalidates_the_cached_copy(self):
        from core.models import SiteSettings

        site = SiteSettings.load()
        original = site.site_name
        site.site_name = "Cached Brand"
        site.save()

        self.assertEqual(SiteSettings.load().site_name, "Cached Brand")
        site.site_name = original
        site.save()

    def test_direct_sql_edit_serves_the_cached_copy_until_expiry(self):
        from core.models import SiteSettings

        site = SiteSettings.load()
        SiteSettings.objects.filter(pk=1).update(site_name="Bypassed")
        self.assertEqual(SiteSettings.load().site_name, site.site_name)


class DashboardQueryCountTests(TestCase):
    """A growing number of rows must not multiply the queries per dashboard."""

    def setUp(self):
        self.owner = User.objects.create_user(
            "qowner", password="Str0ng!pass99", role="OWNER", email="qowner@example.com"
        )
        self.admin = User.objects.create_superuser(
            "qadmin", password="Str0ng!pass99", email="qadmin@example.com"
        )
        service = Service.objects.create(name="Query Hall", description="x", starting_price=500)
        for i in range(6):
            client = User.objects.create_user(
                f"qclient{i}", password="Str0ng!pass99", email=f"qclient{i}@example.com"
            )
            Booking.objects.create(
                client=client,
                service=service,
                event_date=timezone.localdate(),
                event_location="Hall",
                status=Booking.Status.PENDING,
            )
            Review.objects.create(client=client, service=service, rating=5, comment="Great")

    def test_owner_dashboard_does_not_scale_queries_with_rows(self):
        from django.test.utils import CaptureQueriesContext

        self.client.force_login(self.owner)
        with CaptureQueriesContext(connection) as ctx:
            response = self.client.get(reverse("owner_portal:dashboard"))
        self.assertEqual(response.status_code, 200)
        self.assertLess(len(ctx), 30, [q["sql"] for q in ctx.captured_queries])

    def test_admin_dashboard_does_not_scale_queries_with_rows(self):
        from django.test.utils import CaptureQueriesContext

        self.client.force_login(self.admin)
        with CaptureQueriesContext(connection) as ctx:
            response = self.client.get(reverse("admin_portal:dashboard"))
        self.assertEqual(response.status_code, 200)
        self.assertLess(len(ctx), 40, [q["sql"] for q in ctx.captured_queries])


class AccessibilityTests(TestCase):
    """Static markup invariants that assistive tech depends on."""

    PAGES = ("core:home", "core:about", "core:contact", "core:privacy",
             "core:terms", "core:cookies", "core:retention",
             "catalog:services", "catalog:gallery")

    def test_pages_declare_language_and_a_skip_link(self):
        for name in self.PAGES:
            with self.subTest(page=name):
                html = self.client.get(reverse(name)).content.decode()
                self.assertIn('<html lang="', html)
                self.assertIn('class="skip-link" href="#main"', html)
                self.assertIn('<main id="main"', html)

    def test_no_image_is_missing_alt_text(self):
        import re

        for name in self.PAGES:
            with self.subTest(page=name):
                html = self.client.get(reverse(name)).content.decode()
                self.assertFalse(
                    re.search(r"<img(?![^>]*\balt=)[^>]*>", html),
                    f"an <img> on {name} has no alt attribute",
                )

    def test_form_controls_on_the_login_page_are_labelled(self):
        html = self.client.get(reverse("accounts:login")).content.decode()
        import re

        for field_id in re.findall(r'<input[^>]*\bid="([^"]+)"[^>]*>', html):
            if 'type="hidden"' in re.search(rf'<input[^>]*\bid="{field_id}"[^>]*>', html).group(0):
                continue
            self.assertIn(f'for="{field_id}"', html, f"no label for #{field_id}")
        self.assertIn('aria-controls="site-nav"', html)  # mobile nav is a real button with state


class CspReportingTests(TestCase):
    def test_responses_advertise_the_report_endpoint(self):
        response = self.client.get(reverse("core:home"))
        csp = response.headers["Content-Security-Policy"]
        self.assertIn("report-uri /csp-report/", csp)
        self.assertIn("report-to csp-endpoint", csp)
        self.assertIn("/csp-report/", response.headers["Reporting-Endpoints"])
        self.assertIn("csp-endpoint", response.headers["Report-To"])

    @override_settings(CSP_REPORT_URI="")
    def test_reporting_can_be_switched_off(self):
        response = self.client.get(reverse("core:home"))
        csp = response.headers["Content-Security-Policy"]
        self.assertNotIn("report-uri", csp)
        self.assertNotIn("Reporting-Endpoints", response.headers)

    def test_valid_report_is_accepted_and_logged(self):
        payload = {
            "csp-report": {
                "blocked-uri": "https://evil.example/x.js",
                "violated-directive": "script-src",
            }
        }
        with self.assertLogs("csp", level="WARNING") as logs:
            response = self.client.post(
                reverse("csp_report"), payload, content_type="application/json"
            )
        self.assertEqual(response.status_code, 204)
        self.assertTrue(any("script-src" in line for line in logs.output))

    def test_malformed_report_is_rejected(self):
        response = self.client.post(
            reverse("csp_report"), b"{not json", content_type="application/json"
        )
        self.assertEqual(response.status_code, 400)

    def test_non_object_report_is_rejected(self):
        response = self.client.post(
            reverse("csp_report"), b'["list"]', content_type="application/json"
        )
        self.assertEqual(response.status_code, 400)

    def test_oversized_report_is_rejected(self):
        big = b'{"csp-report": {"blocked-uri": "' + b"a" * (32 * 1024) + b'"} }'
        response = self.client.post(
            reverse("csp_report"), big, content_type="application/json"
        )
        self.assertEqual(response.status_code, 413)

    def test_get_is_not_allowed(self):
        response = self.client.get(reverse("csp_report"))
        self.assertEqual(response.status_code, 405)

    def test_reports_are_rate_limited_per_ip(self):
        payload = {"csp-report": {"violated-directive": "img-src"}}
        statuses = [
            self.client.post(
                reverse("csp_report"), payload, content_type="application/json"
            ).status_code
            for _ in range(31)
        ]
        self.assertEqual(statuses[:30], [204] * 30)
        self.assertEqual(statuses[30], 429)


class AdminLoggingConfigTests(SimpleTestCase):
    """M-8: ADMINS + LOGGING so 500s reach an inbox, not just stdout."""

    def test_env_admins_parses_names_and_bare_addresses(self):
        from config.settings import env_admins

        self.assertEqual(env_admins(""), [])
        self.assertEqual(env_admins("a@example.com"), [("Admin", "a@example.com")])
        self.assertEqual(
            env_admins("Ops <ops@example.com>, b@example.com"),
            [("Ops", "ops@example.com"), ("Admin", "b@example.com")],
        )

    def test_request_errors_are_mailed_to_admins_when_debug_is_off(self):
        from django.conf import settings

        handlers = settings.LOGGING["loggers"]["django.request"]["handlers"]
        self.assertIn("mail_admins", handlers)
        self.assertIn("console", handlers)
        mail_handler = settings.LOGGING["handlers"]["mail_admins"]
        self.assertEqual(mail_handler["class"], "django.utils.log.AdminEmailHandler")
        self.assertEqual(mail_handler["filters"], ["require_debug_false"])


class SeedAssetSettingsTests(SimpleTestCase):
    """Real seed imagery lives in assets/media and ships through collectstatic."""

    def test_assets_dir_is_part_of_staticfiles_dirs(self):
        from django.conf import settings

        self.assertIn(settings.BASE_DIR / "assets", settings.STATICFILES_DIRS)

    def test_media_root_defaults_to_assets_media(self):
        from django.conf import settings

        self.assertEqual(settings.MEDIA_ROOT, settings.BASE_DIR / "assets" / "media")
