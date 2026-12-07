# Decoration Platform

A professional, accessible, responsive decoration website for **all types of decoration** (events, homes, offices, rentals, seasonal…) with **four separate working areas**: Client, Owner, Admin and Chatbot.
Built with Django 5.2 (Python 3.10+). Works offline with SQLite; no paid service needed.

## 1. Quick start

```bash
python3 -m venv .venv
source .venv/bin/activate            # Windows: .venv\Scripts\Activate.ps1
pip install -r requirements.txt
cp .env.example .env                 # Windows: copy .env.example .env
python manage.py migrate
python manage.py seed_demo           # optional: demo accounts, services, pictures, bookings, reviews
python manage.py runserver
```

Open <http://127.0.0.1:8000/>

Demo logins (after `seed_demo`; one random password is generated and printed in the terminal when
the command runs, and is shared by all five accounts):

| Role   | Username                | Lands on        |
|--------|-------------------------|-----------------|
| Admin  | `admin`                 | /admin-panel/   |
| Owner  | `owner`                 | /owner/         |
| Client | `client1` … `client4`   | /client/        |

Without demo data: `python manage.py createsuperuser` (that account is an Admin), then in the
Admin dashboard → **Users & roles → Create account** make the Owner account.
**Change or delete the demo accounts before going live.**

## 2. Project structure (one folder per working area)

```text
config/          settings + root URLs
core/            shared: site branding (name/logo), notifications, public pages (home, about, contact, reviews)
accounts/        user model with roles (CLIENT / OWNER / ADMIN), login, signup, profile
catalog/         services + portfolio models, public services/gallery pages
bookings/        Booking + Review models and the booking rules (services.py)
client_portal/   CLIENT area   → /client/
owner_portal/    OWNER area    → /owner/
admin_portal/    ADMIN area    → /admin-panel/
chatbot/         CHATBOT: AI/FAQ engine, chat widget, FAQ + conversation management
messaging/       client ↔ owner conversations (inbox, threads, unread counts)
templates/       shared layouts (public site + dashboard shell)
```

## 3. Working plan: what each area does

**Public website** — home, services (search + categories), service detail, **gallery of photos, videos and
"snapshots" of the owner at work** (publicity), customer reviews, about, contact.

**Client area (`/client/`)** — sign up free → browse services → *Book now* (date, time, place, guests,
budget, notes) → follow status (Pending / Accepted / Declined / Completed / Cancelled) → cancel an open
booking → leave a rating + review (marked "Verified booking" if they have a completed booking) → notifications.

**Owner area (`/owner/`)**

- Overview: requests waiting, upcoming events, monthly chart, status breakdown, latest reviews.
- Bookings: open a request, **Accept** (optionally with quoted price + message) or **Decline** (with reason);
  mark completed or cancel later. A warning shows if you already accepted another booking that day.
- Calendar: month view of all events.
- Services: add / edit / hide / delete packages and categories.
- Photos & videos: upload **photos, videos (MP4/WebM/MOV) or snapshots**, or paste a YouTube/Vimeo link;
  publish, hide, edit or delete. Published items show instantly on the public gallery and home page.
- Reviews: reply publicly, hide/show.
- **Website settings: change the website name, logo, favicon, color, tagline, hero image, contact details,
  social links and chatbot on/off — any time, live immediately.**
- Chatbot: teach it FAQs, read conversations.

**Admin area (`/admin-panel/`)** — platform stats; users & roles (create owner accounts, change roles,
activate/deactivate); all bookings; review moderation (hide/delete); chatbot FAQs and chat logs.
Superusers also get the raw database admin at `/django-admin/`.

**Chatbot (`/chatbot/`)** — floating chat bubble on the public site and client area. It answers about
services, prices, booking steps, contact and reviews, with buttons linking to the right page.

- *Built-in mode (default):* answers from your services + FAQs + common intents.
- *AI mode:* put `ANTHROPIC_API_KEY` **or** `OPENAI_API_KEY` in `.env`. The server then asks the AI model,
  giving it your services, prices, FAQs and contact info as context, and falls back to built-in answers if the
  AI is unreachable. Keys never reach the browser. Messages are logged and rate-limited.

