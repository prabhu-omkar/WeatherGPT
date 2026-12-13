"""Phase 2 map data: district polygons, alert->polygon mapping, timeline, field points."""
from __future__ import annotations

import json
import time
from datetime import datetime
from functools import lru_cache
from zoneinfo import ZoneInfo

from . import retrieval
from .config import BACKEND_DIR
from .db import session
from .geo_names import names_match, normalise_place, states_match
from .weather_terms import describe_code

DISTRICTS_FILE = BACKEND_DIR / "data" / "district_boundaries.geojson"
SEVERITY_RANK = {"Extreme": 3, "Severe": 2, "Moderate": 1, "Minor": 0}


@lru_cache(maxsize=1)
def _district_index() -> list[dict]:
    fc = json.loads(DISTRICTS_FILE.read_text(encoding="utf-8"))
    return [{"id": f["id"], "lgd": set(f["properties"]["lgd"]), "name": normalise_place(f["properties"]["name"]),
             "label": f["properties"]["name"], "state": f["properties"]["state"], "bbox": _bbox(f["geometry"])}
            for f in fc["features"]]


def _bbox(geom: dict) -> list[float]:
    xs, ys = [], []

    def walk(c):
        if isinstance(c[0], (int, float)):
            xs.append(c[0]); ys.append(c[1])
        else:
            for x in c:
                walk(x)
    walk(geom["coordinates"])
    return [min(xs), min(ys), max(xs), max(ys)]


def alert_polygon_ids(a: dict) -> list[int]:
    """Census-2011 district polygon ids covered by an alert: LGD codes first, then names."""
    codes = set(json.loads(a["lgd_codes_json"] or "[]"))
    ids = [d["id"] for d in _district_index() if d["lgd"] & codes]
    if ids:
        return ids
    names = json.loads(a["districts_json"] or "[]")
    return [d["id"] for d in _district_index()
            if states_match(a["state"], d["state"]) and any(names_match(n, d["name"]) for n in names)]


def alerts_for_map() -> dict:
    rows = retrieval.active_alerts()
    out, by_polygon = [], {}
    for a in rows:
        ids = alert_polygon_ids(a)
        idx = {d["id"]: d for d in _district_index()}
        zones = [idx[i] for i in ids if i in idx]
        bbox = ([min(z["bbox"][0] for z in zones), min(z["bbox"][1] for z in zones),
                 max(z["bbox"][2] for z in zones), max(z["bbox"][3] for z in zones)] if zones else None)
        out.append({"guid": a["guid"], "event": a["event"], "severity": a["severity"], "color": a["color_level"],
                    "urgency": a["urgency"], "certainty": a["certainty"],
                    "headline": a["headline"], "instruction": a["instruction"], "area": a["area_desc"],
                    "state": a["state"], "issued_by": a["sender_name"] or a["sender"],
                    "effective": a["effective"], "expires": a["expires"], "polygon_ids": ids,
                    "districts": sorted({z["label"] for z in zones}), "bbox": bbox})
        for pid in ids:
            cur = by_polygon.get(pid)
            if cur is None or SEVERITY_RANK.get(a["severity"], 0) > SEVERITY_RANK.get(cur["severity"], 0):
                by_polygon[pid] = {"color": a["color_level"], "severity": a["severity"], "event": a["event"], "guid": a["guid"]}
    severity = {"Extreme": 0, "Severe": 1, "Moderate": 2}
    out.sort(key=lambda x: (severity.get(x["severity"], 3), -(x["expires"] or 0)))
    return {"checked_at": retrieval.alerts_freshness(), "alerts": out, "by_polygon": by_polygon}


