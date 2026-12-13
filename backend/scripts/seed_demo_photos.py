"""Seed freely licensed sample weather photos for Bengaluru and Mangaluru (demo only).

    python -m scripts.seed_demo_photos            # download (first run) + refresh timestamps
    python -m scripts.seed_demo_photos --refresh  # only reset timestamps (run right before a demo)

Photos come from Wikimedia Commons (CC BY / CC BY-SA / CC0 / public domain) and keep
author + licence credit. They are stored with demo=1 and shown as "Sample" in the UI,
so they're never presented as live citizen reports.
"""
from __future__ import annotations

import html
import io
import json
import re
import sys
import time
import uuid

import httpx
from PIL import Image, ImageOps

from app import locations, photos
from app.db import init_db, session

API = "https://commons.wikimedia.org/w/api.php"
UA = "WeatherGPT-hackathon/0.1 (demo seeding; https://github.com/)"
PER_CITY = 10
WEATHERY = re.compile(r"rain|cloud|monsoon|sky|storm|thunder|flood|wet|beach|sea|shore|sunset|sunrise|fog|mist|drizzle|lightning|overcast|river|lake|weather", re.I)
OK_LICENCE = re.compile(r"^(CC BY(-SA)? [0-9.]+|CC0|Public domain|PD)", re.I)

CITIES = {
    "Bengaluru": {
        "queries": ["Bangalore rain", "Bengaluru rain", "Bangalore monsoon", "Bangalore clouds sky", "Bangalore flood street"],
        "spots": [("MG Road", 12.9756, 77.6050), ("Indiranagar", 12.9784, 77.6408), ("Koramangala", 12.9352, 77.6245),
                  ("Whitefield", 12.9698, 77.7500), ("Jayanagar", 12.9250, 77.5938), ("Hebbal", 13.0358, 77.5970),
                  ("Malleshwaram", 13.0035, 77.5710), ("Electronic City", 12.8452, 77.6602), ("Majestic", 12.9767, 77.5713),
                  ("Bellandur", 12.9260, 77.6762)],
    },
    "Mangaluru": {
        "queries": ["Mangalore rain", "Mangalore monsoon", "Panambur beach", "Tannirbhavi beach", "Someshwar beach", "Netravati river Mangalore", "Surathkal beach sunset", "Mangalore clouds"],
        "spots": [("Hampankatta", 12.8698, 74.8430), ("Kadri", 12.8885, 74.8553), ("Panambur Beach", 12.9393, 74.8040),
                  ("Tannirbhavi", 12.8950, 74.8150), ("Surathkal", 13.0108, 74.7943), ("Kankanady", 12.8706, 74.8636),
                  ("Bejai", 12.8862, 74.8420), ("Ullal", 12.8058, 74.8560), ("Pumpwell", 12.8676, 74.8578),
                  ("Kulur", 12.9230, 74.8270)],
    },
}


def _strip(s: str | None) -> str:
    return html.unescape(re.sub(r"<[^>]+>", "", s or "")).strip()


def _condition(text: str) -> tuple[str, str, list[str]]:
    t = text.lower()
    if any(w in t for w in ("flood", "waterlog", "inundat")):
        return "flooding", "heavy", ["waterlogging"]
    if any(w in t for w in ("storm", "thunder", "lightning")):
        return "thunderstorm", "heavy", []
    if any(w in t for w in ("rain", "monsoon", "shower", "wet")):
        return "rain", "moderate", []
    if any(w in t for w in ("fog", "mist", "haze")):
        return "fog", "moderate", ["low_visibility"]
    if any(w in t for w in ("cloud", "overcast", "grey", "gray")):
        return "overcast", "none", []
    return "partly_cloudy", "none", []


def search(client: httpx.Client, query: str) -> list[dict]:
    r = client.get(API, params={
        "action": "query", "format": "json", "generator": "search", "gsrsearch": f"filetype:bitmap {query}",
        "gsrnamespace": 6, "gsrlimit": 25, "prop": "imageinfo", "iiprop": "url|extmetadata|mime", "iiurlwidth": 1600,
    })
    r.raise_for_status()
    out = []
    for page in (r.json().get("query", {}).get("pages") or {}).values():
        info = (page.get("imageinfo") or [{}])[0]
        meta = info.get("extmetadata") or {}
        licence = _strip((meta.get("LicenseShortName") or {}).get("value"))
        title = page["title"]
        if info.get("mime") not in ("image/jpeg", "image/png") or not OK_LICENCE.match(licence) or not WEATHERY.search(title):
            continue
        out.append({
            "title": page["title"].removeprefix("File:").rsplit(".", 1)[0],
            "url": info.get("thumburl") or info["url"],
            "page": info.get("descriptionurl"),
            "author": _strip((meta.get("Artist") or {}).get("value"))[:80] or "unknown",
            "licence": licence,
        })
    return out