## 4. Security notes already handled

- Role checks on every dashboard view; public sign-up can only create clients.
- All state changes are POST + CSRF protected; chatbot endpoint enforces CSRF.
- Upload validation (type, size, real-image and video-signature checks). Photos are re-encoded to strip
  EXIF/metadata and cap dimensions; avatars get random filenames, and video containers are signature-checked.
- Chat input stripped of HTML and rendered as text.
- Deactivated users cannot log in; admins can't edit themselves or other admins (unless superuser).
- Strict Content-Security-Policy (`script-src 'self'`), Permissions-Policy, CORP and standalone error pages.
  Django's own admin gets a relaxed inline-script policy; the public site has no inline scripts.
- Sign-in is throttled per account (5 failures) and per IP (20 failures) in a 15-minute window,
  with a 15-minute lockout; counters live in the database so every worker enforces them and are cleared
  by a successful sign-in.
- Password reset (signed, single-use, one hour), password change and email verification are built in.
  Reset requests are rate-limited and reveal nothing about whether an address exists.
- TOTP two-factor authentication can be enabled by any user in **My profile**; set
  `REQUIRE_STAFF_2FA=True` to require it for owner/admin/staff accounts before they can open a dashboard.
- Passwords use Argon2 and must be at least 12 characters.
- Staff/superuser sessions expire after `STAFF_SESSION_IDLE_SECONDS` of inactivity (default 8 h).
- Authentication events (sign-in, sign-out, failures), booking decisions and branding changes are written to
  the append-only `AuditLog`; entries cannot be edited in place.
- Booking creates accept an idempotency key, so a double submit or retried POST creates one booking.

## 5. Before going live

> Step-by-step run book: see **[DEPLOYMENT.md](DEPLOYMENT.md)** (environment, migrate, gunicorn,
> health check, cron jobs, demo-data cleanup, incident checklist). CI runs `manage.py check --deploy`,
> `makemigrations --check`, the full test suite and `pip-audit` on every push
> (`.github/workflows/ci.yml`); `requirements.lock` is the pinned install set and CI fails if it
> drifts from `requirements.txt`.

- `DEBUG=False`, a strong `SECRET_KEY`, correct `ALLOWED_HOSTS` and `CSRF_TRUSTED_ORIGINS` in `.env`.
  With `DEBUG=False` the app now **refuses to start** if `SECRET_KEY` is still the development
  default (or shorter than 50 characters), `ALLOWED_HOSTS` contains no real hostname or `*`, or the
  database is SQLite without `ALLOW_SQLITE=True`. The error lists every problem at once, so a
  misconfigured deploy fails at boot instead of serving traffic.
- Behind a proxy, set `TRUST_X_FORWARDED_PROTO=True`; set `TRUST_X_FORWARDED_FOR=True` only when the proxy
  overwrites the header. Wildcard PaaS hosts are opt-in via `ALLOW_PAAS_WILDCARD_HOSTS=True` (prefer the exact
  platform host variables). Trusting these headers without a proxy lets clients spoof HTTPS or their IP.
- Set `DATABASE_URL` to PostgreSQL (see *Database* below) and move media to persistent storage
  (S3/Cloudinary) instead of local `media/`; serve with gunicorn + nginx and run `python manage.py collectstatic`.
- Configure a real email relay (`.env`) — by default messages are only printed in the terminal, which the
  app warns about while `DEBUG=False`. Resend is a good default (free tier, SMTP on 587):
  create an API key at resend.com/api-keys, verify your sending domain (SPF + DKIM) at
  resend.com/domains, then set `EMAIL_HOST=smtp.resend.com`, `EMAIL_PORT=587`, `EMAIL_HOST_USER=resend`,
  `EMAIL_HOST_PASSWORD=<api key>`, `EMAIL_USE_TLS=True`, `EMAIL_USE_SSL=False` and a `DEFAULT_FROM_EMAIL`
  on that verified domain. Postmark, Mailgun, SendGrid, Brevo and SES use the same settings with their own
  host/credentials; `.env.example` lists the hosts. Use `EMAIL_USE_SSL=True` with `EMAIL_USE_TLS=False`
  for implicit TLS on port 465. Keep `EMAIL_TIMEOUT` (default 10 s) so a slow relay cannot stall a request.
  Confirm the whole path with `python manage.py send_test_email --to you@yourdomain.com`, then run one
  password reset and one verification from a real account; for deliverability publish SPF, DKIM and a
  DMARC record and send from a dedicated subdomain (e.g. `mail.example.com`).