def timeline(location_id: int, hours_back: int = 2, hours_ahead: int = 72) -> dict:
    loc = retrieval._loc_or_error(location_id)
    if not loc:
        return {"status": "error", "error": "unknown location"}
    retrieval._ensure_fresh(loc)
    now = int(time.time())
    t0 = now - now % 3600 - hours_back * 3600
    t1 = t0 + (hours_back + hours_ahead + 1) * 3600
    tz = ZoneInfo(loc["timezone"])
    with session() as conn:
        rows = conn.execute("SELECT * FROM forecast_hourly WHERE location_id=? AND valid_time>=? AND valid_time<? "
                            "ORDER BY valid_time", (loc["id"], t0, t1)).fetchall()
        days = conn.execute("SELECT date, sunrise, sunset FROM forecast_daily WHERE location_id=?", (loc["id"],)).fetchall()
    return {
        "status": "ok",
        "location": {"id": loc["id"], "name": loc["name"], "lat": loc["lat"], "lon": loc["lon"], "timezone": loc["timezone"]},
        "now": now,
        "hours": [{
            "t": r["valid_time"],
            "local": datetime.fromtimestamp(r["valid_time"], tz).strftime("%a %d %b %H:%M"),
            "temp_c": r["temp_c"], "precip_mm": r["precip_mm"], "precip_prob": r["precip_prob"],
            "snow_cm": r["snow_cm"], "cloud_pct": r["cloud_pct"],
            "visibility_km": None if r["visibility_m"] is None else r["visibility_m"] / 1000,
            "wind_kmh": r["wind_kmh"], "wind_dir": r["wind_dir"], "gust_kmh": r["gust_kmh"],
            "code": r["weather_code"], "condition": describe_code(r["weather_code"]), "is_day": r["is_day"],
        } for r in rows],
        "sun": {d["date"]: {"sunrise": d["sunrise"], "sunset": d["sunset"]} for d in days},
    }


def field_points(at: int | None = None) -> dict:
    """GeoJSON points (master cities) with values at the given hour, for India-wide layers."""
    at = at or int(time.time())
    # hourly rows sit on *local* hour boundaries (IST rows are at :30 UTC): take the row within ±30 min
    lo, hi = at - 1800, at + 1800
    with session() as conn:
        rows = conn.execute(
            """SELECT l.id, l.name, l.lat, l.lon, f.temp_c, f.precip_mm, f.precip_prob, f.snow_cm, f.cloud_pct,
                      f.wind_kmh, f.wind_dir, f.weather_code
               FROM locations l JOIN forecast_hourly f ON f.location_id = l.id AND f.valid_time >= ? AND f.valid_time < ?
               WHERE l.is_master = 1""", (lo, hi)).fetchall()
        aqi = {r["location_id"]: r["us_aqi"] for r in conn.execute(
            "SELECT location_id, us_aqi FROM aqi_hourly WHERE valid_time >= ? AND valid_time < ?", (lo, hi))}
    hour = at
    return {
        "type": "FeatureCollection", "valid_time": hour,
        "features": [{
            "type": "Feature", "id": r["id"],
            "geometry": {"type": "Point", "coordinates": [r["lon"], r["lat"]]},
            "properties": {"id": r["id"], "name": r["name"], "temp_c": r["temp_c"], "precip_mm": r["precip_mm"] or 0,
                           "precip_prob": r["precip_prob"] or 0, "snow_cm": r["snow_cm"] or 0, "cloud_pct": r["cloud_pct"],
                           "wind_kmh": r["wind_kmh"], "wind_dir": r["wind_dir"], "code": r["weather_code"],
                           "us_aqi": aqi.get(r["id"])},
        } for r in rows],
    }


# ---------------------------------------------------------------- mascot tips (rule-based, from live data)

