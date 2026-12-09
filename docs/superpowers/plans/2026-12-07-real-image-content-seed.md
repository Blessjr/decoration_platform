# Plan — Real-image, market-priced demo seed for Elegance Decor

**Date:** 2026-12-07 · **Status:** approved design → implementation
**Repo:** `/home/fabiljayson/Projects/decoration_platform` (branch `deploy`, HEAD `e23f885`)
**Prod:** `https://decoration-platform-lac.vercel.app` · Neon `green-wave-38607806` (currently 0 services / 0 portfolio rows)

## Goal

Seed production with (a) real photos crawled from the internet, logged with license
provenance, and (b) prices reflecting real Cameroonian (XAF) market rates — without
breaking tests or dev workflows.

## Key facts (verified)

- `config/settings.py`: `MEDIA_URL = ASSET_BASE + "media/"`, `MEDIA_ROOT = BASE_DIR / "media"`,
  `STATICFILES_DIRS = [BASE_DIR / "static"]`, `ManifestStaticFilesStorage` for static.
- `.gitignore` **and** `.vercelignore` both contain `media/` — this pattern also matches
  `assets/media/` and would silently drop the crawled images from git and from the Vercel
  build upload. Must become `/media/` (root only).
- Vercel serves only `/static/**` from the CDN; runtime uploads are impossible (H-6).
  Therefore in **prod** `MEDIA_URL` must point inside static: `/static/media/`.
- Seeder `core/management/commands/seed_demo.py` builds gradient JPEGs via `make_image`;
  tests (`SeedDemoCredentialTests` in `core/tests.py`) rely on the gradient fallback
  staying hermetic. No test asserts current prices.
- Price anchors (researched): Tikay Events Cameroon — children birthday 40 guests
  **200 000 XAF**, birthday dinner **200 000 XAF**, bridal/baby shower packages ~200 000 tier;
  Soft Events Yaoundé — mariage dès **1 500 000 FCFA**, réception dès **450 000 FCFA**.

## Design decisions (approved)

1. Crawl images now → commit under `decoration_platform/assets/media/…` + `SOURCES.json`
   license log. `assets/` joins `STATICFILES_DIRS`, so `collectstatic` ships them to the
   CDN as `/static/media/…`. No runtime writes.
2. `MEDIA_ROOT` moves to `assets/media` (env-overridable) so **dev** keeps working unchanged
   (`/media/…` served by `runserver` from the same files), while **prod** env sets
   `MEDIA_URL=/static/media/`.
3. Currency stays XAF with researched prices: prod env `CURRENCY_CODE=XAF`,
   `CURRENCY_SYMBOL=FCFA`, `CURRENCY_NAME=Central African CFA franc`.
4. Gradient `make_image` remains the fallback whenever a manifest file is missing
   (keeps tests hermetic and dev runnable before the crawl).

### Price table (new seed values, XAF)

| Service | New price | Anchor |
|---|---:|---|
| Wedding Hall Decoration | 1 250 000 | Soft Events Yaoundé: mariage dès 1 500 000 |
| Corporate Event Decoration | 600 000 | Soft Events: réception dès 450 000, corporate premium |
| Birthday Party Decoration | 200 000 | Tikay: birthday dinner 200 000 |
| Children Birthday Decoration | 250 000 | Tikay: children birthday (40 guests) 200 000 + printed props |
| Baby Shower Decoration | 250 000 | Tikay: shower packages ~200 000 tier |
| Interior Home Decoration | 100 000 | Local décor-at-home consult / room styling rates |

### Image manifest (15 files, relative to `assets/media/`)

```
hero/hero_ballroom.jpg
services/wedding_hall.jpg        services/children_birthday.jpg
services/baby_shower.jpg         services/birthday_party.jpg
services/corporate_event.jpg     services/interior_home.jpg
portfolio/wedding_01.jpg … wedding_04.jpg
portfolio/birthday_01.jpg        portfolio/baby_01.jpg
portfolio/corporate_01.jpg       portfolio/interior_01.jpg
SOURCES.json   (file, source_url, page_url, license, license_url, creator, retrieved)
```

---

## Tasks

### Task 0 — Fix ignore patterns (prereq for everything)

- `decoration_platform/.gitignore`: `media/` → `/media/`.
- `decoration_platform/.vercelignore`: `media/` → `/media/`.
- Verify: `git check-ignore decoration_platform/assets/media/x.jpg` → NOT ignored;
  `git check-ignore decoration_platform/media/x` → ignored.
- Commit: `fix: scope media ignores to root so assets/media ships`

### Task 1 — Settings: media inside the static pipeline (TDD)

- **Test first** (`core/tests.py`, class `SeedAssetSettingsTests`):
  - `test_assets_dir_in_staticfiles_dirs` — `BASE_DIR/"assets"` present in
    `settings.STATICFILES_DIRS` once the dir exists (create it in `setUp`, clean up).
  - `test_media_root_defaults_to_assets_media` — default `MEDIA_ROOT` ends with
    `assets/media`.