def download_city(client: httpx.Client, city: str, cfg: dict) -> int:
    with session() as conn:
        have = conn.execute("SELECT COUNT(*) FROM photos WHERE demo=1 AND place_name LIKE ?", (f"%{city}",)).fetchone()[0]
    if have >= PER_CITY:
        return 0
    seen, picked = set(), []
    for q in cfg["queries"]:
        for c in search(client, q):
            series = re.sub(r"[\W\d_]+$", "", c["title"])[:40]  # "...JEG2334" -> one series
            if c["url"] not in seen and sum(1 for p in picked if p["series"] == series) < 2:
                seen.add(c["url"])
                picked.append(c | {"series": series})
        time.sleep(0.5)
    added = 0
    photos.PHOTO_DIR.mkdir(parents=True, exist_ok=True)
    for cand, (spot, lat, lon) in zip(picked, cfg["spots"][have:]):
        try:
            r = client.get(cand["url"])
            r.raise_for_status()
            img = ImageOps.exif_transpose(Image.open(io.BytesIO(r.content))).convert("RGB")  # re-encode: drops metadata
        except Exception as e:
            print("  skip", cand["title"][:50], type(e).__name__)
            continue
        img.thumbnail((1600, 1600))
        stem = uuid.uuid4().hex
        img.save(photos.PHOTO_DIR / f"{stem}.jpg", "JPEG", quality=82, optimize=True)
        th = img.copy()
        th.thumbnail((420, 420))
        th.save(photos.PHOTO_DIR / f"{stem}_t.jpg", "JPEG", quality=78)
        cond, intensity, hazards = _condition(cand["title"])
        labels = {"condition": cond, "intensity": intensity, "hazards": hazards, "time_of_day": "day",
                  "description": f"Sample photo: {cand['title'][:120]}", "blurred_regions": 0}
        near = locations.point_location(lat, lon, label="Photo")
        credit = f"{cand['author']} · {cand['licence']} · Wikimedia Commons"
        now = int(time.time())
        with session() as conn:
            conn.execute(
                """INSERT INTO photos (uploaded_at, taken_at, time_source, lat_exact, lon_exact, lat_pub, lon_pub,
                     loc_source, location_id, place_name, caption, user_tag, labels_json, trust, trust_reasons,
                     status, file, thumb, uploader, demo, credit)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,1,?)""",
                (now, now, "upload", lat, lon, round(lat, 2), round(lon, 2), "pin", near["id"], f"{spot}, {city}",
                 None, cond, json.dumps(labels), 1.0, "Demo sample photo, not a live report", "live",
                 f"{stem}.jpg", f"{stem}_t.jpg", "demo-seed", credit))
        added += 1
        print(f"  + {spot}: {cand['title'][:60]} ({cand['licence']})")
        time.sleep(0.3)
    return added


def refresh() -> int:
    """Spread sample photos over the last ~2 h so they read as recent in the demo."""
    now = int(time.time())
    with session() as conn:
        ids = [r[0] for r in conn.execute("SELECT id FROM photos WHERE demo=1 ORDER BY id")]
        for i, pid in enumerate(ids):
            conn.execute("UPDATE photos SET taken_at=?, uploaded_at=?, status='live' WHERE id=?",
                         (now - (i % 10) * 11 * 60, now - (i % 10) * 11 * 60, pid))
    return len(ids)


def main() -> None:
    init_db()
    if "--refresh" not in sys.argv:
        with httpx.Client(headers={"User-Agent": UA}, timeout=40, follow_redirects=True) as client:
            for city, cfg in CITIES.items():
                print(city)
                print(f"  {download_city(client, city, cfg)} new")
    print(f"refreshed {refresh()} sample photos (visible for the next ~4 h)")


if __name__ == "__main__":
    main()
