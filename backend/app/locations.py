"""Location master table + resolution of free-text places to locations."""
from __future__ import annotations

import json
import logging
import math
import sqlite3
import time

from .config import BACKEND_DIR
from .db import session
from .geo_names import normalise_place, normalise_state
from .sources import openmeteo

log = logging.getLogger(__name__)

MASTER_FILE = BACKEND_DIR / "data" / "master_locations.json"


# Common names the geocoder doesn't know -> a query it resolves well.
QUERY_ALIASES = {
    "coorg": "Madikeri", "kodagu": "Madikeri", "mangalore": "Mangaluru", "bangalore": "Bengaluru",
    "bombay": "Mumbai", "calcutta": "Kolkata", "madras": "Chennai", "mysore": "Mysuru",
    "trivandrum": "Thiruvananthapuram", "cochin": "Kochi", "calicut": "Kozhikode", "pondicherry": "Puducherry",
    "gurgaon": "Gurugram", "delhi": "New Delhi", "ooty": "Ooty", "udhagamandalam": "Ooty",
    "panjim": "Panaji", "sohra": "Cherrapunji", "hubli": "Hubballi", "belgaum": "Belagavi",
    "gulbarga": "Kalaburagi", "shimoga": "Shivamogga", "vizag": "Visakhapatnam", "baroda": "Vadodara",
    "poona": "Pune", "allahabad": "Prayagraj", "benares": "Varanasi", "banaras": "Varanasi",
    "dharamsala": "Dharamshala", "kanniyakumari": "Kanyakumari",
}


def _row_to_dict(row: sqlite3.Row) -> dict:
    return {k: row[k] for k in row.keys()}


def upsert_from_geocode(conn: sqlite3.Connection, g: dict, is_master: bool = False,
                        display_name: str | None = None) -> int:
    gid = g.get("id")
    existing = conn.execute("SELECT id, is_master FROM locations WHERE geonames_id = ?", (gid,)).fetchone() if gid else None
    if existing:
        if is_master and not existing["is_master"]:
            conn.execute("UPDATE locations SET is_master = 1 WHERE id = ?", (existing["id"],))
        return existing["id"]
    cur = conn.execute(
        """INSERT INTO locations (name, district, state, country, country_code, lat, lon, timezone,
                                  elevation, population, geonames_id, is_master)
           VALUES (?,?,?,?,?,?,?,?,?,?,?,?)
           ON CONFLICT(name, lat, lon) DO UPDATE SET is_master = MAX(is_master, excluded.is_master)
           RETURNING id""",
        (display_name or g["name"], g.get("admin2"), g.get("admin1"), g.get("country"), g.get("country_code"),
         g["latitude"], g["longitude"], g.get("timezone") or "UTC", g.get("elevation"),
         g.get("population"), gid, int(is_master)),
    )
    return cur.fetchone()[0]


def seed_master_locations() -> int:
    """Geocode the master city list once (cached in DB)."""
    entries = json.loads(MASTER_FILE.read_text(encoding="utf-8"))
    added = 0
    with session() as conn:
        have = {(normalise_place(r["name"]), normalise_state(r["state"]))
                for r in conn.execute("SELECT name, state FROM locations WHERE is_master = 1")}
    for entry in entries:
        name, state = entry[0], entry[1]
        query = entry[2] if len(entry) > 2 else name  # geocoder-friendly spelling
        if (normalise_place(name), normalise_state(state)) in have:
            continue
        try:
            results = openmeteo.geocode(query, count=10, country_code="IN")
        except Exception as e:  # network hiccup: try next time
            log.warning("geocode failed for %s: %s", name, e)
            continue
        match = next((r for r in results if normalise_state(r.get("admin1")) == normalise_state(state)), None)
        if not match:
            log.warning("no geocode match for %s, %s", name, state)
            continue
        with session() as conn:
            upsert_from_geocode(conn, match, is_master=True, display_name=name)
        added += 1
        time.sleep(0.1)
    return added


def get_location(location_id: int) -> dict | None:
    with session() as conn:
        row = conn.execute("SELECT * FROM locations WHERE id = ?", (location_id,)).fetchone()
    return _row_to_dict(row) if row else None


def touch(location_id: int) -> None:
    with session() as conn:
        conn.execute("UPDATE locations SET last_requested_at = ? WHERE id = ?", (int(time.time()), location_id))


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def nearest_location(lat: float, lon: float) -> tuple[dict, float] | None:
    with session() as conn:
        rows = conn.execute("SELECT * FROM locations").fetchall()
    best = min(((r, haversine_km(lat, lon, r["lat"], r["lon"])) for r in rows), key=lambda x: x[1], default=None)
    return (_row_to_dict(best[0]), best[1]) if best else None