- Run `python manage.py seed_demo` **never** in production: it creates a superuser with known
  usernames and refuses to run with `DEBUG=False` unless `--force` is passed.
- Schedule retention jobs (cron/systemd timer): `python manage.py prune_chat`
  (`CHAT_RETENTION_DAYS`, default 180), `python manage.py prune_audit_log`
  (`AUDIT_LOG_RETENTION_DAYS`, default 365) and `python manage.py prune_throttle`
  (`THROTTLE_RETENTION_DAYS`, default 30) for the rate-limit table, which gains a row on every
  failed sign-in/2FA/reset attempt. All three support `--days` and `--dry-run`.
- Check the audit log after every deploy and on a schedule: `python manage.py verify_audit_log`
  recomputes the SHA-256 chain and exits non-zero if a row was edited or removed. Preserve a copy
  of the table before investigating a failure; the command is a detector, not a repair tool.
- Bump `POLICY_VERSION` whenever the Terms, Privacy, Cookie or Retention text changes. Registration
  stores which version was accepted; the profile page then asks every user to accept the new one,
  and the full acceptance history stays visible.
- Email addresses are unique ignoring case (database constraint `uniq_user_email_ci`). The migration
  that added it renamed any existing duplicates to `<local>+dup<id>@<domain>` and cleared their
  verified flag; re-verify affected accounts if you see them.
- Users can download their data and close their account from the profile page. Deletion is
  two-step: password plus an emailed signed link, valid 24 h and bound to the password hash.
  It anonymises the user in place (bookings are kept as business records) and signs them out.
- Enable `REQUIRE_STAFF_2FA=True` and have every owner/admin enrol an authenticator before launch.
  Enrolling issues eight single-use recovery codes (`accounts/recovery.py`), shown once and stored
  only as SHA-256 digests; a code signs in once at the 2FA prompt and is then dead. Staff can print
  them or keep them in a password manager. Regenerating a set needs the current password and
  invalidates the old set; turning 2FA off deletes the codes. Recovery-code sign-ins are audited
  as `auth.2fa_recovery_used` so a support conversation can be tied to a log entry.
- After existing users have confirmed their addresses, set `REQUIRE_EMAIL_VERIFICATION=True`.
- Restrict `/django-admin/` and `/admin-panel/` to trusted IPs, a VPN, or SSO at the reverse
  proxy; the custom path is obscurity, not access control.
- Decide HSTS scope: set `SECURE_HSTS_INCLUDE_SUBDOMAINS=True` and `SECURE_HSTS_PRELOAD=True`
  only when every subdomain is HTTPS-only (this also clears deploy-check W005/W021).
- The strict CSP is on by default. `CSP_ENABLED=False` is an emergency rollback only; if a new feature needs
  another origin, add it explicitly to the policy in `core/middleware.py` rather than switching CSP off.
  Browser violations are POSTed to `/csp-report/` and logged under the `csp` logger — watch for warnings
  there after a deploy; `CSP_REPORT_URI=""` turns reporting off.
- Large videos: prefer YouTube links; raise `MAX_VIDEO_UPLOAD_MB` only with proper server limits, and set
  the same body-size cap in nginx (`client_max_body_size`) so oversized uploads never reach Django.
- Uploaded media under `/media/` is publicly readable by URL. Use private object storage with signed URLs
  if proposals/client photos must be access-controlled.
- Payments are not included (deposit handled offline); add a mobile-money/payment provider if needed.

### Reliability, caching and monitoring

- **Health probe.** `GET /healthz/` returns `{"status": "ok", "checks": {"database": "ok", "cache": "ok"}}`
  with status 200, or 503 with the failing check named. It runs one `SELECT 1` and one cache round-trip,
  needs no login and never calls the email relay or AI provider, so a third-party outage does not pull the
  site out of the load balancer. Point the platform health check and your uptime monitor at it.
