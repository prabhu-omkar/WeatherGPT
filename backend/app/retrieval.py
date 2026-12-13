"""Retrieval functions over the knowledge base. These are the ONLY way the agent
sees weather data. Every result carries `citations` built here, in code.
"""
from __future__ import annotations

import json
import logging
import time
from datetime import datetime
from zoneinfo import ZoneInfo

from . import locations
from .db import session
from .geo_names import names_match, normalise_place, states_match
from .ingest import jobs
from .knowledge import index
from .sources import openmeteo, sachet
from .weather_terms import (COLOR_MEANING, aqi_band, chance_words, describe_code,
                            rain_intensity_words)

log = logging.getLogger(__name__)

STALE_AFTER_S = 6 * 3600      # refetch on demand if older than this
HOURLY_MAX_WINDOW_H = 36       # longer windows return daily rows


def _fmt(ts: int, tz: str, with_day: bool = True) -> str:
    dt = datetime.fromtimestamp(ts, ZoneInfo(tz))
    return dt.strftime("%a %d %b %H:%M" if with_day else "%H:%M")


def _fmt_stamp(ts: int, tz: str) -> str:
    dt = datetime.fromtimestamp(ts, ZoneInfo(tz))
    return dt.strftime("%d %b %H:%M ") + (dt.tzname() or "")


def _r(x, nd=1):
    return None if x is None else round(float(x), nd)


def _loc_or_error(location_id: int) -> dict | None:
    loc = locations.get_location(int(location_id))
    if loc:
        locations.touch(loc["id"])
    return loc


def _ensure_fresh(loc: dict) -> int | None:
    """Return the fetched_at of the stored forecast, fetching live if missing/stale (FR-1.10)."""
    with session() as conn:
        row = conn.execute("SELECT MAX(run_fetched_at) FROM forecast_hourly WHERE location_id=?",
                           (loc["id"],)).fetchone()
    fetched = row[0] if row else None
    if fetched is None or time.time() - fetched > STALE_AFTER_S:
        try:
            jobs.fetch_forecast_for([loc])
            jobs.fetch_aqi_for([loc])
            fetched = int(time.time())
        except Exception as e:  # serve stale cache with a warning (NFR-4)
            log.warning("on-demand fetch failed for %s: %s", loc["name"], e)
    return fetched


def _forecast_citation(loc: dict, fetched: int) -> dict:
    return {
        "id": f"forecast:{loc['id']}:{fetched}",
        "label": f"Open-Meteo forecast for {loc['name']}, fetched {_fmt_stamp(fetched, loc['timezone'])}",
        "source": openmeteo.SOURCE_FORECAST,
        "url": "https://open-meteo.com/",
        "fetched_at": fetched,
    }


def _parse_window(start: str, end: str, tz: str) -> tuple[int, int]:
    def p(s: str) -> int:
        dt = datetime.fromisoformat(s)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=ZoneInfo(tz))
        return int(dt.timestamp())
    return p(start), p(end)