def point_location(lat: float, lon: float, label: str = "Your location") -> dict:
    """A location for raw coordinates ("my location"). District/state are borrowed
    from the nearest known place so alert matching still works (flagged approximate)."""
    near = nearest_location(lat, lon)
    district = state = country = None
    tz = "Asia/Kolkata"
    near_name = None
    if near and near[1] <= 40:
        loc, _ = near
        district, state, country, tz, near_name = loc["district"], loc["state"], loc["country"], loc["timezone"], loc["name"]
    name = f"{label} (near {near_name})" if near_name else label
    with session() as conn:
        cur = conn.execute(
            """INSERT INTO locations (name, district, state, country, lat, lon, timezone, is_master)
               VALUES (?,?,?,?,?,?,?,0)
               ON CONFLICT(name, lat, lon) DO UPDATE SET name = excluded.name RETURNING id""",
            (name, district, state, country, round(lat, 3), round(lon, 3), tz),
        )
        lid = cur.fetchone()[0]
    return get_location(lid)  # type: ignore[return-value]


def _summarise(g: dict) -> dict:
    return {
        "name": g["name"], "district": g.get("admin2"), "state": g.get("admin1"),
        "country": g.get("country"), "lat": g["latitude"], "lon": g["longitude"],
        "population": g.get("population"),
    }


def resolve(query: str) -> dict:
    """Free text -> best location + alternatives. India-first bias.

    "Indiranagar, Bengaluru" -> search "Indiranagar", prefer results whose admin
    names contain "Bengaluru".
    """
    parts = [p.strip() for p in query.split(",") if p.strip()]
    if not parts:
        return {"status": "not_found", "query": query}
    name, context = parts[0], [normalise_place(p) for p in parts[1:]]

    local = _local_match(name, context)
    if local:
        touch(local["id"])
        return _resolved(local, ambiguous=False, alternatives=[])

    query_name = QUERY_ALIASES.get(normalise_place(name, use_aliases=False), name)
    if query_name != name:
        local = _local_match(query_name, context)
        if local:
            touch(local["id"])
            return _resolved(local, ambiguous=False, alternatives=[])
    try:
        merged: dict = {}
        for cc in ("IN", None):  # India-specific search + world search, merged
            for r in openmeteo.geocode(query_name, count=10, country_code=cc):
                merged[r.get("id") or (r["latitude"], r["longitude"])] = r
    except Exception as e:
        return {"status": "error", "query": query, "error": f"geocoder unavailable: {e}"}
    results = list(merged.values())
    if not results:
        return {"status": "not_found", "query": query}
    target = normalise_place(query_name)

    def weight(r: dict) -> float:
        # India-first: an Indian place counts as if 20x more populous
        return (r.get("population") or 0) * (20 if r.get("country_code") == "IN" else 1)

    def score(r: dict) -> tuple:
        return (_context_score(r, context), normalise_place(r["name"]) == target, weight(r))

    ranked = sorted(results, key=score, reverse=True)
    best = ranked[0]
    with session() as conn:
        lid = upsert_from_geocode(conn, best)
    touch(lid)
    loc = get_location(lid)
    assert loc is not None
    alternatives = [_summarise(r) for r in ranked[1:4]
                    if (r.get("admin1"), r.get("country")) != (best.get("admin1"), best.get("country"))]
    # e.g. "Salem" (Tamil Nadu vs Oregon): flag unless the top hit clearly dominates
    exact_others = [r for r in ranked[1:] if normalise_place(r["name"]) == target
                    and (r.get("admin1"), r.get("country")) != (best.get("admin1"), best.get("country"))]
    runner_up = max((weight(r) for r in exact_others), default=0)
    ambiguous = bool(exact_others) and not context and weight(best) < 5 * max(runner_up, 1)
    return _resolved(loc, ambiguous=ambiguous, alternatives=alternatives)


def _resolved(loc: dict, ambiguous: bool, alternatives: list[dict]) -> dict:
    return {
        "status": "ok",
        "location_id": loc["id"],
        "name": loc["name"], "district": loc["district"], "state": loc["state"],
        "country": loc["country"], "lat": loc["lat"], "lon": loc["lon"],
        "timezone": loc["timezone"], "elevation_m": loc["elevation"],
        "ambiguous": ambiguous,
        "alternatives": alternatives,
        "source": "Open-Meteo Geocoding API (GeoNames)",
    }


def _local_match(name: str, context: list[str]) -> dict | None:
    """Master cities win for exact (normalised) names: the geocoder's free-text
    ranking sometimes prefers villages elsewhere ("Panaji" -> Gujarat)."""
    target = normalise_place(name)
    with session() as conn:
        rows = [_row_to_dict(r) for r in conn.execute("SELECT * FROM locations WHERE is_master = 1")]
    hits = [r for r in rows if normalise_place(r["name"]) == target]
    if context:
        hits = [r for r in hits if any(c in normalise_place(f"{r['district']} {r['state']} {r['country']}")
                                       for c in context)]
    return hits[0] if len(hits) == 1 else None


def _context_score(r: dict, context: list[str]) -> int:
    if not context:
        return 0
    hay = " ".join(normalise_place(r.get(k)) for k in ("admin1", "admin2", "admin3", "admin4", "country"))
    return sum(1 for c in context if c and c in hay)
