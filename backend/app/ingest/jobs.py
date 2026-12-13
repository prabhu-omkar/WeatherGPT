"""Ingestion workers. Each job records an ingestion_runs row (shown on /status).

forecast  : Open-Meteo hourly+daily+current (+past 24 h) for master + watched locations
aqi       : Open-Meteo air quality for the same set
alerts    : Sachet RSS -> CAP XML -> alerts table + text index
knowledge : glossary / guidance markdown -> documents (FTS)
"""
from __future__ import annotations

import json
import logging
import sqlite3
import time
import traceback
from contextlib import contextmanager
from typing import Iterator

from ..config import settings
from ..db import session
from ..knowledge import index
from ..sources import openmeteo, sachet

log = logging.getLogger(__name__)


@contextmanager
def run_log(worker: str) -> Iterator[dict]:
    started = int(time.time())
    with session() as conn:
        run_id = conn.execute(
            "INSERT INTO ingestion_runs (worker, started_at, status) VALUES (?,?, 'running') RETURNING id",
            (worker, started)).fetchone()[0]
    state = {"rows": 0, "status": "ok", "detail": ""}
    try:
        yield state
    except Exception as e:
        state["status"] = "error"
        state["detail"] = f"{type(e).__name__}: {e}"
        log.error("%s failed: %s", worker, traceback.format_exc())
    finally:
        with session() as conn:
            conn.execute(
                "UPDATE ingestion_runs SET finished_at=?, status=?, rows=?, detail=? WHERE id=?",
                (int(time.time()), state["status"], state["rows"], state["detail"][:2000], run_id))
        log.info("%s: %s rows=%s %s", worker, state["status"], state["rows"], state["detail"][:200])


def refresh_targets(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    cutoff = int(time.time()) - settings.watch_ttl_days * 86400
    return conn.execute(
        "SELECT * FROM locations WHERE is_master = 1 OR last_requested_at >= ? ORDER BY id", (cutoff,)
    ).fetchall()


def _chunks(seq: list, n: int) -> Iterator[list]:
    for i in range(0, len(seq), n):
        yield seq[i:i + n]


def _store_forecast(conn: sqlite3.Connection, location_id: int, data: dict, fetched_at: int) -> int:
    h = data.get("hourly") or {}
    times = h.get("time") or []
    now = int(time.time())
    rows = []
    for i, t in enumerate(times):
        g = lambda k: (h.get(k) or [None] * len(times))[i]  # noqa: E731
        rows.append((
            location_id, t, fetched_at,
            g("temperature_2m"), g("apparent_temperature"), g("relative_humidity_2m"),
            g("precipitation"), g("precipitation_probability"), g("rain"), g("snowfall"),
            g("cloud_cover"), g("visibility"), g("wind_speed_10m"), g("wind_direction_10m"),
            g("wind_gusts_10m"), g("uv_index"), g("weather_code"), g("is_day"),
            int(t < now), openmeteo.SOURCE_FORECAST,
        ))
    # INSERT OR REPLACE keeps exactly one row per (location, hour): the latest run.
    conn.executemany(
        """INSERT OR REPLACE INTO forecast_hourly VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""", rows)

    d = data.get("daily") or {}
    dtimes = d.get("time") or []
    offset = data.get("utc_offset_seconds", 0)
    drows = []
    for i, t in enumerate(dtimes):
        g = lambda k: (d.get(k) or [None] * len(dtimes))[i]  # noqa: E731
        local_date = time.strftime("%Y-%m-%d", time.gmtime(t + offset))
        drows.append((
            location_id, local_date, fetched_at, g("temperature_2m_min"), g("temperature_2m_max"),
            g("precipitation_sum"), g("precipitation_probability_max"), g("precipitation_hours"),
            g("wind_speed_10m_max"), g("wind_gusts_10m_max"), g("uv_index_max"),
            g("sunrise"), g("sunset"), g("weather_code"), openmeteo.SOURCE_FORECAST,
        ))
    conn.executemany("INSERT OR REPLACE INTO forecast_daily VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", drows)

    c = data.get("current")
    if c:
        conn.execute(
            "INSERT OR REPLACE INTO current_conditions VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (location_id, c["time"], fetched_at, c.get("temperature_2m"), c.get("apparent_temperature"),
             c.get("relative_humidity_2m"), c.get("precipitation"), c.get("cloud_cover"),
             c.get("wind_speed_10m"), c.get("wind_direction_10m"), c.get("wind_gusts_10m"),
             c.get("weather_code"), c.get("is_day"), openmeteo.SOURCE_FORECAST))
    # expire hours older than 2 days (keeps "past 24 h" history)
    conn.execute("DELETE FROM forecast_hourly WHERE location_id=? AND valid_time < ?", (location_id, now - 2 * 86400))
    return len(rows)


def fetch_forecast_for(locations: list[dict]) -> int:
    """Fetch + store forecasts for the given location rows. Used by the job and on demand."""
    total = 0
    for batch in _chunks(locations, openmeteo.BATCH_SIZE):
        points = [openmeteo.Point(r["lat"], r["lon"], r["timezone"]) for r in batch]
        results = openmeteo.fetch_forecast(points)
        fetched_at = int(time.time())
        with session() as conn:
            for loc, data in zip(batch, results):
                total += _store_forecast(conn, loc["id"], data, fetched_at)
    return total