- **Shared cache.** Set `REDIS_URL` (e.g. `redis://127.0.0.1:6379/1`) so every gunicorn worker shares one
  cache; without it each worker keeps its own LocMem copy. `SiteSettings` (read on every page) is cached
  for `SITE_CACHE_SECONDS` (default 300) and invalidated on save/delete, so branding changes appear at once.
  The test runner clears every cache before each test, because Django rolls the database back between
  tests but the cache would otherwise leak state from one test into the next.
- **CDN.** Set `CDN_URL=https://cdn.example.com` to serve `STATIC_URL` and `MEDIA_URL` from a CDN or a
  cookie-less domain; leave it empty for same-origin. Add long `Cache-Control` lifetimes for `/static/` at
  the CDN/proxy; Django does not serve static files in production.
- **Error tracking.** Set `SENTRY_DSN` to send unhandled exceptions to Sentry, GlitchTip or a self-hosted
  compatible server (`SENTRY_ENVIRONMENT`, `SENTRY_RELEASE`, `SENTRY_TRACES_SAMPLE_RATE`). It is opt-in and
  sends no request bodies and no PII, so passwords and reset links cannot appear in an issue.
- **Request transactions.** `DB_ATOMIC_REQUESTS=True` (default) makes each request one transaction, so a
  booking plus its notification plus its audit entry cannot half-save. Turn it off only for a view that
  must stream while holding a transaction open.
- **AI resilience.** Chat requests are retried once on a timeout or 5xx (not on 4xx), and after
  `CHATBOT_AI_FAILURE_THRESHOLD` consecutive failures (3) the AI path is skipped for
  `CHATBOT_AI_COOLDOWN_SECONDS` (120): visitors get the built-in answers instead of waiting on a dead provider.
  The counter is stored in the shared cache, so one broken worker opens the circuit for all of them.
- **Reproducible installs.** `requirements.txt` carries supported ranges; `requirements.lock` pins the exact
  versions currently tested. `pip install -r requirements.lock` on the server, `requirements.txt` for local work.
- **Accessibility.** Pages ship a language attribute, a skip link, labelled form controls, alt text and a
  real button with `aria-expanded`/`aria-controls` for the mobile menu; tests assert these on every public
  page. These are static invariants only — before launch run Lighthouse and axe (or `npx @axe-core/cli`) on
  the live domain and tab through sign-up, booking and checkout-equivalent forms with a keyboard.

### Database (PostgreSQL)

SQLite is fine for local development, but it serialises writes and cannot back concurrent gunicorn
workers, so a production start expects PostgreSQL:

```bash
# .env
DATABASE_URL=postgres://user:password@host:5432/dbname?sslmode=require
DB_CONN_MAX_AGE=600
```

`DATABASE_URL` is parsed with `dj-database-url`, so the `postgres://` URLs from Render, Railway, Fly,
Heroku, Neon, Supabase (and others) work unchanged; keep `?sslmode=require` or your provider's
equivalent. Connections are persistent (`DB_CONN_MAX_AGE`, default 600 s) and health-checked, and are
closed at request end when `CONN_MAX_AGE=0`.

```bash
python manage.py migrate
python manage.py collectstatic --noinput
```

To keep SQLite deliberately (single process, low traffic), set `ALLOW_SQLITE=True`; the start-up guard
then allows it with the trade-off acknowledged in `.env.example`.

## 6. Tests

```bash
python manage.py test      # 165 tests: booking flow, role isolation, security headers, audit chain,
                           # uploads, admin, sign-in lockout, password reset, email verification,
                           # TOTP 2FA and recovery codes, unique email, consent history, data export,
                           # two-step account deletion, production settings guard, demo-seed rules,
                           # retention jobs, the health probe, cache invalidation, dashboard
                           # query budgets, AI retry/circuit breaker, accessibility invariants,
                           # CSP violation reporting, admin error logging, and the
                           # registration -> email -> verify and reset -> email ->
                           # new password flows
```
