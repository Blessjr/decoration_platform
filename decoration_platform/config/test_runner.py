"""Test runner that gives every test a clean cache.

Django rolls the database back between tests but the cache survives, so a
cached SiteSettings instance written by one test (for example a test that turns
the chatbot off) would leak into the next test and make the suite order
dependent. Clearing every configured cache before each test keeps results
deterministic without changing production behaviour.
"""
from django.core.cache import caches
from django.test import SimpleTestCase, TransactionTestCase
from django.test.runner import DiscoverRunner


def _clear_caches():
    for alias in caches:
        caches[alias].clear()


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
