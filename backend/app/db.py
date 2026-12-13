"""SQLite knowledge base: numeric time-series, alerts, text index (FTS5), run log.

All timestamps are stored as UTC unix seconds (INTEGER). Conversion to local
time happens only when results are handed to the LLM / UI.
"""
import sqlite3
from contextlib import contextmanager
from typing import Iterator

from .config import settings

SCHEMA = """
CREATE TABLE IF NOT EXISTS locations (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    name        TEXT NOT NULL,
    district    TEXT,
    state       TEXT,
    country     TEXT,
    country_code TEXT,
    lat         REAL NOT NULL,
    lon         REAL NOT NULL,
    timezone    TEXT NOT NULL,
    elevation   REAL,
    population  INTEGER,
    geonames_id INTEGER UNIQUE,
    is_master   INTEGER NOT NULL DEFAULT 0,
    last_requested_at INTEGER,
    UNIQUE(name, lat, lon)
);

CREATE TABLE IF NOT EXISTS forecast_hourly (
    location_id   INTEGER NOT NULL,
    valid_time    INTEGER NOT NULL,
    run_fetched_at INTEGER NOT NULL,
    temp_c REAL, feels_c REAL, rh REAL,
    precip_mm REAL, precip_prob REAL, rain_mm REAL, snow_cm REAL,
    cloud_pct REAL, visibility_m REAL,
    wind_kmh REAL, wind_dir REAL, gust_kmh REAL,
    uv REAL, weather_code INTEGER, is_day INTEGER,
    is_past INTEGER NOT NULL DEFAULT 0,
    source TEXT NOT NULL,
    PRIMARY KEY (location_id, valid_time)
);

CREATE TABLE IF NOT EXISTS forecast_daily (
    location_id INTEGER NOT NULL,
    date        TEXT NOT NULL,          -- local date YYYY-MM-DD
    run_fetched_at INTEGER NOT NULL,
    tmin REAL, tmax REAL, precip_sum REAL, precip_prob_max REAL,
    precip_hours REAL, wind_max_kmh REAL, gust_max_kmh REAL, uv_max REAL,
    sunrise INTEGER, sunset INTEGER, weather_code INTEGER,
    source TEXT NOT NULL,
    PRIMARY KEY (location_id, date)
);

CREATE TABLE IF NOT EXISTS current_conditions (
    location_id INTEGER PRIMARY KEY,
    obs_time INTEGER NOT NULL,
    fetched_at INTEGER NOT NULL,
    temp_c REAL, feels_c REAL, rh REAL, precip_mm REAL, cloud_pct REAL,
    wind_kmh REAL, wind_dir REAL, gust_kmh REAL, weather_code INTEGER, is_day INTEGER,
    source TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS aqi_hourly (
    location_id INTEGER NOT NULL,
    valid_time  INTEGER NOT NULL,
    fetched_at  INTEGER NOT NULL,
    us_aqi REAL, pm25 REAL, pm10 REAL,
    source TEXT NOT NULL,
    PRIMARY KEY (location_id, valid_time)
);

CREATE TABLE IF NOT EXISTS alerts (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    guid        TEXT UNIQUE NOT NULL,      -- Sachet RSS guid
    identifier  TEXT,                      -- CAP identifier
    sender      TEXT, sender_name TEXT,
    sent        INTEGER, msg_type TEXT, status TEXT,
    event       TEXT, category TEXT,
    urgency     TEXT, severity TEXT, certainty TEXT, color_level TEXT,
    headline    TEXT, description TEXT, instruction TEXT,
    area_desc   TEXT, state TEXT,
    districts_json TEXT,                   -- ["cachar", ...] normalised names
    lgd_codes_json TEXT,
    references_json TEXT,
    effective   INTEGER, onset INTEGER, expires INTEGER,
    superseded  INTEGER NOT NULL DEFAULT 0,
    source_url  TEXT, raw_xml TEXT,
    fetched_at  INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS alerts_expires ON alerts(expires);

-- Text knowledge (glossary, alert guidance, alert texts, later bulletins/lessons/photos)
CREATE TABLE IF NOT EXISTS documents (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    doc_key   TEXT UNIQUE NOT NULL,
    kind      TEXT NOT NULL,              -- glossary | guidance | alert | bulletin | lesson | photo
    title     TEXT NOT NULL,
    text      TEXT NOT NULL,
    state     TEXT, districts TEXT,
    valid_from INTEGER, valid_to INTEGER,
    source    TEXT NOT NULL, url TEXT,
    updated_at INTEGER NOT NULL
);
CREATE VIRTUAL TABLE IF NOT EXISTS documents_fts USING fts5(
    title, text, kind UNINDEXED, content='documents', content_rowid='id',
    tokenize='porter unicode61'
);
CREATE TRIGGER IF NOT EXISTS documents_ai AFTER INSERT ON documents BEGIN
    INSERT INTO documents_fts(rowid, title, text, kind) VALUES (new.id, new.title, new.text, new.kind);
END;
CREATE TRIGGER IF NOT EXISTS documents_ad AFTER DELETE ON documents BEGIN
    INSERT INTO documents_fts(documents_fts, rowid, title, text, kind) VALUES ('delete', old.id, old.title, old.text, old.kind);
END;
CREATE TRIGGER IF NOT EXISTS documents_au AFTER UPDATE ON documents BEGIN
    INSERT INTO documents_fts(documents_fts, rowid, title, text, kind) VALUES ('delete', old.id, old.title, old.text, old.kind);
    INSERT INTO documents_fts(rowid, title, text, kind) VALUES (new.id, new.title, new.text, new.kind);
END;

-- Citizen photos (Phase 3). Exact coordinates are private; only *_pub is ever served.
CREATE TABLE IF NOT EXISTS photos (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    uploaded_at INTEGER NOT NULL,
    taken_at    INTEGER NOT NULL,
    time_source TEXT NOT NULL,             -- exif | upload
    lat_exact REAL NOT NULL, lon_exact REAL NOT NULL,
    lat_pub   REAL NOT NULL, lon_pub   REAL NOT NULL,
    loc_source  TEXT NOT NULL,             -- exif | device | pin
    location_id INTEGER, place_name TEXT,
    caption TEXT, user_tag TEXT,
    labels_json TEXT,                      -- vision result
    trust REAL, trust_reasons TEXT,
    status TEXT NOT NULL,                  -- live | unverified | held | rejected | removed
    reject_reason TEXT,
    file TEXT, thumb TEXT,
    reports INTEGER NOT NULL DEFAULT 0,
    uploader TEXT,                         -- hashed IP, for rate limits only
    demo INTEGER NOT NULL DEFAULT 0,       -- 1 = sample photo seeded for demos (shown as "Sample")
    credit TEXT                            -- author/licence for sample photos
);
CREATE INDEX IF NOT EXISTS photos_geo ON photos(status, taken_at, lat_pub, lon_pub);

CREATE TABLE IF NOT EXISTS ingestion_runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    worker TEXT NOT NULL,
    started_at INTEGER NOT NULL,
    finished_at INTEGER,
    status TEXT NOT NULL,                 -- running | ok | partial | error
    rows INTEGER DEFAULT 0,
    detail TEXT
);
CREATE INDEX IF NOT EXISTS runs_worker ON ingestion_runs(worker, started_at);
"""


def connect() -> sqlite3.Connection:
    settings.db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(settings.db_path, timeout=30, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA busy_timeout=30000")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


@contextmanager
def session() -> Iterator[sqlite3.Connection]:
    conn = connect()
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db() -> None:
    with session() as conn:
        conn.executescript(SCHEMA)
        cols = {r[1] for r in conn.execute("PRAGMA table_info(photos)")}
        for col, ddl in (("demo", "INTEGER NOT NULL DEFAULT 0"), ("credit", "TEXT")):
            if col not in cols:  # migrate databases created before these columns existed
                conn.execute(f"ALTER TABLE photos ADD COLUMN {col} {ddl}")
