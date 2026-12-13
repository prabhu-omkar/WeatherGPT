"""Open-Meteo clients: forecast (+current, +past 24 h), air quality, geocoding.

Weather data by Open-Meteo.com, licensed CC BY 4.0. Non-commercial free tier.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import httpx

from ..config import settings

FORECAST_URL = "https://api.open-meteo.com/v1/forecast"
AQI_URL = "https://air-quality-api.open-meteo.com/v1/air-quality"
GEOCODE_URL = "https://geocoding-api.open-meteo.com/v1/search"

SOURCE_FORECAST = "Open-Meteo Forecast API (best_match models)"
SOURCE_AQI = "Open-Meteo Air Quality API (CAMS)"
ATTRIBUTION = "Weather data by Open-Meteo.com (CC BY 4.0)"

HOURLY_VARS = [
    "temperature_2m", "apparent_temperature", "relative_humidity_2m",
    "precipitation", "precipitation_probability", "rain", "snowfall",
    "cloud_cover", "visibility", "wind_speed_10m", "wind_direction_10m",
    "wind_gusts_10m", "uv_index", "weather_code", "is_day",
]
DAILY_VARS = [
    "weather_code", "temperature_2m_max", "temperature_2m_min", "precipitation_sum",
    "precipitation_probability_max", "precipitation_hours", "wind_speed_10m_max",
    "wind_gusts_10m_max", "uv_index_max", "sunrise", "sunset",
]
CURRENT_VARS = [
    "temperature_2m", "apparent_temperature", "relative_humidity_2m", "precipitation",
    "cloud_cover", "wind_speed_10m", "wind_direction_10m", "wind_gusts_10m",
    "weather_code", "is_day",
]
AQI_HOURLY_VARS = ["us_aqi", "pm2_5", "pm10"]

# Multi-location requests: keep URLs reasonably short.
BATCH_SIZE = 20


@dataclass
class Point:
    lat: float
    lon: float
    timezone: str


def _client() -> httpx.Client:
    return httpx.Client(timeout=40, headers={"User-Agent": settings.http_user_agent})


def _as_list(data: Any) -> list[dict]:
    return data if isinstance(data, list) else [data]


def _join(points: list[Point], attr: str) -> str:
    return ",".join(str(round(getattr(p, attr), 4)) for p in points)


def fetch_forecast(points: list[Point]) -> list[dict]:
    """One response dict per point (same order). Times are unix seconds (UTC).

    `timezone` is set per point so that `daily` buckets follow local days.
    """
    params = {
        "latitude": _join(points, "lat"),
        "longitude": _join(points, "lon"),
        "hourly": ",".join(HOURLY_VARS),
        "daily": ",".join(DAILY_VARS),
        "current": ",".join(CURRENT_VARS),
        "past_days": 1,
        "forecast_days": settings.forecast_days,
        "timezone": ",".join(p.timezone for p in points),
        "timeformat": "unixtime",
        "wind_speed_unit": "kmh",
    }
    with _client() as c:
        r = c.get(FORECAST_URL, params=params)
        r.raise_for_status()
        return _as_list(r.json())


def fetch_aqi(points: list[Point]) -> list[dict]:
    params = {
        "latitude": _join(points, "lat"),
        "longitude": _join(points, "lon"),
        "hourly": ",".join(AQI_HOURLY_VARS),
        "past_days": 1,
        "forecast_days": 4,
        "timezone": ",".join(p.timezone for p in points),
        "timeformat": "unixtime",
    }
    with _client() as c:
        r = c.get(AQI_URL, params=params)
        r.raise_for_status()
        return _as_list(r.json())


def geocode(name: str, count: int = 8, country_code: str | None = None) -> list[dict]:
    params: dict[str, Any] = {"name": name, "count": count, "language": "en", "format": "json"}
    if country_code:
        params["countryCode"] = country_code
    with _client() as c:
        r = c.get(GEOCODE_URL, params=params)
        r.raise_for_status()
        return r.json().get("results", []) or []
