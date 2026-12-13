"""Agent loop with a scripted fake Gemini: tool round-trips, grounding guard
rewrite, template fallback, and the deterministic alerts/citations/map events."""
import asyncio

import pytest
from google.genai import types

from app.agent import agent

FORECAST = {
    "status": "ok",
    "location": {"id": 7, "name": "Manipal", "district": "Udupi", "state": "Karnataka", "lat": 13.35,
                 "lon": 74.78, "timezone": "Asia/Kolkata"},
    "window": {"start": "Fri 30 Oct 16:00", "end": "Fri 30 Oct 19:00"},
    "hourly": [
        {"time": "Fri 30 Oct 17:00", "temp_c": 27.6, "precip_prob_pct": 72.0, "precip_mm": 3.4,
         "rain_chance": "likely", "cloud_pct": 90, "visibility_km": 8.0, "snow_cm": 0.0,
         "wind_kmh": 12, "wind_dir_deg": 240, "weather_code": 63},
    ],
    "summary": {"temp_min_c": 27.6, "temp_max_c": 27.6, "max_precip_prob_pct": 72.0, "max_rain_chance": "likely",
                "total_precip_mm": 3.4},
    "citations": [{"id": "forecast:7:1", "label": "Open-Meteo forecast for Manipal", "source": "Open-Meteo",
                   "url": "https://open-meteo.com/", "fetched_at": 1}],
}
ALERTS = {
    "status": "ok", "count": 1,
    "alerts": [{"alert_id": "g1", "event": "Heavy Rain", "color": "orange", "area": "Udupi district of Karnataka",
                "valid_until": "Fri 30 Oct 20:00", "headline": "Heavy rain likely", "official_instruction": "Stay indoors."}],
    "citations": [{"id": "alert:g1", "label": "NDMA Sachet CAP feed: Heavy Rain", "source": "NDMA",
                   "url": "https://sachet/1", "fetched_at": 1}],
}


def _call(name, **args):
    return types.GenerateContentResponse(candidates=[types.Candidate(content=types.Content(
        role="model", parts=[types.Part(function_call=types.FunctionCall(name=name, args=args))]))])


def _text(t):
    return types.GenerateContentResponse(candidates=[types.Candidate(content=types.Content(
        role="model", parts=[types.Part(text=t)]))])


@pytest.fixture
def fake_tools(monkeypatch):
    monkeypatch.setattr(agent.locations, "resolve", lambda q: {
        "status": "ok", "location_id": 7, "name": "Manipal", "district": "Udupi", "state": "Karnataka",
        "country": "India", "lat": 13.35, "lon": 74.78, "timezone": "Asia/Kolkata", "ambiguous": False,
        "alternatives": []})
    monkeypatch.setattr(agent.retrieval, "get_alerts", lambda lid: ALERTS)
    monkeypatch.setattr(agent.retrieval, "get_forecast", lambda lid, s, e: FORECAST)
    monkeypatch.setattr(agent, "_context_note", lambda s, lat, lon, src="device": "[context: test]")


def run(monkeypatch, script):
    responses = iter(script)

    async def fake_generate(contents, config=None):
        return next(responses)

    monkeypatch.setattr(agent, "_generate", fake_generate)

    async def collect():
        return [ev async for ev in agent.run_turn(None, "Will it rain in Manipal tomorrow at 5 pm?")]
    return asyncio.run(collect())


def _answer(events):
    return "".join(e["text"] for e in events if e["type"] == "token")


SCRIPT_TOOLS = [
    _call("geocode", query="Manipal"),
    _call("parse_time", phrase="tomorrow at 5 pm", timezone="Asia/Kolkata"),
    _call("get_forecast", location_id=7, start="2026-10-30T16:00+05:30", end="2026-10-30T19:00+05:30"),
]


def test_grounded_answer_passes(monkeypatch, fake_tools):
    events = run(monkeypatch, SCRIPT_TOOLS + [_text(
        "Orange alert for heavy rain. Yes, carry an umbrella: rain is likely around 5 PM (72% chance, 3.4 mm), about 28 °C.")])
    types_seen = [e["type"] for e in events]
    assert types_seen[0] == "session" and types_seen[-1] == "done"
    grounding = next(e for e in events if e["type"] == "grounding")
    assert grounding["status"] == "passed"
    assert next(e for e in events if e["type"] == "alerts")["alerts"][0]["event"] == "Heavy Rain"
    cites = {c["id"] for c in next(e for e in events if e["type"] == "citations")["citations"]}
    assert {"forecast:7:1", "alert:g1"} <= cites
    action = next(e for e in events if e["type"] == "map_action")["action"]
    assert action["focus"]["name"] == "Manipal"
    assert "rain" in action["effects"] and action["effect_inputs"]["precip_mm_h"] == 3.4
    assert "alerts" in action["layers"]


def test_hallucinated_draft_is_rewritten(monkeypatch, fake_tools):
    events = run(monkeypatch, SCRIPT_TOOLS + [
        _text("It will be 34 °C with a 95% chance of rain."),        # rejected
        _text("Rain is likely around 5 PM (72% chance), about 28 °C."),  # accepted
    ])
    grounding = next(e for e in events if e["type"] == "grounding")
    assert grounding["status"] == "passed_after_rewrite"
    assert "95%" not in _answer(events)


def test_twice_hallucinated_falls_back_to_template(monkeypatch, fake_tools):
    events = run(monkeypatch, SCRIPT_TOOLS + [_text("It will be 34 °C."), _text("Still 34 °C.")])
    grounding = next(e for e in events if e["type"] == "grounding")
    assert grounding["status"] == "fallback_template"
    ans = _answer(events)
    assert "34" not in ans and "72.0%" in ans and "Stay indoors." in ans


def test_key_rotation_on_429(monkeypatch):
    from google.genai import errors as genai_errors

    monkeypatch.setattr(agent.settings, "gemini_api_key", "key-a")
    monkeypatch.setattr(agent.settings, "gemini_api_keys", "key-b")
    agent._cooldown.clear()
    used = []

    class FakeModels:
        def __init__(self, key):
            self.key = key

        async def generate_content(self, model, contents, config):
            used.append((self.key, model))
            if self.key == "key-a":
                raise genai_errors.ClientError(429, {"error": {"code": 429, "message": "quota", "status": "RESOURCE_EXHAUSTED"}})
            return _text("ok")

    class FakeClient:
        def __init__(self, key):
            self.aio = type("A", (), {"models": FakeModels(key)})()

    monkeypatch.setattr(agent, "_get_client", FakeClient)
    resp = asyncio.run(agent._generate([]))
    assert resp.candidates[0].content.parts[0].text == "ok"
    assert used == [("key-a", agent.settings.gemini_model), ("key-b", agent.settings.gemini_model)]
    assert agent._cooldown[(0, agent.settings.gemini_model)] > 0
    agent._cooldown.clear()
