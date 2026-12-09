from pathlib import Path
from tempfile import TemporaryDirectory

from django.conf import settings
from django.http import Http404
from django.test import RequestFactory, TestCase, override_settings
from django.urls import reverse

from config.urls import serve_media


class MediaServingTests(TestCase):
    def test_media_root_is_served(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            media_root = root / "assets" / "media"
            image = media_root / "portfolio" / "test.jpg"
            image.parent.mkdir(parents=True, exist_ok=True)
            image.write_bytes(b"media-root")
            with override_settings(MEDIA_ROOT=media_root):
                response = serve_media(RequestFactory().get("/media/portfolio/test.jpg"), "portfolio/test.jpg")
                try:
                    body = b"".join(response.streaming_content)
                finally:
                    response.close()
            self.assertEqual(body, b"media-root")

    def test_legacy_media_root_is_served_as_fallback(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            legacy_root = root / "project" / "media"
            image = legacy_root / "portfolio" / "test.jpg"
            image.parent.mkdir(parents=True, exist_ok=True)
            image.write_bytes(b"legacy-image")
            with override_settings(
                MEDIA_ROOT=root / "assets" / "media",
                BASE_DIR=root / "project",
                SEED_MEDIA_ROOT=root / "seed",
            ):
                response = serve_media(RequestFactory().get("/media/portfolio/test.jpg"), "portfolio/test.jpg")
                try:
                    body = b"".join(response.streaming_content)
                finally:
                    response.close()
            self.assertEqual(body, b"legacy-image")

    def test_seed_media_root_is_served_as_fallback(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            seed_root = root / "seed" / "media"
            image = seed_root / "portfolio" / "test.jpg"
            image.parent.mkdir(parents=True, exist_ok=True)
            image.write_bytes(b"seed-image")
            with override_settings(
                MEDIA_ROOT=root / "assets" / "media",
                BASE_DIR=root / "project",
                SEED_MEDIA_ROOT=seed_root,
            ):
                response = serve_media(RequestFactory().get("/media/portfolio/test.jpg"), "portfolio/test.jpg")
                try:
                    body = b"".join(response.streaming_content)
                finally:
                    response.close()
            self.assertEqual(body, b"seed-image")

    def test_unsafe_media_paths_are_not_served(self):
        with self.assertRaises(Http404):
            serve_media(RequestFactory().get("/media/../secret"), "../secret")


class BackButtonConditionalRenderingTests(TestCase):
    def test_home_has_no_back_but_other_shared_and_kitchen_pages_do(self):
        home = self.client.get(reverse("core:home")).content.decode()
        self.assertNotIn('id="global-back-button"', home)
        self.assertNotIn("global-page-back", home)
        self.assertRegex(home, r"back-navigation(?:\.[a-f0-9]+)?\.js")

        for url in (reverse("core:about"), reverse("kitchen:menu"), reverse("catalog:services")):
            response = self.client.get(url)
            self.assertEqual(response.status_code, 200)
            content = response.content.decode()
            self.assertEqual(content.count('id="global-back-button"'), 1)
            self.assertIn("global-page-back", content)
            self.assertIn("data-back-fallback", content)
            self.assertIn("Back", content)

    def test_back_style_is_right_aligned_and_below_nav(self):
        source = (settings.BASE_DIR / "static" / "css" / "site.css").read_text(encoding="utf-8")
        self.assertIn(".global-page-back { display:flex; justify-content:flex-end;", source)
        base = (settings.BASE_DIR / "templates" / "base.html").read_text(encoding="utf-8")
        self.assertIn('{% include "partials/global_back.html" %}', base)
        self.assertIn("window.history.back();", (settings.BASE_DIR / "static" / "js" / "back-navigation.js").read_text(encoding="utf-8"))