def daily_tips(location_id: int) -> dict:
    """5-6 plain-language tips for the rest of today, computed from our data (no LLM)."""
    from datetime import datetime as _dt
    loc = retrieval._loc_or_error(location_id)
    if not loc:
        return {"status": "error", "error": "unknown location"}
    tz = ZoneInfo(loc["timezone"])
    now = _dt.now(tz)
    end = now.replace(hour=23, minute=59)
    fc = retrieval.get_forecast(loc["id"], now.isoformat(), end.isoformat())
    hours = fc.get("hourly") or []
    alerts = retrieval.get_alerts(loc["id"]).get("alerts", [])
    aqi = retrieval.get_aqi(loc["id"], now.isoformat(), end.isoformat())
    tips: list[dict] = []
    for a in alerts[:1]:
        tips.append({"icon": "alert", "tone": "warn",
                     "text": f"{(a['color'] or '').title()} alert: {a['event']} until {a['valid_until']}. {a.get('official_instruction') or ''}".strip()})
    if hours:
        wet = [h for h in hours if (h["precip_prob_pct"] or 0) >= 50 or (h["precip_mm"] or 0) >= 0.5]
        if wet:
            first, last = wet[0]["time"][-5:], wet[-1]["time"][-5:]
            heavy = max(h["precip_mm"] or 0 for h in wet)
            tips.append({"icon": "umbrella", "tone": "warn",
                         "text": f"Carry an umbrella: rain is likely between {first} and {last}"
                                 + (" and could be heavy. Avoid low-lying roads." if heavy >= 7.6 else ".")})
        else:
            top = max(h["precip_prob_pct"] or 0 for h in hours)
            tips.append({"icon": "sun", "tone": "ok",
                         "text": "No umbrella needed: no rain expected for the rest of today." if top < 5 else
                                 f"No umbrella needed: rain chance stays under {top:.0f}% for the rest of today."})
        tmax = max(h["temp_c"] for h in hours if h["temp_c"] is not None)
        fmax = max(h["feels_like_c"] for h in hours if h["feels_like_c"] is not None)
        hot = next((h for h in hours if h["feels_like_c"] == fmax), hours[0])
        if fmax >= 35:
            tips.append({"icon": "drop", "tone": "warn",
                         "text": f"It will feel like {fmax:.0f}°C around {hot['time'][-5:]}. Drink water often and take breaks in the shade."})
        else:
            tips.append({"icon": "thermo", "tone": "ok", "text": f"Comfortable day: up to {tmax:.0f}°C, feeling like {fmax:.0f}°C at most."})
        uv = max((h["uv_index"] or 0) for h in hours)
        if uv >= 6:
            tips.append({"icon": "sun", "tone": "warn", "text": f"UV index reaches {uv:.0f} at midday. Use sunscreen and a cap between 11 AM and 3 PM."})
        gust = max((h["gust_kmh"] or 0) for h in hours)
        if gust >= 40:
            tips.append({"icon": "wind", "tone": "warn", "text": f"Gusts up to {gust:.0f} km/h. Two-wheeler riders, take care on flyovers."})
        elif gust >= 25:
            tips.append({"icon": "wind", "tone": "ok", "text": f"Breezy at times, with gusts up to {gust:.0f} km/h. Hold on to light umbrellas and dupattas."})
        else:
            tips.append({"icon": "wind", "tone": "ok", "text": f"Light winds (gusts up to {gust:.0f} km/h): fine for cycling and a walk."})
        humid = max((h["humidity_pct"] or 0) for h in hours)
        if humid >= 85:
            tips.append({"icon": "drop", "tone": "ok", "text": f"Humidity up to {humid:.0f}%: it will feel sticky, so wear light cotton."})
    if aqi.get("status") == "ok":
        mx = aqi.get("max_us_aqi") or 0
        band = "good" if mx <= 50 else "moderate" if mx <= 100 else "unhealthy for sensitive groups" if mx <= 150 else "unhealthy"
        tips.append({"icon": "air", "tone": "warn" if mx > 100 else "ok",
                     "text": f"Air quality is {band} (US AQI up to {mx:.0f})."
                             + (" Consider a mask outdoors, especially if you have asthma." if mx > 100 else " Good time to be outside.")})
    return {"status": "ok", "location": loc["name"], "as_of": now.strftime("%I:%M %p").lstrip("0"),
            "tips": tips[:6], "sources": ["Open-Meteo forecast & air quality", "NDMA Sachet alerts"]}
