"""
Django settings for the Decoration Platform.

Development defaults work out of the box. For production, set the values in
a `.env` file (see `.env.example`) and set DEBUG=False.
"""
import os
import sys
from pathlib import Path

import dj_database_url

try:
    from dotenv import load_dotenv
except ImportError:  # python-dotenv is optional
    load_dotenv = None

BASE_DIR = Path(__file__).resolve().parent.parent
if load_dotenv:
    load_dotenv(BASE_DIR / ".env")


def env_list(name, default=""):
    return [v.strip() for v in os.getenv(name, default).split(",") if v.strip()]


SECRET_KEY = os.getenv("SECRET_KEY", "dev-only-change-this-secret-key-please")
DEBUG = os.getenv("DEBUG", "True").lower() == "true"
ALLOWED_HOSTS = env_list("ALLOWED_HOSTS", "127.0.0.1,localhost")

# ---- Hosting platforms (Vercel / Render / Railway / Fly / AWS) ----------
# Only trust X-Forwarded-Proto when a reverse proxy is actually in front of
# Django. Trusting it unconditionally lets any direct client spoof HTTPS.
TRUST_X_FORWARDED_PROTO = os.getenv("TRUST_X_FORWARDED_PROTO", "False").lower() == "true"
if TRUST_X_FORWARDED_PROTO:
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")

# First hop of X-Forwarded-For is only used for audit/rate-limit identity when
# the proxy is known to overwrite (not append to) the header.
TRUST_X_FORWARDED_FOR = os.getenv("TRUST_X_FORWARDED_FOR", "False").lower() == "true"

# Wildcard PaaS host patterns are opt-in: ANY app on these shared domains can
# otherwise make Django answer requests addressed to this deployment.
ALLOW_PAAS_WILDCARD_HOSTS = os.getenv("ALLOW_PAAS_WILDCARD_HOSTS", "False").lower() == "true"

def _add_host(host):
    host = (host or "").strip().lower()
    if host and host not in ALLOWED_HOSTS:
        ALLOWED_HOSTS.append(host)

# Specific deployed domain(s) if provided, plus general PaaS patterns.
for _h in (
    os.getenv("SITE_DOMAIN"),
    os.getenv("ALLOWED_HOST"),
    os.getenv("VERCEL_URL"),                          # Vercel sets this (no scheme)
    os.getenv("VERCEL_PROJECT_PRODUCTION_URL"),       # Vercel production URL
    os.getenv("RENDER_EXTERNAL_HOSTNAME"),
    os.getenv("RAILWAY_PUBLIC_DOMAIN"),
    os.getenv("FLY_APP_NAME") and f'{os.getenv("FLY_APP_NAME")}.fly.dev',
):
    _add_host(_h)
if ALLOW_PAAS_WILDCARD_HOSTS:
    for _h in (".vercel.app", ".onrender.com", ".up.railway.app", ".fly.dev"):
        _add_host(_h)

CSRF_TRUSTED_ORIGINS = env_list("CSRF_TRUSTED_ORIGINS", "")

def _add_origin(origin):
    origin = (origin or "").strip()
    if origin and origin not in CSRF_TRUSTED_ORIGINS:
        CSRF_TRUSTED_ORIGINS.append(origin)

_site_domain = (os.getenv("SITE_DOMAIN") or "").strip()
for _o in (
    os.getenv("SITE_URL"),
    (f"https://{_site_domain}" if _site_domain else None),
    (f"https://{os.getenv('VERCEL_PROJECT_PRODUCTION_URL')}" if os.getenv("VERCEL_PROJECT_PRODUCTION_URL") else None),
    (f"https://{os.getenv('VERCEL_URL')}" if os.getenv("VERCEL_URL") else None),
):
    _add_origin(_o)

if ALLOW_PAAS_WILDCARD_HOSTS:
    _add_origin("https://*.vercel.app")

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "django.contrib.sitemaps",
    # data / shared layers
    "core",
    "accounts",
    "catalog",
    "bookings",
    # the four working areas
    "client_portal",
    "owner_portal",
    "admin_portal",
    "chatbot",
    "messaging",
    "kitchen",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.middleware.gzip.GZipMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "accounts.middleware.StaffTwoFactorMiddleware",
    "accounts.middleware.EmailVerificationMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    "core.middleware.StaffSessionTimeoutMiddleware",
    "core.middleware.SecurityHeadersMiddleware",
]

ROOT_URLCONF = "config.urls"