def forecast_job() -> None:
    with run_log("forecast") as st:
        with session() as conn:
            targets = [dict(r) for r in refresh_targets(conn)]
        st["rows"] = fetch_forecast_for(targets)
        st["detail"] = f"{len(targets)} locations"


def fetch_aqi_for(locations: list[dict]) -> int:
    total = 0
    for batch in _chunks(locations, openmeteo.BATCH_SIZE):
        points = [openmeteo.Point(r["lat"], r["lon"], r["timezone"]) for r in batch]
        results = openmeteo.fetch_aqi(points)
        fetched_at = int(time.time())
        with session() as conn:
            for loc, data in zip(batch, results):
                h = data.get("hourly") or {}
                times = h.get("time") or []
                rows = [(loc["id"], t, fetched_at, (h.get("us_aqi") or [None] * len(times))[i],
                         (h.get("pm2_5") or [None] * len(times))[i], (h.get("pm10") or [None] * len(times))[i],
                         openmeteo.SOURCE_AQI) for i, t in enumerate(times)]
                conn.executemany("INSERT OR REPLACE INTO aqi_hourly VALUES (?,?,?,?,?,?,?)", rows)
                conn.execute("DELETE FROM aqi_hourly WHERE location_id=? AND valid_time < ?",
                             (loc["id"], int(time.time()) - 2 * 86400))
                total += len(rows)
    return total


def aqi_job() -> None:
    with run_log("aqi") as st:
        with session() as conn:
            targets = [dict(r) for r in refresh_targets(conn)]
        st["rows"] = fetch_aqi_for(targets)
        st["detail"] = f"{len(targets)} locations"


def alerts_job() -> None:
    with run_log("alerts") as st:
        new, errors = 0, 0
        for feed in settings.sachet_feeds:
            items = sachet.fetch_rss(feed)
            with session() as conn:
                known = {r[0] for r in conn.execute("SELECT guid FROM alerts")}
            for item in items:
                if item.guid in known:
                    continue
                try:
                    xml_text = sachet.fetch_cap_xml(item.link)
                    alert = sachet.parse_cap(xml_text, item)
                except Exception as e:
                    errors += 1
                    log.warning("CAP fetch/parse failed for %s: %s", item.guid, e)
                    continue
                finally:
                    sachet.polite_pause()
                _store_alert(alert)
                known.add(item.guid)
                new += 1
        with session() as conn:
            active = conn.execute(
                "SELECT COUNT(*) FROM alerts WHERE superseded=0 AND (expires IS NULL OR expires > ?)",
                (int(time.time()),)).fetchone()[0]
            # drop long-expired alerts (keep a week for replay/eval)
            conn.execute("DELETE FROM alerts WHERE expires < ?", (int(time.time()) - 7 * 86400,))
        index.prune_expired()
        st["rows"] = new
        st["status"] = "partial" if errors else "ok"
        st["detail"] = f"{new} new, {active} active, {errors} errors"


def _store_alert(a: sachet.CapAlert) -> None:
    with session() as conn:
        conn.execute(
            """INSERT OR IGNORE INTO alerts (guid, identifier, sender, sender_name, sent, msg_type, status, event,
                 category, urgency, severity, certainty, color_level, headline, description, instruction,
                 area_desc, state, districts_json, lgd_codes_json, references_json, effective, onset, expires,
                 source_url, raw_xml, fetched_at)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (a.guid, a.identifier, a.sender, a.sender_name, a.sent, a.msg_type, a.status, a.event,
             a.category, a.urgency, a.severity, a.certainty, a.color_level, a.headline, a.description,
             a.instruction, a.area_desc, a.state, json.dumps(a.districts), json.dumps(a.lgd_codes),
             json.dumps(a.references), a.effective, a.onset, a.expires, a.source_url, a.raw_xml,
             int(time.time())))
        if a.references and a.msg_type in ("Update", "Cancel"):
            qs = ",".join("?" * len(a.references))
            conn.execute(f"UPDATE alerts SET superseded = 1 WHERE identifier IN ({qs})", a.references)
        if a.msg_type == "Cancel":
            conn.execute("UPDATE alerts SET superseded = 1 WHERE guid = ?", (a.guid,))
    if a.msg_type != "Cancel":
        text = " ".join(x for x in (a.headline, a.description, a.instruction) if x)
        index.upsert_document(
            doc_key=f"alert:{a.guid}", kind="alert", title=f"{a.event or 'Alert'}: {a.area_desc or ''}"[:300],
            text=text, state=a.state, districts=",".join(a.districts), valid_from=a.effective,
            valid_to=a.expires, source=f"{sachet.SOURCE} ({a.sender_name or a.sender})", url=a.source_url)


def knowledge_job() -> None:
    with run_log("knowledge") as st:
        st["rows"] = index.load_content_dir()


def reparse_alerts() -> int:
    """Re-run the CAP parser over stored raw XML (after parser/alias improvements)."""
    with session() as conn:
        rows = [dict(r) for r in conn.execute("SELECT guid, raw_xml, source_url, sender_name, headline FROM alerts")]
    for r in rows:
        item = sachet.RssItem(r["guid"], r["headline"] or "", r["source_url"], r["sender_name"] or "", None)
        a = sachet.parse_cap(r["raw_xml"], item)
        with session() as conn:
            conn.execute("UPDATE alerts SET districts_json=?, lgd_codes_json=?, state=? WHERE guid=?",
                         (json.dumps(a.districts), json.dumps(a.lgd_codes), a.state, a.guid))
    return len(rows)
