"""Runtime settings, read from environment / backend/.env."""
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=BACKEND_DIR / ".env", extra="ignore")

    # LLM
    gemini_api_key: str = ""
    # extra keys for rotation, comma-separated. Free-tier quota is per Google Cloud
    # *project*, so each key must come from a different project/account to help.
    gemini_api_keys: str = ""
    # three named backup slots (same rotation as GEMINI_API_KEYS)
    gemini_api_key_2: str = ""
    gemini_api_key_3: str = ""
    gemini_api_key_4: str = ""
    # gemini-3.8-flash was timing out (504) on 29 Oct 2026; 3.6 answered in ~2 s
    gemini_model: str = "gemini-3.6-flash"
    gemini_fallback_model: str = "gemini-3.5-flash-lite"
    gemini_timeout_s: int = 45
    gemini_thinking_level: str = "low"  # minimal | low | medium | high
    max_tool_rounds: int = 6

    # Storage
    db_path: Path = BACKEND_DIR / "data" / "weathergpt.db"

    # Ingestion schedule (minutes). Open-Meteo free tier is 10k calls/day; a
    # forecast request for one location with ~35 variables costs ~3.5 calls.
    forecast_interval_min: int = 180
    aqi_interval_min: int = 180
    alerts_interval_min: int = 10
    run_scheduler: bool = True
    watch_ttl_days: int = 3  # on-demand locations stay in the refresh list this long

    forecast_days: int = 8
    default_timezone: str = "Asia/Kolkata"

    # Sources
    sachet_feeds: list[str] = [
        "https://sachet.ndma.gov.in/cap_public_website/rss/rss_india.xml",
    ]
    http_user_agent: str = "WeatherGPT/0.1 (hackathon project; contact via repo)"

    cors_origins: list[str] = ["http://localhost:3000"]
    # protects /api/admin/*; empty = admin endpoints disabled
    admin_token: str = ""

    def all_gemini_keys(self) -> list[str]:
        keys = [self.gemini_api_key, self.gemini_api_key_2, self.gemini_api_key_3, self.gemini_api_key_4]
        keys += [k.strip() for k in self.gemini_api_keys.split(",")]
        return list(dict.fromkeys(k for k in keys if k))


settings = Settings()
