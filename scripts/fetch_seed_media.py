"""Fetch CC-licensed demo imagery for the seed into assets/media + SOURCES.json.

Primary source: Wikimedia Commons search API (no key). Fallback: Openverse.
Run from the repo root:  .venv/bin/python scripts/fetch_seed_media.py [--force]
"""
from __future__ import annotations

import argparse
import html
import io
import json
import re
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

MEDIA_ROOT = Path(__file__).resolve().parent.parent / "decoration_platform" / "assets" / "media"
SOURCES_PATH = MEDIA_ROOT / "SOURCES.json"
USER_AGENT = "EleganceDecorSeed/1.0 (demo seed; contact: ops@elegancedecor.example)"
MIN_WIDTH = 1100
MIN_BYTES = 40_000
ACCEPTED_LICENSES = re.compile(
    r"(cc0|cc[- ]by(?![ -]nc)|public domain|pd-|no restrictions)", re.I
)

# target relative path -> search query. Keep queries short (2-4 words):
# both Commons and Openverse AND all terms, so long queries return nothing.
SLOTS: dict[str, str] = {
    "hero/hero_ballroom.jpg": "wedding ballroom",
    "services/wedding_hall.jpg": "wedding ceremony",
    "services/children_birthday.jpg": "children birthday",
    "services/baby_shower.jpg": "baby shower",
    "services/birthday_party.jpg": "birthday cake",
    "services/corporate_event.jpg": "conference hall",
    "services/interior_home.jpg": "living room",
    "portfolio/wedding_01.jpg": "wedding table",
    "portfolio/wedding_02.jpg": "wedding arch",
    "portfolio/wedding_03.jpg": "wedding flowers",
    "portfolio/wedding_04.jpg": "bridal bouquet",
    "portfolio/birthday_01.jpg": "party balloons",
    "portfolio/baby_01.jpg": "balloons",
    "portfolio/corporate_01.jpg": "gala dinner",
    "portfolio/interior_01.jpg": "bedroom interior",
}


def _get(url: str) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=60) as resp:
        return resp.read()


def _get_json(url: str) -> dict:
    return json.loads(_get(url).decode("utf-8"))


def _strip_html(value: str) -> str:
    return html.unescape(re.sub(r"<[^>]+>", "", value or "")).strip()


def _magic_ok(data: bytes) -> bool:
    return data[:3] == b"\xff\xd8\xff" or data[:8] == b"\x89PNG\r\n\x1a\n"


def _decoded_size(data: bytes) -> tuple[int | None, int | None]:
    """Actual pixel size from the bytes we downloaded (provider metadata lies)."""
    try:
        from PIL import Image

        with Image.open(io.BytesIO(data)) as img:
            return img.size
    except Exception:  # noqa: BLE001 - fall back to trusting metadata
        return None, None


def search_commons(query: str) -> list[dict]:
    params = urllib.parse.urlencode(
        {
            "action": "query",
            "generator": "search",
            "gsrsearch": f"filetype:bitmap {query}",
            "gsrnamespace": "6",
            "gsrlimit": "12",
            "prop": "imageinfo",
            "iiprop": "url|extmetadata|size|mime",
            "iiurlwidth": "1600",
            "format": "json",
        }
    )
    data = _get_json(f"https://commons.wikimedia.org/w/api.php?{params}")
    pages = data.get("query", {}).get("pages", {})
    results = []
    for page in pages.values():
        info = (page.get("imageinfo") or [{}])[0]
        if not info:
            continue
        meta = info.get("extmetadata", {}) or {}
        license_name = _strip_html((meta.get("LicenseShortName") or {}).get("value", ""))
        if not ACCEPTED_LICENSES.search(license_name):
            continue
        if info.get("mime") not in ("image/jpeg", "image/png"):
            continue
        if (info.get("width") or 0) < MIN_WIDTH:
            continue
        results.append(
            {
                "url": info.get("thumburl") or info.get("url"),
                "page_url": info.get("descriptionurl"),
                "license": license_name,
                "license_url": (meta.get("LicenseUrl") or {}).get("value", ""),
                "creator": _strip_html((meta.get("Artist") or {}).get("value", ""))[:120],
                "width": info.get("thumbwidth") or info.get("width"),
                "height": info.get("thumbheight") or info.get("height"),
                "provider": "Wikimedia Commons",
            }
        )
    return results


def search_openverse(query: str) -> list[dict]:
    params = urllib.parse.urlencode(
        {"q": query, "license_type": "commercial,modification", "page_size": "10"}
    )
    try:
        data = _get_json(f"https://api.openverse.org/v1/images/?{params}")
    except Exception as exc:  # noqa: BLE001 - fallback is best-effort
        print(f"  openverse unavailable: {exc}", file=sys.stderr)
        return []
    results = []
    for item in data.get("results", []):
        url = item.get("url")
        if not url:
            continue
        results.append(
            {
                "url": url,
                "page_url": item.get("foreign_landing_url"),
                "license": f"{item.get('license', '')} {item.get('license_version', '')}".strip().upper(),
                "license_url": item.get("license_url", ""),
                "creator": (item.get("creator") or "")[:120],
                "width": item.get("width"),
                "height": item.get("height"),
                "provider": item.get("source", "Openverse"),
            }
        )
    return results


def fetch_slot(rel: str, query: str, used_urls: set[str]) -> dict | None:
    for source in (search_commons, search_openverse):
        for candidate in source(query):
            if candidate["url"] in used_urls:
                continue
            try:
                data = _get(candidate["url"])
            except Exception as exc:  # noqa: BLE001
                print(f"  download failed ({exc})", file=sys.stderr)
                continue
            if len(data) < MIN_BYTES or not _magic_ok(data):
                continue
            width, height = _decoded_size(data)
            if width is None or width < MIN_WIDTH:
                continue
            dest = MEDIA_ROOT / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(data)
            return {
                "file": rel,
                "query": query,
                "source_url": candidate["url"],
                "page_url": candidate["page_url"],
                "license": candidate["license"],
                "license_url": candidate["license_url"],
                "creator": candidate["creator"],
                "provider": candidate["provider"],
                "width": width,
                "height": height,
                "bytes": len(data),
                "retrieved": time.strftime("%Y-%m-%d"),
            }
    return None


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--force", action="store_true", help="re-download existing files")
    args = parser.parse_args()

    sources: dict[str, dict] = {}
    if SOURCES_PATH.exists():
        sources = {e["file"]: e for e in json.loads(SOURCES_PATH.read_text())}

    failures = []
    used_urls = {e.get("source_url") for e in sources.values() if e.get("source_url")}
    for rel, query in SLOTS.items():
        dest = MEDIA_ROOT / rel
        if dest.exists() and not args.force:
            print(f"skip  {rel} (exists)")
            continue
        print(f"fetch {rel} <- {query!r}")
        entry = fetch_slot(rel, query, used_urls)
        if entry is None:
            failures.append(rel)
            print(f"  FAILED {rel}", file=sys.stderr)
        else:
            sources[rel] = entry
            used_urls.add(entry["source_url"])
            print(f"  ok {entry['width']}x{entry['height']} {entry['bytes']//1024}KB "
                  f"[{entry['license']}] {entry['provider']}")

    MEDIA_ROOT.mkdir(parents=True, exist_ok=True)
    SOURCES_PATH.write_text(json.dumps(list(sources.values()), indent=2, ensure_ascii=False) + "\n")
    print(f"\n{len(sources)} entries in {SOURCES_PATH}")
    if failures:
        print(f"{len(failures)} failures: {', '.join(failures)}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