TEMPLATES = [{
    "BACKEND": "django.template.backends.django.DjangoTemplates",
    "DIRS": [BASE_DIR / "templates"],
    "APP_DIRS": True,
    "OPTIONS": {
        "context_processors": [
            "django.template.context_processors.request",
            "django.contrib.auth.context_processors.auth",
            "django.contrib.messages.context_processors.messages",
            "core.context_processors.site",
            "kitchen.context_processors.kitchen",
        ],
    },
}]

WSGI_APPLICATION = "config.wsgi.application"
ASGI_APPLICATION = "config.asgi.application"

# ---- Database ------------------------------------------------------------
# Local development keeps SQLite. Deployments set DATABASE_URL, e.g.
#   postgres://user:password@host:5432/dbname?sslmode=require
# Every PaaS (Render, Railway, Fly, Heroku, Neon, Supabase) hands out such a URL.
DATABASE_URL = os.getenv("DATABASE_URL", "").strip()
ALLOW_SQLITE = os.getenv("ALLOW_SQLITE", "False").lower() == "true"
# Persistent connections cut per-request connection setup; 0 disables them.
DB_CONN_MAX_AGE = int(os.getenv("DB_CONN_MAX_AGE", "600"))

DATABASES = {
    "default": dj_database_url.parse(
        DATABASE_URL or f"sqlite:///{BASE_DIR / 'db.sqlite3'}",
        conn_max_age=DB_CONN_MAX_AGE,
        conn_health_checks=True,
    )
}

DATABASE_ROUTERS = []
if DATABASES["default"]["ENGINE"].endswith("sqlite3"):
    # SQLite has no network latency to amortise and does not benefit from
    # persistent connections; Django's docs recommend leaving it off there.
    DATABASES["default"]["CONN_MAX_AGE"] = 0
# Multi-write actions (booking + notification + audit, decisions, deletions)
# are all-or-nothing per request. Set DB_ATOMIC_REQUESTS=False only if a view
# needs to stream while holding a transaction open.
DB_ATOMIC_REQUESTS = os.getenv("DB_ATOMIC_REQUESTS", "True").lower() == "true"
DATABASES["default"]["ATOMIC_REQUESTS"] = DB_ATOMIC_REQUESTS

# ---- Cache ---------------------------------------------------------------
# LocMem is per-process, which is fine for one worker and wrong for several:
# set REDIS_URL so every worker shares one cache (and the health check can
# prove it). RedisCache ships with Django; only the `redis` client is extra.
REDIS_URL = os.getenv("REDIS_URL", "").strip()
if REDIS_URL:
    CACHES = {
        "default": {
            "BACKEND": "django.core.cache.backends.redis.RedisCache",
            "LOCATION": REDIS_URL,
            "TIMEOUT": 300,
            "KEY_PREFIX": "decoration",
        }
    }
else:
    CACHES = {
        "default": {
            "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
            "LOCATION": "decoration-platform",
            "TIMEOUT": 300,
        }
    }
# SiteSettings is read on every rendered page; cache it and invalidate on save.
SITE_CACHE_SECONDS = int(os.getenv("SITE_CACHE_SECONDS", "300"))

AUTH_USER_MODEL = "accounts.User"
AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator", "OPTIONS": {"min_length": 12}},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

# Argon2 first; PBKDF2 stays for verifying (and upgrading) existing hashes.
PASSWORD_HASHERS = [
    "django.contrib.auth.hashers.Argon2PasswordHasher",
    "django.contrib.auth.hashers.PBKDF2PasswordHasher",
    "django.contrib.auth.hashers.PBKDF2SHA1PasswordHasher",
    "django.contrib.auth.hashers.ScryptPasswordHasher",
]

# ---- Authentication hardening -------------------------------------------
# A password reset link is valid for one hour, not Django's default three days.
PASSWORD_RESET_TIMEOUT = int(os.getenv("PASSWORD_RESET_TIMEOUT", "3600"))
# Brute-force throttling (per IP and per username).
LOGIN_MAX_ATTEMPTS = int(os.getenv("LOGIN_MAX_ATTEMPTS", "5"))
# A higher per-IP ceiling avoids locking out everyone behind one shared address.
LOGIN_IP_MAX_ATTEMPTS = int(os.getenv("LOGIN_IP_MAX_ATTEMPTS", "20"))
LOGIN_ATTEMPT_WINDOW_SECONDS = int(os.getenv("LOGIN_ATTEMPT_WINDOW_SECONDS", "900"))
LOGIN_LOCKOUT_SECONDS = int(os.getenv("LOGIN_LOCKOUT_SECONDS", "900"))
# The 2FA challenge must be answered within this window after a valid password.
OTP_CHALLENGE_SECONDS = int(os.getenv("OTP_CHALLENGE_SECONDS", "300"))
# Require privileged accounts to enrol in TOTP before using dashboards.
REQUIRE_STAFF_2FA = os.getenv("REQUIRE_STAFF_2FA", "False").lower() == "true"
# Block unverified accounts once users have had time to confirm their address.
REQUIRE_EMAIL_VERIFICATION = os.getenv("REQUIRE_EMAIL_VERIFICATION", "False").lower() == "true"
EMAIL_VERIFICATION_MAX_AGE = int(os.getenv("EMAIL_VERIFICATION_MAX_AGE", str(3 * 24 * 3600)))

