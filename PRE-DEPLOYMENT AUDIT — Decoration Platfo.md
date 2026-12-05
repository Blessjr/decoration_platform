PRE-DEPLOYMENT AUDIT — Decoration Platform (Django 5.2)

Verdict: NOT production-ready. The application is functionally solid and already has better-than-average security hygiene for its size, but it has two deployment blockers that would compromise the whole system if shipped as-is, plus several missing controls required by your checklist (brute-force protection, password recovery, consent records, backups/DR, production media serving, non-SQLite database).

No files were modified.  git status  is clean. One verification step generated  staticfiles/ , which I removed.

────────────────────────────────────────────────────────────────────────────────

1. What I actually executed (evidence)

┌──────────────────────────┬────────────────────────────────────────────┬───────────────────────────────────────────────────────────────────────────────────────────────────┐
│ Check                    │ Command                                    │ Result                                                                                            │
├──────────────────────────┼────────────────────────────────────────────┼───────────────────────────────────────────────────────────────────────────────────────────────────┤
│ Test suite               │ python3 manage.py test                     │ 68 tests, OK (57 s)                                                                               │
│ System check             │ manage.py check                            │ 0 issues                                                                                          │
│ Deploy check (current    │ manage.py check --deploy                   │ 6 warnings: W004 HSTS, W008 SSL redirect, W009 weak SECRET_KEY, W012 session cookie, W016 CSRF    │
│ .env)                    │                                            │ cookie, W018 DEBUG=True                                                                           │
│ Deploy check (prod-like  │ DEBUG=False, 64-char key,                  │ Only W005/W021 (HSTS subdomains/preload — documented opt-ins)                                     │
│ env)                     │ ALLOWED_HOSTS=example.com                  │                                                                                                   │
│ Migrations               │ makemigrations --check --dry-run           │ No changes detected                                                                               │
│ Static pipeline          │ collectstatic --noinput                    │ 137 files copied (works)                                                                          │
│ Dependency CVEs          │ pip-audit -r requirements.txt              │ No known vulnerabilities                                                                          │
│ Secret scan              │ git log -p --all pattern scan              │ Only test-fixture passwords; no real secrets in history                                           │
│ Tracked sensitive files  │ git ls-files                               │ .env, db.sqlite3, media/ not tracked ✅                                                           │
│ SQL injection surface    │ grep .raw(/cursor(/extra(                  │ None — ORM only ✅                                                                                │
│ CSRF coverage            │ every template with method="post"          │ 22/22 files have matching csrf_token counts ✅                                                    │
│ XSS sinks                │ grep |safe, innerHTML, eval, mark_safe     │ No user-content |safe; chatbot uses textContent ✅                                                │
└──────────────────────────┴────────────────────────────────────────────┴───────────────────────────────────────────────────────────────────────────────────────────────────┘

Not verified (and not claimed): browser rendering, real-device accessibility, real HTTPS/proxy behaviour, real SMTP, real AI provider calls, load/performance testing, backup restore drill.

────────────────────────────────────────────────────────────────────────────────

2. Architecture

Django 5.2 monolith, server-rendered templates, SQLite, no SPA/API layer, single business (Owner = the business, not a marketplace).

config/      settings, root URLs, wsgi/asgi
core/        SiteSettings singleton, Notification, AuditLog, security middleware,
             CSP, uploads/images, pagination, sitemaps, legal pages
accounts/    custom User (CLIENT/OWNER/ADMIN), login, register, profile
catalog/     ServiceCategory, Service, PortfolioItem (image/video/YouTube)
bookings/    Booking (+ idempotency key, DB constraints), Review, services.py rules
client_portal/ owner_portal/ admin_portal/   role-gated dashboards
chatbot/     built-in FAQ engine + optional Anthropic/OpenAI with role-scoped tools
messaging/   client↔owner conversations

Verified good (credit where due):
-  role_required  decorator on every portal view; superuser escalation rules are deliberate.
- IDOR checks: client queries always filtered by  client=request.user ;  get_object_or_404(..., client=request.user) .
- All state changes POST + CSRF; logout is POST.
- Strict CSP ( script-src 'self' ), Permissions-Policy, CORP,  X-Frame-Options: DENY , nosniff, referrer policy.
- Upload validation: extension allow-list, real-image verification, EXIF-stripping re-encode, video container signature check, size caps.
-  select_for_update  +  transaction.atomic  for booking decisions; DB CheckConstraints for negative money/guests, rating range, one-review-per-client.
- Append-only-by-ORM AuditLog with login/logout/failure signals; staff idle session expiry.
- Idempotency key on bookings with race-safe IntegrityError handling.
- Pagination everywhere;  select_related /annotate used in dashboards.
- No hardcoded secrets; keys server-side only.

────────────────────────────────────────────────────────────────────────────────

3. Findings

Severity summary

┌──────┬──────────────────────────────────────────────────────────────────┬──────────┐
│ #    │ Finding                                                          │ Severity │
├──────┼──────────────────────────────────────────────────────────────────┼──────────┤
│ C-1  │ Production settings not enforced (DEBUG/secret/hosts)            │ Critical │
│ C-2  │ Demo database + published superuser password + live user row     │ Critical │
│ H-1  │ No brute-force protection on authentication                      │ High     │
│ H-2  │ Uploaded media is not served in production                       │ High     │
│ H-3  │ SQLite is the only database backend                              │ High     │
│ H-4  │ No password reset, no email verification                         │ High     │
│ H-5  │ Consent accepted but never recorded                              │ High     │
│ H-6  │ No backup, restore, DR, monitoring or health check               │ High     │
│ H-7  │ No account deletion / data export self-service                   │ High     │
│ H-8  │ AI subprocessor use not disclosed; unbounded AI input            │ High     │
│ H-9  │ Email addresses not unique                                       │ High     │
│ H-10 │ No CI/CD, no production WSGI server pinning                      │ High     │
│ M-1  │ Weak password policy / PBKDF2 only / no 2FA for staff            │ Medium   │
│ M-2  │ Audit log not tamper-evident; coverage gaps                      │ Medium   │
│ M-3  │ Upload filenames enumerable/collidable; media same-origin        │ Medium   │
│ M-4  │ Invalid default AI model IDs → AI mode silently fails            │ Medium   │
│ M-5  │ No caching layer / cache invalidation / CDN config               │ Medium   │
│ M-6  │ Legal documents incomplete; "Last updated" is render-time        │ Medium   │
│ M-7  │ No SECRET_KEY rotation or session-invalidation procedure         │ Medium   │
│ M-8  │ No LOGGING / ADMINS / SERVER_EMAIL configuration                 │ Medium   │
│ M-9  │ Django admin reachable at predictable path, no 2FA/IP allow-list │ Medium   │
│ M-10 │ Global/anon rate limits only per chat session                    │ Medium   │
│ M-11 │ No ATOMIC_REQUESTS; multi-write views non-atomic                 │ Medium   │
│ M-12 │ AI calls lack retry/backoff/circuit breaker                      │ Medium   │
│ M-13 │ Email backend defaults to console (notifications go to stdout)   │ Medium   │
│ L-1  │ Dependencies unpinned, no lockfile/hashes                        │ Low      │
│ L-2  │ Dead code / unused setting / noop line                           │ Low      │
│ L-3  │ N+1 query in chatbot conversation list                           │ Low      │
│ L-4  │ Duplicate test module names (tests.py + tests_audit.py)          │ Low      │
│ L-5  │ testserver in default ALLOWED_HOSTS                              │ Low      │
│ L-6  │ Accessibility implemented but not verified in a browser          │ Low      │
│ L-7  │ No CSP violation reporting                                       │ Low      │
└──────┴──────────────────────────────────────────────────────────────────┴──────────┘

────────────────────────────────────────────────────────────────────────────────

CRITICAL

C-1 — Production settings are not enforced; the shipped  .env  is a development config
- Description:  config/settings.py  defaults  DEBUG=True ,  SECRET_KEY="dev-only-change-this-secret-key-please" , and the checked-in  .env  has  DEBUG=True , a 38-character key, and  ALLOWED_HOSTS=...,.vercel.app  (wildcard host).
- Impact: With  DEBUG=True  Django serves tracebacks, settings, SQL and local variables on error; wildcard hosts allow Host-header attacks and cache poisoning; a short/shared key weakens session and CSRF signing.  check --deploy  reports 6 warnings in this state.
- Files:  config/settings.py:24-27 ,  .env ,  .env.example .
- Remediation: Fail fast at startup when  DEBUG=False  and ( SECRET_KEY  missing/short/default,  ALLOWED_HOSTS  empty or wildcard). Generate a ≥64-char key. Remove  .vercel.app  unless deliberately deploying there. Keep the dev default only when  DEBUG=True .
- Validation:  DEBUG=False ALLOWED_HOSTS=example.com manage.py check --deploy  → 0 warnings (already proven possible); add a unit test that importing settings with prod flags and no key raises  ImproperlyConfigured .

C-2 — Local  db.sqlite3  contains a superuser with the published password  Demo12345!  plus what looks like a real customer record
- Description:  seed_demo  creates  admin  (superuser),  owner ,  client1..4  with password  Demo12345! , documented in  README.md ; the local DB also holds  jasonfranckkenmognw@gmail.com . The file is gitignored (good) but sits in the project root and is the default  DATABASES  target.
- Impact: Copying the project folder or the DB to a server grants anyone who read the README full superuser access and exposes a real person's account data.
- Files:  db.sqlite3 ,  core/management/commands/seed_demo.py:73 ,  README.md .
- Remediation: Never ship the local DB. Add an explicit deployment guard: refuse to start if demo users exist or if  seed_demo  has ever run in production. Generate demo passwords randomly and print once, or block  seed_demo  when  DEBUG=False . Purge the real-looking account from the committed-to-deploy artifact.
- Validation: On staging,  python manage.py shell -c "..."  asserting no user has username in  {admin, owner, client1..4} ; startup guard test.

────────────────────────────────────────────────────────────────────────────────

HIGH

H-1 — No brute-force protection on authentication
- Description:  accounts/urls.py  exposes  login/  with Django's default  LoginView ; failures are only logged. There is no attempt counter, lockout, IP/username throttle, CAPTCHA, or backoff.  pip list  shows no  django-axes .
- Impact: Unlimited credential stuffing / password spraying against client, owner and admin accounts. Combined with C-2's known credentials this is a direct takeover path.
- Files:  accounts/urls.py ,  accounts/views.py ,  config/settings.py .
- Remediation: Per-IP + per-username sliding-window throttle with exponential delay (cache- or DB-backed), temporary lockout after N failures, audit event on lockout, generic error text. Add optional TOTP for staff (H-1 also covers MFA requirement). Consider  django-axes  (verify it is maintained for 5.2) or a small custom middleware using the existing  AuditLog /cache.
- Validation: Test: 6 failed logins → 7th returns 429/locked message and no authentication; owner/admin lockout is enforced server-side; successful login clears the counter.

H-2 — Uploaded media is not served in production
- Description:  config/urls.py  only adds  static(MEDIA_URL, ...)  inside  if settings.DEBUG . There is no nginx/Caddy/whitenoise media route and no object storage. With  DEBUG=False , every  SiteSettings.logo , service cover, portfolio photo/video and avatar URL 404s.
- Impact: The gallery, hero, logos and avatars break on the live site; the core product promise ("published items show instantly") fails.
- Files:  config/urls.py:24-26 ,  config/settings.py  ( MEDIA_ROOT ).
- Remediation: Serve  MEDIA_ROOT  from the reverse proxy (preferred: separate  media.  host or object storage + CDN), or explicitly document and configure an authenticated media route. Do not re-enable Django's dev static server in production.
- Validation: With  DEBUG=False  + proxy config,  curl -I  a stored portfolio image returns 200 with correct  Content-Type  and  X-Content-Type-Options: nosniff .

H-3 — SQLite is the only database backend; no pooling or env-driven DATABASE_URL
- Description:  DATABASES  is hardcoded to  sqlite3 ; no  CONN_MAX_AGE , no  DATABASE_URL  parsing, no Postgres support.  select_for_update()  is effectively a no-op on SQLite.
- Impact: Single-writer locking, "database is locked" under concurrent bookings/messages, no connection pooling, no PITR, weak row-lock guarantees for the booking accept/decline race, and no read replicas. Blocks horizontal scaling.
- Files:  config/settings.py:129-135 ,  bookings/services.py .
- Remediation: Support  DATABASE_URL  (or explicit env vars) for PostgreSQL with  CONN_MAX_AGE ,  ATOMIC_REQUESTS  per-database decision, and keep SQLite only for local dev. Verify  select_for_update  behaviour on the chosen backend. Add a DB-agnostic integration test for the decide/cancel race.
- Validation:  manage.py migrate  + full suite against Postgres; concurrent double-accept test (two threads) yields exactly one ACCEPTED.

H-4 — No password reset and no email verification
- Description:  accounts/urls.py  has register/login/logout/profile only.  User.email  is required at signup but never verified; there is no  PasswordResetView , no token flow, no "change password" form (only the admin's).  ProfileForm  cannot change the password.
- Impact: Users who forget a password are permanently locked out (support burden, account abandonment). Unverified emails allow typo-squatting, notification misdelivery, and make any future reset flow unsafe.
- Files:  accounts/urls.py ,  accounts/views.py ,  accounts/forms.py ,  accounts/models.py .
- Remediation: Add Django's  PasswordResetView/ConfirmView/CompleteView  with branded templates, single-use tokens, rate limiting (H-1), and generic responses to prevent enumeration; add a signed email-verification step and a  PasswordChangeView ; configure a real  EMAIL_BACKEND .
- Validation: Full reset flow test (request → token link → new password → old session invalid); expired/reused token rejected; unknown email returns the same success page.

H-5 — Terms/Privacy consent is collected but never recorded
- Description:  RegisterForm.agree_terms  is a required boolean ( accounts/forms.py:26 ). Nothing persists which policy version was accepted, when, or from which IP. Terms/Privacy have no version identifier.
- Impact: Cannot demonstrate consent (a core requirement of your brief and of GDPR/CCPA-style regimes). If policies change, no way to re-prompt or prove acceptance.
- Files:  accounts/forms.py ,  accounts/models.py ,  core/templates/core/terms.html ,  core/templates/core/privacy.html .
- Remediation: Add  PolicyVersion  (slug, version, effective date, body/hash) and  UserConsent  (user, policy, version, timestamp, IP, user agent) tables; record on registration and on re-acceptance; add an acceptance-history view for admins and a user-facing consent page.
- Validation: Register →  UserConsent  row with the current version; changing policy version forces re-prompt; tests assert rows are append-only.

H-6 — No backup, restore, disaster-recovery or health/monitoring story
- Description: No backup command/script, no retention of DB dumps, no documented restore procedure, no  LOGGING  config, no  /healthz , no Sentry/Prometheus/uptime hook, no  ADMINS / SERVER_EMAIL , no disk/DB size monitoring.
- Impact: A corrupted SQLite file or bad migration is unrecoverable; failures are invisible until users report them; no RTO/RPO can be stated.
- Files: whole project.
- Remediation: Nightly encrypted DB dump + media sync to off-host storage, 30/90-day retention, documented and rehearsed restore,  LOGGING  with rotating handlers, error tracker,  /healthz  (DB + disk + cache), uptime monitor, alert routing.
- Validation: Restore a dump into a scratch DB and run the suite; kill the DB and confirm  /healthz  returns 503; force an exception and confirm it reaches the error tracker.

H-7 — No self-service account deletion or personal-data export
- Description: Privacy Policy promises access/correction/deletion/export rights, but the only path is "contact us". There is no delete-account view, no data export (JSON/CSV), no account-closure flow, and  Booking.client  is  CASCADE  while services are  PROTECT  — deletion semantics are undefined.
- Impact: Privacy-rights requests become manual DB surgery; risk of failing statutory deadlines; accidental data loss during manual deletion.
- Files:  accounts/views.py ,  core/templates/core/privacy.html ,  bookings/models.py .
- Remediation: Add an authenticated "Download my data" export (JSON) and a two-step account deletion that anonymises bookings/reviews (keep financial/legal records) rather than hard-cascading; document retention exceptions.
- Validation: Export contains only the requesting user's data; deletion removes PII, preserves booking history integrity, and logs an audit entry.

H-8 — AI provider is an undisclosed subprocessor and AI input is unbounded
- Description:  chatbot/engine.py  sends the visitor's question, conversation history, business context and optional uploaded image to  api.anthropic.com  or  api.openai.com . The Privacy Policy does not mention AI processing, subprocessors, or cross-border transfer.  chat_reply  accepts an arbitrary  image  data URL with no size/type check before forwarding. Default model IDs ( claude-haiku-5-5 ,  gpt-4o-mini ) are suspect/outdated, so AI mode likely fails silently to fallback.
- Impact: Legal/transparency gap for a data transfer to a third party; memory/cost abuse via large base64 payloads; misleading "AI mode" that silently degrades. Prompt-injection via visitor text could attempt to abuse role-scoped tools (mitigated by server-side  _permitted , but should be explicitly tested).
- Files:  chatbot/engine.py:235-300 ,  chatbot/views.py:36-60 ,  chatbot/tools.py ,  core/templates/core/privacy.html .
- Remediation: Disclose AI processing + provider in the Privacy Policy (and a subprocessor list); add explicit opt-in/notice in the widget; cap image bytes and validate MIME/decodability server-side; make provider/model configurable and validated at startup; add retry with backoff + timeout + circuit breaker; add adversarial prompt-injection tests asserting no tool escapes role scope.
- Validation: 6 MB data URL rejected with 413; unknown model fails fast at boot; test that a CLIENT cannot invoke  list_users  even when the model asks.

H-9 — Email addresses are not unique
- Description:  User.email  has no  unique=True ;  RegisterForm  requires it but never checks.  notify()  sends to whatever is stored.
- Impact: Duplicate accounts per person, notification misdelivery, ambiguous identity for any recovery/verification flow, and a weak signal for abuse detection.
- Files:  accounts/models.py ,  accounts/forms.py ,  core/utils.py .
- Remediation: Case-insensitive unique constraint on email (normalise to lowercase), registration validation, and a data migration to resolve existing duplicates before adding the constraint.
- Validation: Migration applies on a copy of prod data; duplicate signup shows a field error; login/recovery resolve to one account.

H-10 — No CI/CD and no pinned production server
- Description: No Dockerfile, Procfile, nginx/Caddy config, gunicorn/uvicorn in  requirements.txt ,  .github/workflows ,  pyproject.toml , or Makefile. Deployment is "run  runserver " or undocumented.
- Impact: No repeatable build/test gate;  runserver  is not a production server; no rollback artefact;  check --deploy  can never be enforced in CI.
- Files: repo root.
- Remediation: Pin  gunicorn  (or uvicorn+workers), add a Dockerfile or documented platform config, a CI workflow running  check --deploy ,  makemigrations --check ,  test ,  pip-audit , and a release/rollback procedure.
- Validation: CI green on a clean clone; container boots with  DEBUG=False  and serves a page through the proxy.

────────────────────────────────────────────────────────────────────────────────

MEDIUM

M-1 — Weak password policy, no 2FA for privileged accounts. Django defaults: 8 chars, similarity/common/numeric checks; PBKDF2 (no Argon2); no breached-password list; no MFA. Files:  config/settings.py:137-142 . Remediation: min length 12,  Argon2PasswordHasher  first (add  argon2-cffi ), optional HaveIBeenPwned check, TOTP for OWNER/ADMIN. Validation: validator tests; hash prefix  argon2$ ; TOTP challenge enforced for staff.

M-2 — Audit log is neither tamper-evident nor complete. Append-only is enforced only in ORM ( AuditLog.save / QuerySet.update  raise), so a DB-level  UPDATE  or  DELETE  succeeds; retention deletes rows with no export. Not audited: registration, profile/email change, password change, booking creation, message send, portfolio/service changes, FAQ changes, export/deletion. Files:  core/models.py:83-119 ,  core/utils.py , several views. Remediation: hash-chain each entry ( prev_hash / entry_hash ), export to append-only storage, add audit calls to the listed operations, and a verification command. Validation: tamper test (direct SQL update breaks chain verification); audit coverage tests per action.

M-3 — Upload names are enumerable/collidable; media is same-origin. Avatars use random names ( core/uploads.py ), but  services/ ,  portfolio/ ,  portfolio/thumbs/ ,  branding/  keep original filenames. Impact: enumeration, overwrite/collision, and same-origin hosting of user content. Files:  catalog/models.py ,  core/models.py . Remediation: shared random-name uploader for all media fields; serve from a separate host/CDN with  Content-Disposition: inline  and nosniff. Validation: upload two files with the same name → two distinct paths; response headers checked.

M-4 — Default AI model identifiers are invalid/outdated, so AI mode silently falls back. Files:  chatbot/engine.py:257, 290 . Remediation: validate model IDs and fail loudly in logs at startup when an AI key is configured. Validation: a boot warning/error when the configured model is not in an allow-list.

M-5 — No caching layer or invalidation. No  CACHES , no template fragment caching, no CDN config; home/services/gallery hit the DB per request. Files:  config/settings.py . Remediation: Redis/local-memory cache for public pages with explicit invalidation on Service/Portfolio/SiteSettings save; CDN for static/media. Validation: cache hit ratio + stale-after-edit test.

M-6 — Legal documents incomplete and self-dating. Only Terms and Privacy exist, both ~26/35 lines, and both render  {% now "F j, Y" %}  as "Last updated" — so the date changes on every page view and is never a real version. Missing: Cookie Policy (only a paragraph), Data Retention Policy, Payment/Refund/Subscription policy (N/A today because no payments are taken — must be added before monetising), Seller/Marketplace policy (N/A — single-business platform, no third-party sellers). Files:  core/templates/core/{terms,privacy}.html ,  core/urls.py . Remediation: fixed versioned documents with static effective dates, add Cookie + Retention pages, update the Privacy Policy for AI/email/audit-log/retention specifics, and add a footer link. Flag all text for professional legal review; this audit does not certify compliance. Validation: rendered date is static; footer links resolve; a policy-version record exists (H-5).

M-7 — No SECRET_KEY rotation or invalidation procedure. Rotating the key invalidates sessions and password-reset tokens; nothing documents this. Remediation: documented rotation runbook (dual-key cookie signing window or planned mass logout), plus a test.
M-8 — No  LOGGING ,  ADMINS ,  SERVER_EMAIL .  logger.exception  calls go to Django's default handler only; 500s email nobody. Remediation: dictConfig with console+rotating file, error tracker,  ADMINS .
M-9 — Django admin at  /django-admin/  with no 2FA/IP restriction. Any superuser can reach it from anywhere. Remediation: IP allow-list at the proxy, MFA, rename path, and audit admin logins.
M-10 — Rate limiting is per chat session only. Anonymous users can mint new sessions (new cookie) indefinitely; there is no per-IP/global limit on  /chatbot/reply , login, register or messaging. Files:  chatbot/views.py:49-55 . Remediation: IP+session sliding window, global AI budget, and throttles on auth/messaging endpoints.
M-11 — No  ATOMIC_REQUESTS ; multi-step view writes aren't atomic. e.g. role change + audit, message create + conversation touch. Remediation: wrap multi-write service functions in  transaction.atomic .
M-12 — AI calls have a timeout but no retry/backoff/circuit breaker and can add 15 s to a request. Remediation: 2 retries with jittered backoff, breaker that fails fast to the built-in engine, and per-request time budget.
M-13 — Email defaults to the console backend. In production all booking notifications are printed to stdout and lost. Remediation: require a real  EMAIL_BACKEND  when  DEBUG=False  (startup guard) and verify deliverability.

────────────────────────────────────────────────────────────────────────────────

LOW

- L-1  requirements.txt  uses ranges, no lockfile/hashes → non-reproducible builds. Pin exact versions (or add  pip-compile  output with hashes).
- L-2  SITE_LANGUAGE  is defined but unused;  messaging/views.py:85  has a no-op assignment ( conversation.updated_at = conversation.updated_at ); some  # type: ignore  noise.
- L-3  chatbot/views.py:conversations  loads 100 sessions with all messages then filters in Python → replace with an  Exists()  filter +  Count()  annotation.
- L-4 Test discovery relies on  tests.py  +  tests_audit.py ; consolidate into a  tests/  package.
- L-5  ALLOWED_HOSTS  default includes  testserver  — harmless in dev, must not exist in production config.
- L-6 Accessibility is implemented seriously (skip links, landmarks,  aria-* , focus, reduced motion) but was not browser-verified; run axe/Lighthouse and a keyboard pass.
- L-7 No CSP reporting ( report-uri / report-to ) to detect violations.

────────────────────────────────────────────────────────────────────────────────

4. Requirement coverage (nothing silently skipped)

┌──────────────┬────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────┐
│ Requirement  │ Status                                                                                                                                                     │
├──────────────┼────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────┤
│ 1. Repo/arch │ Done. No unused third-party packages. Minor dead code (L-2). No duplicated business logic beyond the intentional bookings/services.py centralisation.      │
│ itecture     │                                                                                                                                                            │
│ audit        │                                                                                                                                                            │
│ 2.           │ RBAC + server-side checks verified good; brute force (H-1), reset (H-4), 2FA (M-1) missing. Password hashing is PBKDF2 (acceptable, Argon2 recommended).   │
│ AuthN/AuthZ  │                                                                                                                                                            │
│ 2. App       │ SQLi: none (ORM only). XSS: escaped; no innerHTML. CSRF: complete. Uploads: validated, but production serving broken (H-2) and naming weak (M-3). CORS:    │
│ security     │ N/A (no cross-origin API). Headers: strong. HTTPS: enforced only when DEBUG=False. IDOR: verified safe. Webhooks: N/A — no webhook integrations exist.     │
│              │ Race conditions: handled for bookings, no-op on SQLite (H-3).                                                                                              │
│ 2. Secrets   │ No secrets in Git history. .env gitignored. Startup fail-fast missing (C-1). No secrets manager (acceptable for single-server; use platform env vars).     │
│ 2.           │ pip-audit: clean. Ranges instead of pins (L-1).                                                                                                            │
│ Dependencies │                                                                                                                                                            │
│ 3. Data      │ TLS enforced in prod mode; at-rest encryption not implemented (depends on host disk/DB encryption — must be configured at infrastructure level). Data      │
│ protection   │ minimisation mostly good. Retention commands exist (prune_chat, prune_audit_log) but no scheduler. Backups (H-6), deletion/export (H-7), consent (H-5)     │
│              │ missing. Audit trail exists (M-2).                                                                                                                         │
│ 4. Legal     │ Terms + Privacy only; both self-dating; Cookie/Retention/Refund missing; consent not recorded. Needs professional legal review — this audit does not       │
│ docs         │ provide legal advice.                                                                                                                                      │
│ 5. Database  │ Constraints and indexes good. Referential PROTECT on Service→Booking is correct. No soft delete (acceptable; documented). No pooling/PITR (H-3). No backup │
│              │ (H-6).                                                                                                                                                     │
│ 6. Performan │ Pagination good. No cache/CDN (M-5). No load balancing/reverse proxy/API gateway config (H-10). No query profiling performed — not claimed.                │
│ ce/scalabili │                                                                                                                                                            │
│ ty           │                                                                                                                                                            │
│ 7.           │ Error pages exist; timeouts on SMTP/AI; idempotency exists. No health check, monitoring, graceful degradation, circuit breaker, cron scheduler (H-6,       │
│ Reliability  │ M-12).                                                                                                                                                     │
│ 8.           │ Responsive token-based CSS, loading/empty/error states present, no tokens in localStorage, CSRF via meta tag. Accessibility implemented but unverified     │
│ Frontend/UX  │ (L-6).                                                                                                                                                     │
│ 9. Testing   │ 68 tests executed and passing. No E2E, no security-specific suite for brute force/reset/consent (they don't exist yet), no performance tests.              │
│ 10.          │ Not ready: no env separation beyond .env, no CI/CD, no HTTPS/proxy/backup/monitoring config, no rollback procedure (C-1, H-10, H-6).                       │
│ Deployment   │                                                                                                                                                            │
│ 11.          │ This document. Deployment blockers: C-1, C-2, H-2, H-3, H-4, H-5, H-6.                                                                                     │
│ Checklist    │                                                                                                                                                            │
└──────────────┴────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────┘

────────────────────────────────────────────────────────────────────────────────

5. Proposed implementation plan (awaiting approval)

Phase A — Blockers (must ship before any deploy)
1.  config/settings.py : fail-fast production guard (SECRET_KEY length/entropy, no wildcard hosts, no  DEBUG=True , no console email, no demo users), env-driven  DATABASE_URL ,  LOGGING ,  ADMINS , Argon2 hasher, password min length 12.
2. Remove/neutralise demo path: randomise  seed_demo  passwords, refuse to run with  DEBUG=False , add a startup check for demo accounts.
3. Media/static production plan: proxy config (nginx/Caddy) or documented platform setup serving  MEDIA_ROOT  +  STATIC_ROOT , nosniff, long cache headers; add gunicorn + Dockerfile/Procfile + CI workflow ( check --deploy ,  makemigrations --check ,  test ,  pip-audit ).
4. Postgres support + migration rehearsal; document backup/restore and rehearse it.
5. Fix dead AI model IDs; add image size/type limits on the chat endpoint; startup validation of AI config.

Phase B — Security controls
6. Brute-force throttling + lockout + audit events; TOTP for OWNER/ADMIN.
7. Password reset, password change, email verification (branded, rate-limited, enumeration-safe).
8. Consent model + policy versioning + acceptance history UI; static-dated legal pages; Cookie and Retention pages; AI subprocessor disclosure.
9. Account data export + two-step deletion with anonymisation; retention scheduler (cron) for chat/audit.
10. Unique email constraint with duplicate-resolution data migration.
11. Audit hash-chaining + expanded coverage; tamper-verification command.

Phase C — Reliability & polish
12. Health endpoint, error tracking, cache layer with invalidation, CDN hints, AI circuit breaker/retry,  ATOMIC_REQUESTS  for multi-write views, N+1 fix, dependency pinning, dead-code cleanup, axe/Lighthouse + keyboard accessibility pass.

Phase D — Verification & documentation
13. New tests per control (expected ~40–60), full suite green,  check --deploy  clean, pip-audit clean, restore drill recorded,  DEPLOYMENT.md  (env vars, proxy, TLS, backups, rollback, rotation runbook, incident checklist), updated README and  .env.example .

Order matters: A1/A2 first (they protect everything else), then A3–A5, then B, then C/D. I will not touch C-2's real-looking account or any data without your explicit instruction; I will only add guards and document the cleanup.

────────────────────────────────────────────────────────────────────────────────

6. Decisions I need from you before Phase 5

1. Hosting target — Render/Fly/Railway (managed Postgres + proxy) vs. a VPS with nginx + gunicorn vs. Vercel? This drives H-2/H-3/H-10 and the backup design.
2. Database — approve PostgreSQL (recommended) or keep SQLite behind a documented single-server constraint?
3. Scope — do you want the full Phase B set (reset + verification + TOTP + consent + export/deletion), or a minimal blocker-only release first?
4. Legal text — do you want me to draft Cookie/Retention/Refund pages and update Privacy/Terms as drafts clearly marked "requires legal review", or leave legal copy to your counsel?
5. Demo data — should I delete the demo accounts and the local  db.sqlite3  record from this working copy, or leave them for your own testing (with guards added)?

I will not modify any project file until you approve the plan and answer these.