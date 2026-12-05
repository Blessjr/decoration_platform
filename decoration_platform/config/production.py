"""Fail-fast checks for deployments running with ``DEBUG=False``.

Importing ``config.settings`` with ``DEBUG=False`` calls :func:`production_errors`
and refuses to start if the process would run with development defaults. Every
message names the variable to fix, so a misconfigured deploy fails loudly at
start-up instead of serving traffic with a known secret or a single-writer
database.

Keep the checks pure (plain arguments in, messages out) so they can be tested
without reloading settings.
"""
from django.core.exceptions import ImproperlyConfigured

# The literal default in config/settings.py; anyone who never edited .env keeps it.
DEV_SECRET_KEY = "dev-only-change-this-secret-key-please"
DEV_HOSTS = {"127.0.0.1", "localhost", "testserver"}

# Django's own startproject key is 50 characters; anything shorter is guessable
# or a placeholder.
MIN_SECRET_KEY_LENGTH = 50

_SQLITE_HINT = (
    "DATABASE_URL still points at SQLite, which serialises every write and cannot "
    "back concurrent gunicorn workers. Point DATABASE_URL at PostgreSQL, e.g. "
    "postgres://user:password@host:5432/dbname?sslmode=require, then run "
    "`python manage.py migrate`. For a deliberate single-process deployment, set "
    "ALLOW_SQLITE=True to accept the trade-off."
)

_SECRET_HINT = (
    "Generate one with "
    "`python -c \"import secrets; print(secrets.token_urlsafe(64))\"` and set "
    "SECRET_KEY in .env (or the platform's environment variables)."
)

_EMAIL_HINT = (
    "EMAIL_BACKEND is still the console backend, so password-reset and "
    "email-verification messages are only printed to the server log and never "
    "delivered. Configure SMTP (EMAIL_HOST, EMAIL_HOST_USER, EMAIL_HOST_PASSWORD, "
    "EMAIL_BACKEND=django.core.mail.backends.smtp.EmailBackend) before inviting "
    "real users."
)


def production_errors(*, secret_key, allowed_hosts, database_engine, allow_sqlite):
    """Return human-readable problems that block a production start."""
    errors = []

    if not secret_key or secret_key == DEV_SECRET_KEY:
        errors.append("SECRET_KEY is still the development default. " + _SECRET_HINT)
    elif len(secret_key) < MIN_SECRET_KEY_LENGTH:
        errors.append(
            f"SECRET_KEY is only {len(secret_key)} characters long; use at least "
            f"{MIN_SECRET_KEY_LENGTH}. " + _SECRET_HINT
        )

    hosts = {str(host).strip().lower() for host in allowed_hosts}
    if "*" in hosts:
        errors.append(
            "ALLOWED_HOSTS contains '*', which disables Host-header validation and "
            "lets any domain reach this deployment. List the real hostnames."
        )
    elif hosts <= DEV_HOSTS:
        errors.append(
            "ALLOWED_HOSTS only lists local development hosts "
            "(127.0.0.1, localhost, testserver). Set the public hostname, e.g. "
            "ALLOWED_HOSTS=example.com,www.example.com."
        )

    if database_engine.endswith("sqlite3") and not allow_sqlite:
        errors.append(_SQLITE_HINT)

    return errors


def email_warning(email_backend):
    """Return a warning when production would silently swallow emails, else None."""
    if email_backend.endswith(("console.EmailBackend", "locmem.EmailBackend", "dummy.EmailBackend")):
        return _EMAIL_HINT
    return None


def enforce_production_settings(**kwargs):
    """Raise ImproperlyConfigured listing every production problem at once."""
    errors = production_errors(**kwargs)
    if errors:
        raise ImproperlyConfigured(
            "Refusing to start with DEBUG=False: the deployment is not configured "
            "for production.\n  - " + "\n  - ".join(errors)
        )
