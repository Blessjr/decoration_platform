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
| `ADMINS` | Recommended; comma-separated inboxes for 500-error emails. |
| `LOG_LEVEL` | Optional; defaults to `INFO`. |
| `CSP_REPORT_URI` | Optional; defaults to `/csp-report/`, empty disables CSP reporting. |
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

The proxy must serve `/static/` and `/media/` itself (Django never should) and
forward everything else. Static filenames are content-hashed by
`ManifestStaticFilesStorage`, so they can be cached hard; uploaded media is
not hashed, so keep its cache short. Both need `X-Content-Type-Options:
nosniff` — Django's security middleware only runs on proxied app responses,
not on files the proxy serves directly.

```nginx
server {
    listen 443 ssl http2;
    server_name example.com;
    ssl_certificate     /etc/letsencrypt/live/example.com/fullchain.pem;
    ssl_certificate_key /etc/letsencrypt/live/example.com/privkey.pem;

    client_max_body_size 120m;   # >= MAX_VIDEO_UPLOAD_MB with slack

    location /static/ {
        alias /srv/decoration/staticfiles/;
        add_header X-Content-Type-Options nosniff always;
        add_header Cache-Control "public, max-age=31536000, immutable" always;
    }

    location /media/ {
        alias /srv/decoration/media/;
        add_header X-Content-Type-Options nosniff always;
        # Not content-hashed: a re-upload under the same name must show up.
        add_header Cache-Control "public, max-age=86400" always;
    }

    location / {
        proxy_pass http://127.0.0.1:8000;
        proxy_set_header Host $host;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;   # SECURE_PROXY_SSL_HEADER
        proxy_read_timeout 60s;                       # AI chat calls are slow
    }
}
```

Equivalent Caddy (automatic TLS):

```
example.com {
    encode gzip
    handle_path /static/* {
        root * /srv/decoration/staticfiles
        header X-Content-Type-Options nosniff
        header Cache-Control "public, max-age=31536000, immutable"
        file_server
    }
    handle_path /media/* {
        root * /srv/decoration/media
        header X-Content-Type-Options nosniff
        header Cache-Control "public, max-age=86400"
        file_server
    }
    reverse_proxy 127.0.0.1:8000
}
```

Set `CDN_URL` instead if a CDN fronts assets: `collectstatic` output must be
synced to the bucket and the buckets' cache rules should mirror the above.
After every deploy that changes assets, `collectstatic` runs as part of §3 —
hashed names make old and new URLs coexist, so no proxy purge is needed.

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
  picks it up. HTTP 500s are additionally emailed to `ADMINS` (comma-separated
  `Name <email>` entries) once `DEBUG=False`; `LOG_LEVEL` controls verbosity.
- Browser CSP violations POST to `/csp-report/` and are logged under the `csp`
  logger — a warning there means a policy change or third-party script is
  silently blocked. Reports are size-capped and rate-limited per IP
  (`CSP_REPORT_URI` disables reporting when set empty).

## 9. Backups

- Enable nightly `pg_dump` (or the platform's automated backups) with at least
  30 days of retention, stored outside the app's host.
- Also back up the `media/` directory (or the object-storage bucket) — it is
  not in the database.
- **Restore drill (do this once before launch and after any backup-policy
  change):**

  ```bash
  pg_restore --clean --if-exists -d $DATABASE_URL backup.dump
  python manage.py migrate
  python manage.py verify_audit_log   # chain must still verify after restore
  ```

  Record the date and result. A backup that has never been restored is not a
  backup.

## 10. Rollback

1. Keep the previous release's image/tag or git SHA; deployments should be
   immutable (image) or a `git revert` of the merge commit.
2. If a migration has already run, do not blindly roll back the code over a
   newer schema. Prefer a forward fix; if a reverse migration exists and is
   safe, run it explicitly before deploying the old code.
3. Verify `/healthz/` returns 200 after the rollback.

## 11. Secret and key rotation

- `SECRET_KEY`: rotating it invalidates all sessions and signed values
  (password-reset links, deletion tokens). Do it during a low-traffic window
  and tell users they will be signed out.
- SMTP password and `SENTRY_DSN`: rotate in the relay/Sentry console, update
  `.env`, restart gunicorn.
- Database credentials: rotate in PostgreSQL, update `DATABASE_URL`, restart.
- Admin/recovery codes: regenerating a staff member's 2FA recovery codes
  invalidates the old set (see README §5).
- After rotation, re-run `send_test_email` and one password-reset round trip.

## 12. Incident checklist

1. `/healthz/` returns 503 → check database and Redis connectivity first.
2. Emails not arriving → `python manage.py send_test_email --to ops@example.com`
   verifies the SMTP relay without touching a real user.
3. AI chat degraded → the circuit breaker in `chatbot/engine.py` opens after
   repeated upstream failures and serves FAQ/intent answers instead; it closes
   automatically once the upstream recovers.