LANGUAGE_CODE = "en-us"
TIME_ZONE = os.getenv("TIME_ZONE", "America/New_York")
USE_I18N = True
USE_TZ = True
# US date/number conventions + USD pricing for public display.
USE_THOUSAND_SEPARATOR = True
DATE_FORMAT = "N j, Y"
DATETIME_FORMAT = "N j, Y, P"
TIME_FORMAT = "g:i A"

# ---- Pricing -------------------------------------------------------------
# Currency used for display. Defaults to US dollars.
CURRENCY_CODE = os.getenv("CURRENCY_CODE", "USD")
CURRENCY_SYMBOL = os.getenv("CURRENCY_SYMBOL", "$")
CURRENCY_NAME = os.getenv("CURRENCY_NAME", "US dollars")

# ---- Static and media assets ----------------------------------------------
# Serve assets from a CDN or a separate cookie-less domain by setting
# CDN_URL=https://cdn.example.com; leave it empty to serve them same-origin.
CDN_URL = os.getenv("CDN_URL", "").strip().rstrip("/")
ASSET_BASE = f"{CDN_URL}/" if CDN_URL else ""
STATIC_URL = ASSET_BASE + "static/"
# Seeded/crawled demo imagery lives in assets/media and ships through
# collectstatic; production overrides MEDIA_URL=/static/media/ so FileField
# URLs resolve on the Vercel CDN (runtime uploads are read-only there).
STATICFILES_DIRS = [BASE_DIR / "static"] + (
    [BASE_DIR / "assets"] if (BASE_DIR / "assets").is_dir() else []
)
STATIC_ROOT = BASE_DIR / "staticfiles"
MEDIA_URL = os.getenv("MEDIA_URL", ASSET_BASE + "media/")
MEDIA_ROOT = Path(os.getenv("MEDIA_ROOT", BASE_DIR / "assets" / "media"))
# Read-only source of crawled demo imagery for seed_demo; distinct from
# MEDIA_ROOT so tests can redirect writes without losing the crawl source.
SEED_MEDIA_ROOT = Path(os.getenv("SEED_MEDIA_ROOT", BASE_DIR / "assets" / "media"))

# Content-hashed static filenames (collectstatic rewrites references), so the
# proxy/CDN can cache /static/ for a year. Tests set DEBUG=False, so the
# manifest must exist — CI runs collectstatic before the suite.
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {
        "BACKEND": "django.contrib.staticfiles.storage.ManifestStaticFilesStorage"
    },
}

TEST_RUNNER = "config.test_runner.CacheIsolatedTestRunner"

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
LOGIN_URL = "accounts:login"
LOGIN_REDIRECT_URL = "accounts:dashboard"
LOGOUT_REDIRECT_URL = "core:home"

# ---- Uploads -------------------------------------------------------------
MAX_IMAGE_UPLOAD_MB = int(os.getenv("MAX_IMAGE_UPLOAD_MB", "10"))
MAX_VIDEO_UPLOAD_MB = int(os.getenv("MAX_VIDEO_UPLOAD_MB", "100"))
FILE_UPLOAD_MAX_MEMORY_SIZE = 5 * 1024 * 1024  # larger files stream to disk
DATA_UPLOAD_MAX_MEMORY_SIZE = 5 * 1024 * 1024  # non-file form data only

