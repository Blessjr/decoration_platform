"""Liveness/readiness probe used by the load balancer and uptime monitor.

The endpoint is deliberately dumb: it reports whether this process can reach the
database and the cache, and nothing else. It never touches the email relay or AI
provider, so a third-party outage does not take the site out of rotation.
"""
from __future__ import annotations

import logging

from django.core.cache import cache
from django.db import connection

logger = logging.getLogger(__name__)

PING_KEY = "core.health.ping"
PING_TTL = 10


def check_database() -> str:
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
            cursor.fetchone()
    except Exception:
        logger.exception("Health check: database unreachable")
        return "error"
    return "ok"


def check_cache() -> str:
    try:
        cache.set(PING_KEY, "pong", PING_TTL)
        if cache.get(PING_KEY) != "pong":
            return "error"
    except Exception:
        logger.exception("Health check: cache unreachable")
        return "error"
    return "ok"


def run_checks() -> tuple[bool, dict[str, str]]:
    checks = {"database": check_database(), "cache": check_cache()}
    return all(value == "ok" for value in checks.values()), checks
