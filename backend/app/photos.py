"""Phase 3, Ground Truth: citizen weather photos.

upload -> validate (Pillow) -> EXIF GPS/time -> Gemini vision (safety + weather label
+ face/plate boxes) -> blur boxes -> re-encode (strips EXIF) -> trust score vs our
forecast -> live / unverified / held / rejected. Public coordinates are rounded to ~1 km.
"""
from __future__ import annotations

import hashlib
import io
import json
import logging
import time
import uuid
from datetime import datetime

from google.genai import types
from PIL import Image, ImageFilter, ImageOps, UnidentifiedImageError

from . import locations
from .config import BACKEND_DIR
from .db import session

log = logging.getLogger(__name__)

PHOTO_DIR = BACKEND_DIR / "data" / "photos"
MAX_BYTES = 10 * 1024 * 1024
LIVE_WINDOW_S = 3 * 3600          # photos older than this can't be "live" (FR-4.3)
LIVE_DISPLAY_S = 6 * 3600         # live photos leave the live view after this
CONDITIONS = ["clear", "partly_cloudy", "overcast", "drizzle", "rain", "heavy_rain", "thunderstorm",
              "fog", "haze_smog", "snow", "hail", "flooding", "dust_storm", "other"]
RAINY = {"drizzle", "rain", "heavy_rain", "thunderstorm", "flooding", "hail"}

VISION_PROMPT = """You check citizen-uploaded photos for a public weather app in India.
Return JSON only. Decide:
- safe: false if it contains nudity, sexual content, gore, violence, hate symbols, or anything inappropriate for a public feed.
- is_outdoor_weather: true only if the photo is taken outdoors and shows the sky, the street, or the landscape so that current weather can be judged. Screenshots, memes, indoor photos, selfies filling the frame, or documents are false.
- condition: the main weather visible. intensity: none/light/moderate/heavy.
- hazards: visible hazards such as waterlogging, flooding, fallen_trees, landslide, low_visibility, hail_on_ground, power_lines_down.
- time_of_day: day, night, dawn_dusk.
- blur_boxes: boxes [ymin, xmin, ymax, xmax] on a 0-1000 scale around every human face and every readable vehicle number plate.
- description: one short neutral sentence describing the weather scene (no personal details)."""

VISION_SCHEMA = {
    "type": "object",
    "properties": {
        "safe": {"type": "boolean"},
        "is_outdoor_weather": {"type": "boolean"},
        "condition": {"type": "string", "enum": CONDITIONS},
        "intensity": {"type": "string", "enum": ["none", "light", "moderate", "heavy"]},
        "hazards": {"type": "array", "items": {"type": "string"}},
        "time_of_day": {"type": "string", "enum": ["day", "night", "dawn_dusk"]},
        "blur_boxes": {"type": "array", "items": {"type": "array", "items": {"type": "integer"}}},
        "description": {"type": "string"},
    },
    "required": ["safe", "is_outdoor_weather", "condition", "intensity", "hazards", "time_of_day", "blur_boxes",
                 "description"],
}


class PhotoRejected(Exception):
    pass


# ---------------------------------------------------------------- EXIF

def _exif_gps_time(img: Image.Image) -> tuple[tuple[float, float] | None, int | None]:
    exif = img.getexif()
    taken = None
    raw_dt = exif.get_ifd(0x8769).get(36867) or exif.get(306)  # DateTimeOriginal, DateTime
    if raw_dt:
        try:
            # EXIF has no timezone; phones in India write IST local time
            taken = int(datetime.strptime(str(raw_dt).strip(), "%Y:%m:%d %H:%M:%S")
                        .replace(tzinfo=locations_tz()).timestamp())
        except ValueError:
            pass
    gps = exif.get_ifd(0x8825)
    point = None
    try:
        if gps and 2 in gps and 4 in gps:
            def deg(v):
                d, m, s = (float(x) for x in v)
                return d + m / 60 + s / 3600
            lat, lon = deg(gps[2]), deg(gps[4])
            if gps.get(1) == "S":
                lat = -lat
            if gps.get(3) == "W":
                lon = -lon
            if -90 <= lat <= 90 and -180 <= lon <= 180 and (lat, lon) != (0, 0):
                point = (lat, lon)
    except (TypeError, ValueError, ZeroDivisionError):
        point = None
    return point, taken


