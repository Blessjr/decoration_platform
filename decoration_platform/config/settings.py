"""
Django settings for the Decoration Platform.

Development defaults work out of the box. For production, set the values in
a `.env` file (see `.env.example`) and set DEBUG=False.
"""
import os
from pathlib import Path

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
ALLOWED_HOSTS = env_list("ALLOWED_HOSTS", "127.0.0.1,localhost,testserver")

# ---- Hosting platforms (Vercel / Render / Railway / Fly / AWS) ----------
# Behind a PaaS, trust the proxy's forwarded protocol so HTTPS redirects +
# secure cookies work (no SSL-redirect loop). ALLOWED_HOSTS must include the
# public domain; we auto-allow Vercel domains + the Vercel-provided host vars.
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")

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
_add_host(".vercel.app")   # match any *.vercel.app deployment
_add_host(".onrender.com")
_add_host(".up.railway.app")
_add_host(".fly.dev")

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
    "https://*.vercel.app",
):
    _add_origin(_o)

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
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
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
        ],
    },
}]

WSGI_APPLICATION = "config.wsgi.application"
ASGI_APPLICATION = "config.asgi.application"

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": BASE_DIR / "db.sqlite3",
    }
}

AUTH_USER_MODEL = "accounts.User"
AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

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

# ---- Localization of site copy -------------------------------------------
SITE_LANGUAGE = os.getenv("SITE_LANGUAGE", "en")

STATIC_URL = "static/"
STATICFILES_DIRS = [BASE_DIR / "static"]
STATIC_ROOT = BASE_DIR / "staticfiles"
MEDIA_URL = "media/"
MEDIA_ROOT = BASE_DIR / "media"

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
LOGIN_URL = "accounts:login"
LOGIN_REDIRECT_URL = "accounts:dashboard"
LOGOUT_REDIRECT_URL = "core:home"

# ---- Uploads -------------------------------------------------------------
MAX_IMAGE_UPLOAD_MB = int(os.getenv("MAX_IMAGE_UPLOAD_MB", "10"))
MAX_VIDEO_UPLOAD_MB = int(os.getenv("MAX_VIDEO_UPLOAD_MB", "100"))
FILE_UPLOAD_MAX_MEMORY_SIZE = 5 * 1024 * 1024  # larger files stream to disk
DATA_UPLOAD_MAX_MEMORY_SIZE = 5 * 1024 * 1024  # non-file form data only

# ---- Email (console by default so notifications are visible in the terminal)
EMAIL_BACKEND = os.getenv("EMAIL_BACKEND", "django.core.mail.backends.console.EmailBackend")
EMAIL_HOST = os.getenv("EMAIL_HOST", "")
EMAIL_PORT = int(os.getenv("EMAIL_PORT", "587"))
EMAIL_HOST_USER = os.getenv("EMAIL_HOST_USER", "")
EMAIL_HOST_PASSWORD = os.getenv("EMAIL_HOST_PASSWORD", "")
EMAIL_USE_TLS = os.getenv("EMAIL_USE_TLS", "True").lower() == "true"
DEFAULT_FROM_EMAIL = os.getenv("DEFAULT_FROM_EMAIL", "no-reply@decoration.local")

# ---- Chatbot / AI ---------------------------------------------------------
# Leave keys empty to use the built-in FAQ/service answering engine.
# If a key is set, the chatbot asks the AI provider on the SERVER (keys are never sent to the browser).
ANTHROPIC_API_KEY = os.getenv("ANTHROPIC_API_KEY", "")
OPENAI_API_KEY = os.getenv("OPENAI_API_KEY", "")
AI_MODEL = os.getenv("AI_MODEL", "")  # optional override; sensible defaults are used otherwise
CHATBOT_RATE_LIMIT_PER_MINUTE = int(os.getenv("CHATBOT_RATE_LIMIT_PER_MINUTE", "12"))

# ---- Security -------------------------------------------------------------
# Baseline hardening aligned with OWASP / US FTC Safeguards + Section 508 hosting.
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Lax"
CSRF_COOKIE_SAMESITE = "Lax"
CSRF_COOKIE_HTTPONLY = False  # JS needs to read the token for fetch() calls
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
