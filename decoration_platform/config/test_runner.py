"""Test runner that gives every test a clean cache.

Django rolls the database back between tests but the cache survives, so a
cached SiteSettings instance written by one test (for example a test that turns
the chatbot off) would leak into the next test and make the suite order
dependent. Clearing every configured cache before each test keeps results
deterministic without changing production behaviour.

Tests run with DEBUG=False, so ManifestStaticFilesStorage needs a
collectstatic manifest; the runner produces it when missing so a fresh clone
can run the suite without a separate step.
"""
from pathlib import Path

from django.conf import settings
from django.core.cache import caches
from django.core.management import call_command
from django.test import SimpleTestCase, TransactionTestCase
from django.test.runner import DiscoverRunner


def _clear_caches():
    for alias in caches:
        caches[alias].clear()


def _ensure_static_manifest():
    backend = settings.STORAGES.get("staticfiles", {}).get("BACKEND", "")
    if "Manifest" not in backend:
        return
    if (Path(settings.STATIC_ROOT) / "staticfiles.json").exists():
        return
    call_command("collectstatic", interactive=False, verbosity=0)


def _install_cache_clearing():
    for cls in (SimpleTestCase, TransactionTestCase):
        # _pre_setup is a classmethod; take the plain function behind it.
        original = cls._pre_setup.__func__

        def _pre_setup(_cls, _original=original):
            _clear_caches()
            return _original(_cls)

        cls._pre_setup = classmethod(_pre_setup)


class CacheIsolatedTestRunner(DiscoverRunner):
    def setup_test_environment(self, **kwargs):
        super().setup_test_environment(**kwargs)
        _install_cache_clearing()
        _ensure_static_manifest()
