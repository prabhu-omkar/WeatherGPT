"""FastAPI app: chat (SSE), alerts, status. Starts the auto-indexing scheduler."""
from __future__ import annotations

import asyncio
import json
import logging
import threading
import time
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta

from apscheduler.schedulers.background import BackgroundScheduler
from fastapi import FastAPI, File, Form, Header, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field
from sse_starlette.sse import EventSourceResponse

from . import locations, maps, photos, retrieval
from .agent import agent
from .config import settings
from .db import init_db, session
from .ingest import jobs

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("weathergpt")

WORKERS = {
    "forecast": (jobs.forecast_job, lambda: settings.forecast_interval_min),
    "aqi": (jobs.aqi_job, lambda: settings.aqi_interval_min),
    "alerts": (jobs.alerts_job, lambda: settings.alerts_interval_min),
    "knowledge": (jobs.knowledge_job, lambda: 24 * 60),
}
scheduler = BackgroundScheduler(timezone="UTC", job_defaults={"coalesce": True, "max_instances": 1})


def _last_success(worker: str) -> int | None:
    with session() as conn:
        return conn.execute("SELECT MAX(finished_at) FROM ingestion_runs WHERE worker=? AND status IN ('ok','partial')",
                            (worker,)).fetchone()[0]


def _bootstrap() -> None:
    """On startup: seed master locations, then run any job whose data is stale.
    (Restarts don't re-spend the Open-Meteo quota when data is still fresh.)"""
    jobs.knowledge_job()
    added = locations.seed_master_locations()
    log.info("master locations seeded: %s new", added)
    for name in ("alerts", "forecast", "aqi"):
        fn, interval = WORKERS[name]
        last = _last_success(name)
        if last is None or time.time() - last > interval() * 60:
            fn()


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    if settings.run_scheduler:
        threading.Thread(target=_bootstrap, daemon=True, name="bootstrap").start()
        now = datetime.now(UTC)
        for name, (fn, interval) in WORKERS.items():
            # first scheduled run is one interval after the last success (or after now)
            last = _last_success(name)
            base = datetime.fromtimestamp(last, UTC) if last else now
            scheduler.add_job(fn, "interval", minutes=interval(), id=name,
                              next_run_time=max(now + timedelta(minutes=1), base + timedelta(minutes=interval())))
        scheduler.start()
    yield
    if scheduler.running:
        scheduler.shutdown(wait=False)


app = FastAPI(title="WeatherGPT API", version="0.1.0", lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=settings.cors_origins, allow_origin_regex=r"http://(localhost|127\.0\.0\.1):\d+",
                   allow_methods=["*"], allow_headers=["*"])


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=2000)
    session_id: str | None = None
    lat: float | None = Field(default=None, ge=-90, le=90)
    lon: float | None = Field(default=None, ge=-180, le=180)
    # "map" when lat/lon come from a click on the map rather than the device location
    point_source: str = Field(default="device", pattern="^(device|map)$")


@app.post("/api/chat")
async def chat(req: ChatRequest):
    async def stream():
        try:
            async for ev in agent.run_turn(req.session_id, req.message, req.lat, req.lon, req.point_source):
                yield {"event": ev["type"], "data": json.dumps(ev, ensure_ascii=False, default=str)}
        except asyncio.CancelledError:
            raise
        except Exception as e:
            log.exception("chat failed")
            yield {"event": "error", "data": json.dumps({"type": "error", "text": "Something went wrong.",
                                                         "detail": type(e).__name__})}
            yield {"event": "done", "data": json.dumps({"type": "done"})}
    return EventSourceResponse(stream())


@app.get("/api/alerts")
def alerts_for(lat: float | None = None, lon: float | None = None, location_id: int | None = None):
    if location_id is None:
        if lat is None or lon is None:
            raise HTTPException(400, "give location_id or lat & lon")
        location_id = locations.point_location(lat, lon)["id"]
    return retrieval.get_alerts(location_id)


@app.get("/api/alerts/india")
def alerts_india():
    rows = retrieval.active_alerts()
    return {
        "count": len(rows),
        "checked_at": retrieval.alerts_freshness(),
        "alerts": [{k: r[k] for k in ("guid", "event", "severity", "urgency", "certainty", "color_level", "headline",
                                       "instruction", "area_desc", "state", "sender_name", "effective", "expires",
                                       "source_url")} | {"districts": json.loads(r["districts_json"] or "[]"),
                                                         "lgd_codes": json.loads(r["lgd_codes_json"] or "[]")}
                   for r in rows],
    }


@app.get("/api/location/{location_id}/summary")
def location_summary(location_id: int):
    cur = retrieval.get_current(location_id)
    if cur.get("status") == "error":
        raise HTTPException(404, cur["error"])
    loc = locations.get_location(location_id)
    now = datetime.now().astimezone()
    fc = retrieval.get_forecast(location_id, now.isoformat(), (now + timedelta(hours=12)).isoformat())
    return {"location": loc, "current": cur, "next_12h": fc.get("hourly", []),
            "alerts": retrieval.get_alerts(location_id)}


# ---------------------------------------------------------------- Phase 2: map data

@app.get("/api/geo/districts")
def geo_districts():
    return FileResponse(maps.DISTRICTS_FILE, media_type="application/geo+json",
                        headers={"Cache-Control": "public, max-age=86400"})


@app.get("/api/map/alerts")
def map_alerts():
    return maps.alerts_for_map()


@app.get("/api/location/{location_id}/timeline")
def location_timeline(location_id: int, hours_back: int = 2, hours_ahead: int = 72):
    res = maps.timeline(location_id, max(0, min(hours_back, 24)), max(1, min(hours_ahead, 168)))
    if res.get("status") == "error":
        raise HTTPException(404, res["error"])
    return res