- **Implement** (`config/settings.py`):
  ```python
  MEDIA_URL = os.getenv("MEDIA_URL", ASSET_BASE + "media/")
  MEDIA_ROOT = Path(os.getenv("MEDIA_ROOT", BASE_DIR / "assets" / "media"))
  STATICFILES_DIRS = [BASE_DIR / "static"] + (
      [BASE_DIR / "assets"] if (BASE_DIR / "assets").is_dir() else []
  )
  ```
- Run: `npm`-workspace-agnostic → `.venv/bin/python manage.py test core.tests.SeedAssetSettingsTests`

### Task 2 — Crawl script + fetch (manual verification, no TDD)

- New `scripts/fetch_seed_media.py` (stdlib `urllib`, no new deps):
  - Searches **Wikimedia Commons API** (`generator=search`, filetype bitmap) per target;
    falls back to **Openverse** if Commons yields nothing.
  - Saves under `decoration_platform/assets/media/…`; validates magic bytes (JPEG/PNG)
    and size ≥ 20 KB; merges `assets/media/SOURCES.json` provenance entries.
- Run it; verify: 15 files present, `file` reports JPEG/PNG, `SOURCES.json` has 15
  entries each with `license` + `page_url`.
- Commit: `feat: add crawled CC-licensed demo imagery with provenance log`

### Task 3 — Seeder: manifest-driven images (TDD)

- **Test first** (`core/tests.py`, class `SeedDemoRealMediaTests`, uses `tmp_path` +
  `SEED_MEDIA_ROOT` env override):
  - `test_real_image_used_when_file_present` — put bytes at
    `<root>/services/wedding_hall.jpg`, run `seed_demo --force`, assert
    `Service.cover_image.name == "services/wedding_hall.jpg"` and file exists in storage.
  - `test_gradient_fallback_when_file_missing` — empty root, run, assert gradient file
    created (current behavior preserved → `SeedDemoCredentialTests` stays green).
- **Implement** (`seed_demo.py`):
  - `SEED_MEDIA_ROOT = Path(os.getenv("SEED_MEDIA_ROOT", settings.MEDIA_ROOT))`
  - `real_image(rel)` → returns `rel` if `(SEED_MEDIA_ROOT/rel).is_file()`, else gradient.
  - Swap gradient calls for manifest rel-paths: 6 service covers, 8 portfolio items
    (`media_file` + `thumbnail`), `SiteSettings.hero_image` + `logo`.
  - Header comment cites `assets/media/SOURCES.json` for licensing.
- Run: full suite `.venv/bin/python manage.py test`

### Task 4 — Prices + currency (TDD)

- **Test first**: assert the exact price table (Task table above) after `seed_demo --force`.
- **Implement**: update the six `starting_price` values in `seed_demo.py`; comment cites
  Tikay Events / Soft Events anchors.
- Config: add `CURRENCY_CODE=XAF`, `CURRENCY_SYMBOL=FCFA`,
  `CURRENCY_NAME=Central African CFA franc` to `.env.example`.
- Prod env (CLI, production scope): `CURRENCY_CODE`, `CURRENCY_SYMBOL`, `CURRENCY_NAME`,
  `MEDIA_URL=/static/media/`.
- Commit: `feat: market-rate XAF seed prices + XAF currency defaults`

### Task 5 — Seed production Neon

```bash
export DATABASE_URL="$(cat /tmp/opencode/neon_url.txt)"
.venv/bin/python manage.py seed_demo --force
```
Verify via shell: 6 services (new prices), 8 portfolio items with real
`cover_image`/`media_file` names, FAQ/bookings/reviews counts, hero image set.

### Task 6 — Deploy + verify

1. `git add -A && git commit` (working tree currently also carries the `.gitignore`
   `.vercel`/`.env*` addition — include it).
2. `vercel deploy --prod` (cwd = `decoration_platform/`, project already linked).
3. Verify:
   - `/services/<slug>/` HTML references `/static/media/services/…` → `curl -I` 200.
   - Price text renders `1 250 000 FCFA`-style values.
   - `/` hero image 200; portfolio thumbnails 200.
   - `.venv/bin/python manage.py test` green locally (CI-equivalent: `collectstatic` first).

### Task 7 — Report

Verified-state report: URLs, HTTP statuses, price screenshot-equivalent (HTML excerpt),
provenance summary, follow-ups (object storage for owner uploads = H-6).

## Risks / notes

- `.vercelignore`/`.gitignore` `media/` bug would have silently shipped zero images —
  Task 0 exists because of this.
- Manifest storage does not hash `MEDIA_URL` paths — acceptable (immutable enough,
  can add hashed names later).
- Dev runtime uploads (owner portal, H-6) now write into `assets/media/`; do not
  `git add` them accidentally — commit explicit crawled paths or `git add assets/media`
  only right after the crawl (Task 2 commits immediately).
- If Commons yields weak matches for a slot, keep the gradient fallback for that slot
  rather than shipping an off-topic photo.
