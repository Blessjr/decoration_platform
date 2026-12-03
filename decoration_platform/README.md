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

Demo logins (after `seed_demo`, password for all: `Demo12345!`):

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
- Upload validation (type, size, real-image check); chat input stripped of HTML and rendered as text.
- Deactivated users cannot log in; admins can't edit themselves or other admins (unless superuser).

## 5. Before going live

- `DEBUG=False`, a strong `SECRET_KEY`, correct `ALLOWED_HOSTS` and `CSRF_TRUSTED_ORIGINS` in `.env`.
- Use PostgreSQL and persistent media storage (S3/Cloudinary) instead of local `media/`; serve with
  gunicorn + nginx and run `python manage.py collectstatic`.
- Configure SMTP email (`.env`) — by default notification emails are printed in the terminal.
- Restrict `/django-admin/` and `/admin-panel/` to trusted IPs, a VPN, or SSO at the reverse
  proxy; the custom path is obscurity, not access control.
- Large videos: prefer YouTube links; raise `MAX_VIDEO_UPLOAD_MB` only with proper server limits.
- Payments are not included (deposit handled offline); add a mobile-money/payment provider if needed.

## 6. Tests

```bash
python manage.py test      # 61 tests: booking flow, role isolation, branding, uploads, chatbot, admin
```