# ---- Email ---------------------------------------------------------------
# Console by default so development notifications appear in the terminal.
# Production uses an SMTP relay (Resend, Postmark, Mailgun, SES, Brevo, your
# host's mail server); see .env.example for a copy-paste Resend block.
EMAIL_BACKEND = os.getenv("EMAIL_BACKEND", "django.core.mail.backends.console.EmailBackend")
EMAIL_HOST = os.getenv("EMAIL_HOST", "")
EMAIL_PORT = int(os.getenv("EMAIL_PORT", "587"))
EMAIL_HOST_USER = os.getenv("EMAIL_HOST_USER", "")
EMAIL_HOST_PASSWORD = os.getenv("EMAIL_HOST_PASSWORD", "")
# STARTTLS on 587 is the default and works with every provider below; for
# implicit TLS on 465 set EMAIL_USE_TLS=False and EMAIL_USE_SSL=True. Django
# rejects a connection with both enabled, so the guard checks for that too.
EMAIL_USE_TLS = os.getenv("EMAIL_USE_TLS", "True").lower() == "true"
EMAIL_USE_SSL = os.getenv("EMAIL_USE_SSL", "False").lower() == "true"
EMAIL_TIMEOUT = int(os.getenv("EMAIL_TIMEOUT", "10"))  # never hang a request on SMTP
DEFAULT_FROM_EMAIL = os.getenv("DEFAULT_FROM_EMAIL", "no-reply@decoration.local")
# Used for messages addressed to administrators (error reports, contact form).
SERVER_EMAIL = os.getenv("SERVER_EMAIL", DEFAULT_FROM_EMAIL)

# ---- Logging / admin alerts ----------------------------------------------
# ADMINS receives Django's error emails (500s). Entries are comma-separated,
# either "Name <email@example.com>" or a bare address.
def env_admins(raw):
    admins = []
    for entry in raw.split(","):
        entry = entry.strip()
        if not entry:
            continue
        name, sep, email = entry.partition("<")
        if sep and email.endswith(">"):
            admins.append((name.strip() or "Admin", email[:-1].strip()))
        else:
            admins.append(("Admin", entry))
    return admins


ADMINS = env_admins(os.getenv("ADMINS", ""))
LOG_LEVEL = os.getenv("LOG_LEVEL", "INFO").upper()

# Everything goes to stdout so the platform's log collector picks it up;
# django.request additionally mails ADMINS on ERROR once DEBUG is off.
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "filters": {
        "require_debug_false": {"()": "django.utils.log.RequireDebugFalse"},
    },
    "formatters": {
        "standard": {"format": "{asctime} [{levelname}] {name}: {message}", "style": "{"},
    },
    "handlers": {
        "console": {"class": "logging.StreamHandler", "formatter": "standard"},
        "mail_admins": {
            "class": "django.utils.log.AdminEmailHandler",
            "level": "ERROR",
            "filters": ["require_debug_false"],
        },
    },
    "loggers": {
        "django": {"handlers": ["console"], "level": LOG_LEVEL, "propagate": False},
        "django.request": {
            "handlers": ["console", "mail_admins"],
            "level": "ERROR",
            "propagate": False,
        },
        "django.server": {"handlers": ["console"], "level": "INFO", "propagate": False},
        "csp": {"handlers": ["console"], "level": "WARNING", "propagate": False},
    },
    "root": {"handlers": ["console"], "level": LOG_LEVEL},
}

# ---- Chatbot / AI ---------------------------------------------------------
# Leave keys empty to use the built-in FAQ/service answering engine.
# If a key is set, the chatbot asks the AI provider on the SERVER (keys are never sent to the browser).
ANTHROPIC_API_KEY = os.getenv("ANTHROPIC_API_KEY", "")
OPENAI_API_KEY = os.getenv("OPENAI_API_KEY", "")
AI_MODEL = os.getenv("AI_MODEL", "")  # optional override; sensible defaults are used otherwise
CHATBOT_RATE_LIMIT_PER_MINUTE = int(os.getenv("CHATBOT_RATE_LIMIT_PER_MINUTE", "12"))
# After this many consecutive AI-provider failures, answer from the built-in
# engine for CHATBOT_AI_COOLDOWN_SECONDS instead of waiting on the provider.
CHATBOT_AI_FAILURE_THRESHOLD = int(os.getenv("CHATBOT_AI_FAILURE_THRESHOLD", "3"))
CHATBOT_AI_COOLDOWN_SECONDS = int(os.getenv("CHATBOT_AI_COOLDOWN_SECONDS", "120"))

# ---- Security -------------------------------------------------------------
# Baseline hardening aligned with OWASP / US FTC Safeguards + Section 508 hosting.
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Lax"
CSRF_COOKIE_SAMESITE = "Lax"
CSRF_COOKIE_HTTPONLY = False  # JS needs to read the token for fetch() calls