def get_forecast(location_id: int, start: str, end: str) -> dict:
    loc = _loc_or_error(location_id)
    if not loc:
        return {"status": "error", "error": "unknown location_id; call geocode first"}
    tz = loc["timezone"]
    try:
        t0, t1 = _parse_window(start, end, tz)
    except ValueError:
        return {"status": "error", "error": "start/end must be ISO datetimes (use parse_time output)"}
    if t1 <= t0:
        t1 = t0 + 3600
    fetched = _ensure_fresh(loc)
    with session() as conn:
        bounds = conn.execute("SELECT MIN(valid_time), MAX(valid_time) FROM forecast_hourly WHERE location_id=?",
                              (loc["id"],)).fetchone()
        if not bounds or bounds[0] is None:
            return {"status": "no_data", "location": loc["name"],
                    "reason": "No forecast data could be retrieved for this location."}
        first, last = bounds
        if t0 > last:
            return {"status": "no_data", "location": loc["name"],
                    "reason": "Requested time is beyond the forecast horizon.",
                    "forecast_available_until": _fmt(last, tz), "citations": [_forecast_citation(loc, fetched)]}
        if t1 < first:
            return {"status": "no_data", "location": loc["name"],
                    "reason": "Requested time is in the past beyond our 24-hour history.",
                    "history_available_from": _fmt(first, tz)}
        window_h = (t1 - t0) / 3600
        result: dict = {
            "status": "ok",
            "location": {"id": loc["id"], "name": loc["name"], "district": loc["district"],
                         "state": loc["state"], "lat": loc["lat"], "lon": loc["lon"], "timezone": tz},
            "window": {"start": _fmt(t0, tz), "end": _fmt(t1, tz)},
            "units": {"temp": "°C", "precip": "mm (per hour for hourly rows, day total for daily)",
                      "wind": "km/h", "visibility": "km", "precip_prob": "%"},
            "data_as_of": _fmt_stamp(fetched, tz) if fetched else None,
        }
        if window_h <= HOURLY_MAX_WINDOW_H:
            rows = conn.execute(
                "SELECT * FROM forecast_hourly WHERE location_id=? AND valid_time>=? AND valid_time<? ORDER BY valid_time",
                (loc["id"], t0 - (t0 % 3600), t1)).fetchall()
            hourly = [{
                "time": _fmt(r["valid_time"], tz),
                "observed_or_past": bool(r["valid_time"] < time.time() - 3600),
                "condition": describe_code(r["weather_code"]),
                "temp_c": _r(r["temp_c"]), "feels_like_c": _r(r["feels_c"]), "humidity_pct": _r(r["rh"], 0),
                "precip_mm": _r(r["precip_mm"]), "rain_intensity": rain_intensity_words(r["precip_mm"]),
                "precip_prob_pct": _r(r["precip_prob"], 0), "rain_chance": chance_words(r["precip_prob"]),
                "snow_cm": _r(r["snow_cm"]), "cloud_pct": _r(r["cloud_pct"], 0),
                "visibility_km": _r((r["visibility_m"] or 0) / 1000) if r["visibility_m"] is not None else None,
                "wind_kmh": _r(r["wind_kmh"], 0), "wind_dir_deg": _r(r["wind_dir"], 0),
                "gust_kmh": _r(r["gust_kmh"], 0), "uv_index": _r(r["uv"]),
                "weather_code": r["weather_code"],
            } for r in rows]
            result["hourly"] = hourly
            if hourly:
                probs = [h["precip_prob_pct"] for h in hourly if h["precip_prob_pct"] is not None]
                temps = [h["temp_c"] for h in hourly if h["temp_c"] is not None]
                wettest = max(hourly, key=lambda h: (h["precip_mm"] or 0, h["precip_prob_pct"] or 0))
                result["summary"] = {
                    "temp_min_c": min(temps) if temps else None,
                    "temp_max_c": max(temps) if temps else None,
                    "max_precip_prob_pct": max(probs) if probs else None,
                    "max_rain_chance": chance_words(max(probs)) if probs else None,
                    "total_precip_mm": _r(sum(h["precip_mm"] or 0 for h in hourly)),
                    "wettest_hour": wettest["time"] if (wettest["precip_mm"] or 0) > 0 else None,
                    "max_gust_kmh": max((h["gust_kmh"] or 0 for h in hourly), default=None),
                }
        else:
            d0 = datetime.fromtimestamp(t0, ZoneInfo(tz)).strftime("%Y-%m-%d")
            d1 = datetime.fromtimestamp(t1 - 1, ZoneInfo(tz)).strftime("%Y-%m-%d")
            rows = conn.execute(
                "SELECT * FROM forecast_daily WHERE location_id=? AND date>=? AND date<=? ORDER BY date",
                (loc["id"], d0, d1)).fetchall()
            result["daily"] = [{
                "date": datetime.strptime(r["date"], "%Y-%m-%d").strftime("%a %d %b"),
                "condition": describe_code(r["weather_code"]),
                "temp_min_c": _r(r["tmin"]), "temp_max_c": _r(r["tmax"]),
                "precip_total_mm": _r(r["precip_sum"]), "precip_hours": _r(r["precip_hours"]),
                "max_precip_prob_pct": _r(r["precip_prob_max"], 0), "rain_chance": chance_words(r["precip_prob_max"]),
                "wind_max_kmh": _r(r["wind_max_kmh"], 0), "gust_max_kmh": _r(r["gust_max_kmh"], 0),
                "uv_max": _r(r["uv_max"]),
                "sunrise": _fmt(r["sunrise"], tz, False) if r["sunrise"] else None,
                "sunset": _fmt(r["sunset"], tz, False) if r["sunset"] else None,
                "weather_code": r["weather_code"],
            } for r in rows]
            days = result["daily"]
            if days:
                wettest = max(days, key=lambda d: d["precip_total_mm"] or 0)
                result["summary"] = {
                    "days": len(days),
                    "temp_min_c": min((d["temp_min_c"] for d in days if d["temp_min_c"] is not None), default=None),
                    "temp_max_c": max((d["temp_max_c"] for d in days if d["temp_max_c"] is not None), default=None),
                    "total_precip_mm": _r(sum(d["precip_total_mm"] or 0 for d in days)),
                    "max_precip_prob_pct": max((d["max_precip_prob_pct"] or 0 for d in days), default=None),
                    "wettest_day": wettest["date"] if (wettest["precip_total_mm"] or 0) > 0 else None,
                }
            result["note"] = "Window longer than 36 h: daily summaries returned. Ask for a specific day for hourly detail."
        if t1 > last:
            result["horizon_note"] = f"Forecast only available until {_fmt(last, tz)}; later times have no data."
    result["citations"] = [_forecast_citation(loc, fetched)] if fetched else []
    return result