@app.get("/api/tips")
def tips(location_id: int | None = None, place: str = "Bengaluru"):
    if location_id is None:
        res = locations.resolve(place)
        if res.get("status") != "ok":
            raise HTTPException(404, f"unknown place {place}")
        location_id = res["location_id"]
    return maps.daily_tips(location_id)


@app.get("/api/map/points")
def map_points(t: int | None = None):
    return maps.field_points(t)


@app.get("/api/status")
def status():
    now = int(time.time())
    with session() as conn:
        workers = []
        for name, (_, interval) in WORKERS.items():
            last = conn.execute(
                "SELECT * FROM ingestion_runs WHERE worker=? ORDER BY started_at DESC LIMIT 1", (name,)).fetchone()
            last_ok = conn.execute(
                "SELECT MAX(finished_at) FROM ingestion_runs WHERE worker=? AND status IN ('ok','partial')",
                (name,)).fetchone()[0]
            age_min = (now - last_ok) / 60 if last_ok else None
            healthy = age_min is not None and age_min <= interval() * 1.5 + 5
            workers.append({
                "worker": name, "interval_min": interval(), "healthy": healthy,
                "last_status": last["status"] if last else None,
                "last_started_at": last["started_at"] if last else None,
                "last_rows": last["rows"] if last else None, "last_detail": last["detail"] if last else None,
                "last_success_at": last_ok, "age_min": round(age_min, 1) if age_min is not None else None,
            })
        counts = {t: conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
                  for t in ("locations", "forecast_hourly", "forecast_daily", "aqi_hourly", "alerts", "documents")}
        counts["master_locations"] = conn.execute("SELECT COUNT(*) FROM locations WHERE is_master=1").fetchone()[0]
        counts["active_alerts"] = len(retrieval.active_alerts())
        newest = conn.execute("SELECT MAX(run_fetched_at) FROM forecast_hourly").fetchone()[0]
        recent = [dict(r) for r in conn.execute(
            "SELECT worker, started_at, finished_at, status, rows, detail FROM ingestion_runs ORDER BY id DESC LIMIT 15")]
    return {
        "now": now,
        "llm": {"provider": "Google Gemini", "model": settings.gemini_model, "configured": bool(settings.gemini_api_key)},
        "workers": workers,
        "counts": counts,
        "forecast_data_as_of": newest,
        "recent_runs": recent,
        "attribution": ["Weather data by Open-Meteo.com (CC BY 4.0)", "Alerts: NDMA Sachet CAP feed (IMD, CWC, INCOIS, SDMAs)"],
    }


# ---------------------------------------------------------------- Phase 3: citizen photos

@app.post("/api/photos")
async def upload_photo(request: Request, file: UploadFile = File(...), consent: bool = Form(False),
                       lat: float | None = Form(None), lon: float | None = Form(None),
                       loc_source: str = Form("device"), caption: str | None = Form(None), tag: str | None = Form(None)):
    if not consent:
        raise HTTPException(400, "Please confirm consent to share this photo publicly.")
    try:
        uploader = photos.check_rate(request.client.host if request.client else "unknown")
        data = await file.read(photos.MAX_BYTES + 1)
        return await photos.process_upload(data, lat, lon, loc_source if loc_source in ("device", "pin") else "device",
                                           caption, tag, uploader)
    except photos.PhotoRejected as e:
        raise HTTPException(422, str(e))
    except (agent.genai_errors.APIError, RuntimeError) as e:
        log.error("photo vision check failed: %s", e)
        raise HTTPException(503, "Photo checking is unavailable right now. Please try again shortly.")


@app.get("/api/photos")
def photos_near(lat: float, lon: float, radius_km: float = 10, since_hours: float = 6):
    return {"photos": photos.nearby(lat, lon, min(radius_km, 50), int(min(since_hours, 24) * 3600))}


@app.get("/api/photos/map")
def photos_map():
    return {"photos": photos.all_live()}


@app.get("/api/photos/file/{name}")
def photo_file(name: str):
    path = (photos.PHOTO_DIR / name).resolve()
    if path.parent != photos.PHOTO_DIR.resolve() or not path.is_file() or path.suffix != ".jpg":
        raise HTTPException(404, "not found")
    stem = path.stem.removesuffix("_t")
    with session() as conn:
        ok = conn.execute("SELECT 1 FROM photos WHERE file=? AND status IN ('live','unverified','held')",
                          (f"{stem}.jpg",)).fetchone()
    if not ok:
        raise HTTPException(404, "not found")
    return FileResponse(path, media_type="image/jpeg", headers={"Cache-Control": "public, max-age=3600"})


@app.post("/api/photos/{photo_id}/report")
def report_photo(photo_id: int):
    return photos.report(photo_id)


def _require_admin(token: str | None) -> None:
    if not settings.admin_token or token != settings.admin_token:
        raise HTTPException(403, "admin token required")


@app.get("/api/admin/photos")
def admin_photos(x_admin_token: str | None = Header(None)):
    _require_admin(x_admin_token)
    return {"photos": photos.moderation_queue()}


@app.post("/api/admin/photos/{photo_id}/{action}")
def admin_moderate(photo_id: int, action: str, x_admin_token: str | None = Header(None)):
    _require_admin(x_admin_token)
    if action not in ("approve", "remove"):
        raise HTTPException(400, "action must be approve or remove")
    return photos.moderate(photo_id, action)


@app.post("/api/admin/run/{worker}")
def run_worker(worker: str, x_admin_token: str | None = Header(None)):
    _require_admin(x_admin_token)
    if worker not in WORKERS:
        raise HTTPException(404, f"unknown worker; one of {list(WORKERS)}")
    threading.Thread(target=WORKERS[worker][0], daemon=True).start()
    return {"started": worker}