# ---- Session / retention policy -----------------------------------------
# Privileged (staff/superuser) sessions expire after this much inactivity,
# independently of SESSION_COOKIE_AGE (which stays two weeks for clients).
STAFF_SESSION_IDLE_SECONDS = int(os.getenv("STAFF_SESSION_IDLE_SECONDS", str(8 * 3600)))
CHAT_RETENTION_DAYS = int(os.getenv("CHAT_RETENTION_DAYS", "180"))
AUDIT_LOG_RETENTION_DAYS = int(os.getenv("AUDIT_LOG_RETENTION_DAYS", "365"))
# Failed sign-ins/2FA/reset attempts each leave one throttle row; prune the rest.
THROTTLE_RETENTION_DAYS = int(os.getenv("THROTTLE_RETENTION_DAYS", "30"))
# Bump this date whenever the Terms/Privacy text changes: registration records
# which version each user accepted, and the profile page asks them to re-accept.
POLICY_VERSION = os.getenv("POLICY_VERSION", "2026-12-05")

# ---- Security headers ----------------------------------------------------
# Set CSP_ENABLED=False only as a temporary rollback; the policy is strict
# (no external scripts, no inline scripts) and is enforced by middleware.
CSP_ENABLED = os.getenv("CSP_ENABLED", "True").lower() == "true"
# Browser CSP violations are POSTed here (empty disables reporting) so a
# silently-breaking policy shows up in the logs instead of going unnoticed.
CSP_REPORT_URI = os.getenv("CSP_REPORT_URI", "/csp-report/").strip()
X_FRAME_OPTIONS = "DENY"
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_REFERRER_POLICY = "strict-origin-when-cross-origin"
SECURE_CROSS_ORIGIN_OPENER_POLICY = "same-origin"
# Reject session fixation; log users out on password change.
SESSION_EXPIRE_AT_BROWSER_CLOSE = os.getenv("SESSION_EXPIRE_AT_BROWSER_CLOSE", "False").lower() == "true"

if not DEBUG:
    SECURE_SSL_REDIRECT = os.getenv("SECURE_SSL_REDIRECT", "True").lower() == "true"
    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True
    SECURE_HSTS_SECONDS = int(os.getenv("SECURE_HSTS_SECONDS", "31536000"))
    # Opt-in: only enable once every subdomain is HTTPS-only and you intend to
    # submit the domain to the HSTS preload list.
    SECURE_HSTS_INCLUDE_SUBDOMAINS = os.getenv("SECURE_HSTS_INCLUDE_SUBDOMAINS", "False").lower() == "true"
    SECURE_HSTS_PRELOAD = os.getenv("SECURE_HSTS_PRELOAD", "False").lower() == "true"

    # ---- Production fail-fast -------------------------------------------
    # Refuse to boot with a development SECRET_KEY, no real ALLOWED_HOSTS or a
    # single-writer SQLite file; see config/production.py for the messages.
    from config.production import email_warning, enforce_production_settings

    enforce_production_settings(
        secret_key=SECRET_KEY,
        allowed_hosts=ALLOWED_HOSTS,
        database_engine=DATABASES["default"]["ENGINE"],
        allow_sqlite=ALLOW_SQLITE,
        email_backend=EMAIL_BACKEND,
        email_host=EMAIL_HOST,
        email_use_tls=EMAIL_USE_TLS,
        email_use_ssl=EMAIL_USE_SSL,
    )
    _email_warning = email_warning(EMAIL_BACKEND, DEFAULT_FROM_EMAIL)
    if _email_warning:
        sys.stderr.write(f"Django settings warning: {_email_warning}\n")

# ---- Error tracking ------------------------------------------------------
# Opt-in: set SENTRY_DSN to ship exceptions to Sentry. Request bodies are never
# attached, so passwords and reset links cannot leak into an issue.
SENTRY_DSN = os.getenv("SENTRY_DSN", "").strip()
if SENTRY_DSN:
    try:
        import sentry_sdk
        from sentry_sdk.integrations.django import DjangoIntegration
    except ImportError:  # requirements.txt ships it, but never crash the app
        sys.stderr.write(
            "Django settings warning: SENTRY_DSN is set but sentry-sdk is not installed.\n"
        )
    else:
        try:
            sentry_sdk.init(
                dsn=SENTRY_DSN,
                environment=os.getenv("SENTRY_ENVIRONMENT", "development" if DEBUG else "production"),
                release=os.getenv("SENTRY_RELEASE") or None,
                traces_sample_rate=float(os.getenv("SENTRY_TRACES_SAMPLE_RATE", "0")),
                send_default_pii=False,
                max_request_body_size="never",
                integrations=[DjangoIntegration()],
            )
        except Exception:  # a malformed DSN must not stop the site booting
            sys.stderr.write("Django settings warning: could not initialise Sentry from SENTRY_DSN.\n")