def get_current(location_id: int) -> dict:
    loc = _loc_or_error(location_id)
    if not loc:
        return {"status": "error", "error": "unknown location_id; call geocode first"}
    fetched = _ensure_fresh(loc)
    with session() as conn:
        r = conn.execute("SELECT * FROM current_conditions WHERE location_id=?", (loc["id"],)).fetchone()
    if not r:
        return {"status": "no_data", "location": loc["name"], "reason": "No current conditions available."}
    tz = loc["timezone"]
    return {
        "status": "ok",
        "location": {"id": loc["id"], "name": loc["name"], "district": loc["district"], "state": loc["state"]},
        "observed_time": _fmt(r["obs_time"], tz),
        "kind": "model analysis of current conditions (not a station observation)",
        "condition": describe_code(r["weather_code"]),
        "temp_c": _r(r["temp_c"]), "feels_like_c": _r(r["feels_c"]), "humidity_pct": _r(r["rh"], 0),
        "precip_mm_last_hour": _r(r["precip_mm"]), "cloud_pct": _r(r["cloud_pct"], 0),
        "wind_kmh": _r(r["wind_kmh"], 0), "wind_dir_deg": _r(r["wind_dir"], 0), "gust_kmh": _r(r["gust_kmh"], 0),
        "is_day": bool(r["is_day"]), "weather_code": r["weather_code"],
        "data_as_of": _fmt_stamp(r["fetched_at"], tz),
        "citations": [_forecast_citation(loc, r["fetched_at"])],
    }


def _alert_match(a: dict, loc: dict) -> str | None:
    """'district' | 'text' | 'state' (area not specific) | None."""
    if a["state"] and not states_match(a["state"], loc["state"]):
        return None
    loc_district = normalise_place(loc.get("district"))
    loc_city = normalise_place(loc.get("name"))
    districts = json.loads(a["districts_json"] or "[]")
    if districts:
        if any(names_match(d, loc_district) or names_match(d, loc_city) for d in districts):
            return "district"
        return None
    if _text_mentions(a, loc, loc_district, loc_city):
        return "text"
    # Free-text/native-script area we couldn't resolve: show state-wide, clearly labelled
    if a["state"] and loc.get("state"):
        return "state"
    return None


def _text_mentions(a: dict, loc: dict, loc_district: str, loc_city: str) -> bool:
    hay = normalise_place(" ".join(x for x in (a["area_desc"], a["headline"]) if x))
    hay_words = f" {hay} "
    for name in (loc_district, loc_city):
        if name and len(name) > 3 and f" {name} " in hay_words:
            return bool(a["state"]) or _state_in_text(loc, hay)
    return False


def _state_in_text(loc: dict, hay: str) -> bool:
    st = normalise_place(loc.get("state"))
    return bool(st) and st in hay


def _alert_view(a: dict, tz: str, match: str) -> dict:
    guidance = index.search(f"{a['event'] or ''} {a['headline'] or ''}", kinds=["guidance"], limit=1)
    return {
        "alert_id": a["guid"],
        "event": a["event"],
        "severity": a["severity"], "urgency": a["urgency"], "certainty": a["certainty"],
        "color": a["color_level"],
        "color_meaning": COLOR_MEANING.get(a["color_level"]),
        "color_note": "Colour derived from CAP severity (Moderate=yellow, Severe=orange, Extreme=red).",
        "headline": a["headline"],
        "description": a["description"],
        "official_instruction": a["instruction"],
        "area": a["area_desc"],
        "area_match": {"district": "your district is named in the alert",
                       "text": "your place is mentioned in the alert text",
                       "state": "state-level: the alert's area could not be resolved to districts, "
                                "so it may or may not cover this place"}[match],
        "issued_by": a["sender_name"] or a["sender"],
        "valid_from": _fmt(a["effective"], tz) if a["effective"] else None,
        "valid_until": _fmt(a["expires"], tz) if a["expires"] else None,
        "what_to_do_reference": (
            {"title": guidance[0]["title"], "text": guidance[0]["text"][:900], "source": guidance[0]["source"]}
            if guidance else None),
    }


def _alert_citation(a: dict, tz: str) -> dict:
    return {
        "id": f"alert:{a['guid']}",
        "label": f"{sachet.SOURCE}: {a['event']} ({a['sender_name'] or a['sender']}), issued "
                 f"{_fmt_stamp(a['sent'], tz) if a['sent'] else 'n/a'}",
        "source": sachet.SOURCE, "url": a["source_url"], "fetched_at": a["fetched_at"],
    }


