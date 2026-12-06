# Deployment Guide

Run book for taking the Decoration Platform from a development checkout to a
production deployment. The application refuses to start with development
defaults when `DEBUG=False` (see `config/production.py`), so every step below
either satisfies a guard or is called out explicitly.

## 1. Prerequisites

- Python 3.12+
- PostgreSQL 14+ (SQLite is refused in production — it serialises writes and
  cannot back concurrent workers)
- A reverse proxy terminating TLS (nginx, Caddy, or a platform load balancer)
- Optional but recommended: Redis (shared cache / sessions) and an SMTP relay

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.lock   # pinned; use requirements.txt only to add deps
```

## 2. Environment

Copy `.env.example` to `.env` and fill in every value. Production start-up
fails loudly if any of these are missing or left at a development default:

| Variable | Notes |
|----------|-------|
| `DEBUG` | Must be `False`. |
| `SECRET_KEY` | ≥ 50 chars, random. `python -c "import secrets; print(secrets.token_urlsafe(64))"` |
| `ALLOWED_HOSTS` | Comma-separated production hostnames. |
| `DATABASE_URL` | `postgres://user:pass@host:5432/dbname`. |
| `EMAIL_BACKEND` | `django.core.mail.backends.smtp.EmailBackend`. |
| `EMAIL_HOST`, `EMAIL_HOST_USER`, `EMAIL_HOST_PASSWORD`, `DEFAULT_FROM_EMAIL` | SMTP relay credentials. |
| `REDIS_URL` | Optional; falls back to a per-process cache without it. |
| `SENTRY_DSN` | Optional; Sentry is only initialised when set. |
| `CDN_URL` | Optional; serves static/media from a CDN when set. |

## 3. Database

```bash
python manage.py migrate
python manage.py collectstatic --noinput
```

Create the first administrator with `python manage.py createsuperuser`, not with
the demo seed. `seed_demo` exists for local development only.

## 4. Run

```bash
gunicorn config.wsgi:application --workers 3 --bind 127.0.0.1:8000
```

Point the reverse proxy at the gunicorn socket and terminate TLS there. Keep
`DEBUG=False` and never expose gunicorn directly to the internet.

## 5. Verify before switching traffic

```bash
python manage.py check --deploy     # Django's own production checks
python manage.py makemigrations --check --dry-run
python manage.py test
curl -fsS https://your-domain/healthz/   # returns 200 with {"status": "ok"}
```

`/healthz/` reports `503` when the database or cache is unreachable and sends
`Cache-Control: no-store` so proxies never cache it.

## 6. Background and cron

- `python manage.py prune_chat` — deletes chat messages older than
  `CHAT_RETENTION_DAYS` (default 180).
- `python manage.py prune_audit_log` — trims the audit log beyond
  `AUDIT_LOG_RETENTION_DAYS` (default 365).
- `python manage.py prune_throttle` — clears expired sign-in throttle counters
  beyond `THROTTLE_RETENTION_DAYS` (default 30).

All three accept `--days` and `--dry-run`. Schedule them daily (or via your
platform's scheduler). They are safe to run while serving traffic. Also run
`python manage.py verify_audit_log` on a schedule; it exits non-zero if the
SHA-256 chain has been broken.

## 7. Pre-launch data cleanup

The audit flagged demo data as a launch blocker (C-2):

- `seed_demo` creates development accounts (`admin`, `owner`, `client1`…
  `client4`) and sample content. `seed_demo --reset` removes the content but
  **never removes the users**.
- Delete demo users explicitly before launch, or start from an empty database
  and create real accounts with `createsuperuser`.
- Do not copy `db.sqlite3` into production; production uses PostgreSQL.

## 8. Observability

- Set `SENTRY_DSN` to capture unhandled exceptions.
- Watch `/healthz/` from your uptime monitor.
- Django's `LOGGING` settings route to stdout; the platform's log collector
  picks it up.

## 9. Incident checklist

1. `/healthz/` returns 503 → check database and Redis connectivity first.
2. Emails not arriving → `python manage.py send_test_email --to ops@example.com`
   verifies the SMTP relay without touching a real user.
3. AI chat degraded → the circuit breaker in `chatbot/engine.py` opens after
   repeated upstream failures and serves FAQ/intent answers instead; it closes
   automatically once the upstream recovers.