def locations_tz():
    from zoneinfo import ZoneInfo
    return ZoneInfo("Asia/Kolkata")


# ---------------------------------------------------------------- vision

async def _vision(jpeg: bytes) -> dict:
    from .agent import agent  # shares the agent's key/model rotation
    config = types.GenerateContentConfig(
        system_instruction=VISION_PROMPT,
        response_mime_type="application/json",
        response_json_schema=VISION_SCHEMA,
        thinking_config=types.ThinkingConfig(thinking_level="low"),
    )
    resp = await agent._generate(
        [types.Content(role="user", parts=[types.Part.from_bytes(data=jpeg, mime_type="image/jpeg"),
                                           types.Part(text="Analyse this photo.")])], config)
    return json.loads(resp.text or "{}")


def _blur(img: Image.Image, boxes: list[list[int]]) -> Image.Image:
    w, h = img.size
    for b in boxes:
        if len(b) != 4:
            continue
        y0, x0, y1, x1 = (max(0, min(1000, v)) for v in b)
        box = (int(x0 * w / 1000), int(y0 * h / 1000), int(x1 * w / 1000), int(y1 * h / 1000))
        if box[2] - box[0] < 4 or box[3] - box[1] < 4:
            continue
        # pad 15% so the whole face/plate is covered
        pw, ph = (box[2] - box[0]) * 0.15, (box[3] - box[1]) * 0.15
        box = (max(0, int(box[0] - pw)), max(0, int(box[1] - ph)), min(w, int(box[2] + pw)), min(h, int(box[3] + ph)))
        region = img.crop(box).filter(ImageFilter.GaussianBlur(radius=max(8, (box[2] - box[0]) // 6)))
        img.paste(region, box)
    return img


# ---------------------------------------------------------------- trust

def _forecast_row(location_id: int, at: int) -> dict | None:
    with session() as conn:
        r = conn.execute(
            "SELECT * FROM forecast_hourly WHERE location_id=? AND valid_time BETWEEN ? AND ? "
            "ORDER BY ABS(valid_time - ?) LIMIT 1", (location_id, at - 5400, at + 5400, at)).fetchone()
    return dict(r) if r else None


def trust_score(labels: dict, row: dict | None, exif_gps: bool, exif_time: bool, gps_gap_km: float | None) -> tuple[float, list[str]]:
    """0..1. Agreement with the forecast for that place/hour is the main signal."""
    score, why = 0.5, []
    cond = labels.get("condition")
    if row:
        mm, prob = row.get("precip_mm") or 0, row.get("precip_prob") or 0
        vis = (row.get("visibility_m") or 20000) / 1000
        code = row.get("weather_code") or 0
        if cond in RAINY:
            if mm > 0.1 or prob >= 50 or code >= 51:
                score += 0.3; why.append("matches forecast rain")
            elif prob < 20:
                score -= 0.25; why.append("forecast expected no rain")
        elif cond == "clear":
            if mm > 2:
                score -= 0.3; why.append("forecast expected rain")
            elif (row.get("cloud_pct") or 0) < 50:
                score += 0.2; why.append("matches forecast clear sky")
        elif cond in ("fog", "haze_smog"):
            if vis < 3 or code in (45, 48):
                score += 0.3; why.append("matches low visibility forecast")
        elif cond == "overcast" and (row.get("cloud_pct") or 0) >= 60:
            score += 0.2; why.append("matches forecast cloud cover")
    else:
        why.append("no forecast to compare")
    if exif_gps:
        score += 0.1; why.append("GPS in photo")
    if exif_time:
        score += 0.1; why.append("capture time in photo")
    if gps_gap_km is not None and gps_gap_km > 20:
        score -= 0.3; why.append(f"photo GPS {gps_gap_km:.0f} km from stated location")
        score = min(score, 0.6)  # location doubt: never auto-publish as live
    return round(max(0.0, min(1.0, score)), 2), why


# ---------------------------------------------------------------- pipeline

_uploads: dict[str, list[float]] = {}


def check_rate(ip: str, per_hour: int = 10) -> str:
    h = hashlib.sha256(f"wgpt:{ip}".encode()).hexdigest()[:16]
    now = time.time()
    recent = [t for t in _uploads.get(h, []) if now - t < 3600]
    if len(recent) >= per_hour:
        raise PhotoRejected("Upload limit reached (10 per hour). Please try later.")
    _uploads[h] = recent + [now]
    return h


async def process_upload(data: bytes, lat: float | None, lon: float | None, loc_source: str,
                         caption: str | None, tag: str | None, uploader: str) -> dict:
    if len(data) > MAX_BYTES:
        raise PhotoRejected("Photo is larger than 10 MB.")
    try:
        img = Image.open(io.BytesIO(data))
        img.verify()
        img = Image.open(io.BytesIO(data))
    except (UnidentifiedImageError, OSError):
        raise PhotoRejected("That file isn't a readable JPEG/PNG/WebP image.")
    if img.format not in ("JPEG", "PNG", "WEBP", "MPO"):
        raise PhotoRejected(f"{img.format} images aren't supported; use JPEG, PNG or WebP.")

    gps, exif_taken = _exif_gps_time(img)
    now = int(time.time())
    taken = exif_taken if exif_taken and exif_taken <= now + 600 else now
    if now - taken > LIVE_WINDOW_S:
        raise PhotoRejected("This photo was taken more than 3 hours ago. Only recent photos can be shared as live reports.")

    gap = None
    if gps and lat is not None and lon is not None:
        gap = locations.haversine_km(gps[0], gps[1], lat, lon)
    if gps:
        lat, lon, loc_source = gps[0], gps[1], "exif"
    if lat is None or lon is None:
        raise PhotoRejected("No location: allow location access or drop a pin on the map.")

    # normalise orientation + size, re-encode (this drops EXIF and anything embedded)
    img = ImageOps.exif_transpose(img).convert("RGB")
    img.thumbnail((1600, 1600))
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=85)
    labels = await _vision(buf.getvalue())
    if not labels.get("safe", False):
        raise PhotoRejected("This photo can't be shared on a public feed.")
    if not labels.get("is_outdoor_weather", False):
        raise PhotoRejected("We couldn't see outdoor weather in this photo. Try a shot of the sky or street.")

    img = _blur(img, labels.get("blur_boxes") or [])
    near = locations.point_location(lat, lon, label="Photo")
    nearest = locations.nearest_location(lat, lon)
    ref = nearest[0] if nearest and nearest[1] <= 40 else None
    row = _forecast_row(ref["id"], taken) if ref else None
    trust, why = trust_score(labels, row, bool(gps), bool(exif_taken), gap)
    status = "live" if trust >= 0.7 else "unverified" if trust >= 0.4 else "held"

    PHOTO_DIR.mkdir(parents=True, exist_ok=True)
    stem = uuid.uuid4().hex
    img.save(PHOTO_DIR / f"{stem}.jpg", "JPEG", quality=82, optimize=True)
    thumb = img.copy()
    thumb.thumbnail((420, 420))
    thumb.save(PHOTO_DIR / f"{stem}_t.jpg", "JPEG", quality=78)
    labels["blurred_regions"] = len(labels.pop("blur_boxes", None) or [])

    with session() as conn:
        pid = conn.execute(
            """INSERT INTO photos (uploaded_at, taken_at, time_source, lat_exact, lon_exact, lat_pub, lon_pub,
                 loc_source, location_id, place_name, caption, user_tag, labels_json, trust, trust_reasons,
                 status, file, thumb, uploader)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?) RETURNING id""",
            (now, taken, "exif" if exif_taken else "upload", lat, lon, round(lat, 2), round(lon, 2), loc_source,
             near["id"], (ref or near)["name"], (caption or "")[:280] or None, tag, json.dumps(labels), trust,
             "; ".join(why), status, f"{stem}.jpg", f"{stem}_t.jpg", uploader)).fetchone()[0]
    return public_view(get(pid), now)


def get(pid: int) -> dict | None:
    with session() as conn:
        r = conn.execute("SELECT * FROM photos WHERE id=?", (pid,)).fetchone()
    return dict(r) if r else None


def public_view(r: dict, now: int | None = None) -> dict:
    now = now or int(time.time())
    labels = json.loads(r["labels_json"] or "{}")
    mins = max(0, (now - r["taken_at"]) // 60)
    return {
        "id": r["id"], "status": r["status"], "trust": r["trust"], "trust_reasons": r["trust_reasons"],
        "lat": r["lat_pub"], "lon": r["lon_pub"], "place": r["place_name"],
        "taken_at": r["taken_at"], "minutes_ago": mins,
        "condition": labels.get("condition"), "intensity": labels.get("intensity"),
        "hazards": labels.get("hazards", []), "description": labels.get("description"),
        "caption": r["caption"], "user_tag": r["user_tag"],
        "url": f"/api/photos/file/{r['file']}", "thumb_url": f"/api/photos/file/{r['thumb']}",
        "sample": bool(r.get("demo")), "credit": r.get("credit"),
    }


def nearby(lat: float, lon: float, radius_km: float = 10, since_s: int = LIVE_DISPLAY_S, limit: int = 12) -> list[dict]:
    now = int(time.time())
    d = radius_km / 111 + 0.05
    with session() as conn:
        rows = [dict(r) for r in conn.execute(
            """SELECT * FROM photos WHERE status IN ('live','unverified') AND taken_at >= ?
                 AND lat_pub BETWEEN ? AND ? AND lon_pub BETWEEN ? AND ? ORDER BY taken_at DESC LIMIT 200""",
            (now - since_s, lat - d, lat + d, lon - d * 1.2, lon + d * 1.2))]
    rows = [r for r in rows if locations.haversine_km(lat, lon, r["lat_pub"], r["lon_pub"]) <= radius_km]
    rows.sort(key=lambda r: (r["status"] != "live", -r["taken_at"]))
    return [public_view(r, now) for r in rows[:limit]]


def all_live() -> list[dict]:
    now = int(time.time())
    with session() as conn:
        rows = [dict(r) for r in conn.execute(
            "SELECT * FROM photos WHERE status IN ('live','unverified') AND taken_at >= ? ORDER BY taken_at DESC LIMIT 500",
            (now - LIVE_DISPLAY_S,))]
    return [public_view(r, now) for r in rows]


def report(pid: int) -> dict:
    with session() as conn:
        conn.execute("UPDATE photos SET reports = reports + 1 WHERE id=?", (pid,))
        # 3 reports pull a photo for review
        conn.execute("UPDATE photos SET status='held' WHERE id=? AND reports >= 3 AND status IN ('live','unverified')", (pid,))
    r = get(pid)
    return {"id": pid, "status": r["status"] if r else None}


def moderation_queue() -> list[dict]:
    with session() as conn:
        rows = [dict(r) for r in conn.execute(
            "SELECT * FROM photos WHERE status='held' OR reports > 0 ORDER BY uploaded_at DESC LIMIT 100")]
    return [public_view(r) | {"reports": r["reports"]} for r in rows]


def moderate(pid: int, action: str) -> dict:
    status = {"approve": "live", "remove": "removed"}[action]
    with session() as conn:
        conn.execute("UPDATE photos SET status=?, reports=0 WHERE id=?", (status, pid))
    return {"id": pid, "status": status}