def active_alerts() -> list[dict]:
    now = int(time.time())
    with session() as conn:
        rows = conn.execute(
            """SELECT * FROM alerts WHERE superseded = 0 AND COALESCE(status,'Actual') = 'Actual'
                 AND (expires IS NULL OR expires > ?) ORDER BY
                 CASE severity WHEN 'Extreme' THEN 0 WHEN 'Severe' THEN 1 WHEN 'Moderate' THEN 2 ELSE 3 END,
                 sent DESC""", (now,)).fetchall()
    return [dict(r) for r in rows]


def alerts_freshness() -> int | None:
    with session() as conn:
        r = conn.execute("SELECT MAX(finished_at) FROM ingestion_runs WHERE worker='alerts' AND status IN ('ok','partial')").fetchone()
    return r[0] if r else None


def get_alerts(location_id: int) -> dict:
    loc = _loc_or_error(location_id)
    if not loc:
        return {"status": "error", "error": "unknown location_id; call geocode first"}
    tz = loc["timezone"]
    checked = alerts_freshness()
    feed_citation = {
        "id": "alerts-feed", "label": f"{sachet.SOURCE}, checked {_fmt_stamp(checked, tz) if checked else 'never'}",
        "source": sachet.SOURCE, "url": "https://sachet.ndma.gov.in/", "fetched_at": checked,
    }
    if loc.get("country_code") not in (None, "IN") and loc.get("country") not in (None, "India"):
        return {"status": "not_covered", "location": loc["name"],
                "reason": "Official alerts are only available for India (NDMA Sachet).", "alerts": []}
    matched = [(a, m) for a in active_alerts() if (m := _alert_match(a, loc))]
    # specific matches first, state-level last
    matched.sort(key=lambda am: {"district": 0, "text": 1, "state": 2}[am[1]])
    return {
        "status": "ok",
        "location": {"name": loc["name"], "district": loc["district"], "state": loc["state"]},
        "matching": "by district/state name (Sachet does not publish polygons publicly)",
        "feed_checked_at": _fmt_stamp(checked, tz) if checked else None,
        "count": len(matched),
        "alerts": [_alert_view(a, tz, m) for a, m in matched[:6]],
        "citations": [_alert_citation(a, tz) for a, _ in matched[:6]] or [feed_citation],
    }


def get_aqi(location_id: int, start: str, end: str) -> dict:
    loc = _loc_or_error(location_id)
    if not loc:
        return {"status": "error", "error": "unknown location_id; call geocode first"}
    tz = loc["timezone"]
    _ensure_fresh(loc)
    try:
        t0, t1 = _parse_window(start, end, tz)
    except ValueError:
        return {"status": "error", "error": "start/end must be ISO datetimes"}
    with session() as conn:
        rows = conn.execute(
            "SELECT * FROM aqi_hourly WHERE location_id=? AND valid_time>=? AND valid_time<? ORDER BY valid_time",
            (loc["id"], t0 - (t0 % 3600), max(t1, t0 + 3600))).fetchall()
    if not rows:
        return {"status": "no_data", "location": loc["name"], "reason": "No air-quality data for that window."}
    step = max(1, len(rows) // 24)
    fetched = max(r["fetched_at"] for r in rows)
    return {
        "status": "ok",
        "location": loc["name"],
        "scale": "US AQI (0-500)",
        "hourly": [{"time": _fmt(r["valid_time"], tz), "us_aqi": _r(r["us_aqi"], 0), "band": aqi_band(r["us_aqi"]),
                    "pm25_ugm3": _r(r["pm25"]), "pm10_ugm3": _r(r["pm10"])} for r in rows[::step]],
        "max_us_aqi": _r(max((r["us_aqi"] or 0) for r in rows), 0),
        "citations": [{"id": f"aqi:{loc['id']}:{fetched}",
                       "label": f"Open-Meteo Air Quality (CAMS) for {loc['name']}, fetched {_fmt_stamp(fetched, tz)}",
                       "source": openmeteo.SOURCE_AQI, "url": "https://open-meteo.com/en/docs/air-quality-api",
                       "fetched_at": fetched}],
    }


def search_knowledge(query: str, state: str | None = None) -> dict:
    docs = index.search(query, kinds=["glossary", "guidance", "bulletin", "lesson"], limit=3)
    alerts_docs = index.search(query, kinds=["alert"], state=state, limit=2) if state else []
    hits = docs + alerts_docs
    if not hits:
        return {"status": "no_data", "reason": "Nothing in the knowledge base matches that question."}
    return {
        "status": "ok",
        "results": [{"title": d["title"], "kind": d["kind"], "text": d["text"][:1500], "source": d["source"]}
                    for d in hits],
        "citations": [{"id": f"doc:{d['doc_key']}", "label": f"{d['title']} ({d['source']})",
                       "source": d["source"], "url": d["url"], "fetched_at": None} for d in hits],
    }
