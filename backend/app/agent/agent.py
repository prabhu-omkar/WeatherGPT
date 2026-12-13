"""Conversational agent: Gemini with function calling over our retrieval tools.

One user turn:
  1. tool loop (manual function calling; Gemini never sees data except via tools)
  2. grounding guard on the draft -> one rewrite with feedback -> template fallback
  3. emit events: status*, location, alerts, answer chunks, citations, map_action, done

Citations, alerts and the map action are assembled here from tool results, so
they can't be hallucinated by the model.
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any, AsyncIterator
from zoneinfo import ZoneInfo

import httpx
from google import genai
from google.genai import errors as genai_errors
from google.genai import types

from .. import locations, photos, retrieval
from ..config import settings
from ..timeparse import parse_time
from ..weather_terms import FOG_CODES, SNOW_CODES, THUNDER_CODES
from . import guard
from .prompt import SYSTEM_PROMPT, TOOL_DECLARATIONS

log = logging.getLogger(__name__)

MAX_HISTORY_CONTENTS = 40
STATUS_TEXT = {
    "geocode": "Finding {query}…",
    "parse_time": "Working out the time window…",
    "get_forecast": "Reading the forecast…",
    "get_current": "Checking current conditions…",
    "get_alerts": "Checking official alerts…",
    "get_aqi": "Checking air quality…",
    "search_knowledge": "Searching the knowledge base…",
    "get_photos": "Looking for recent photos from people there…",
}
PROB_SCALE_TEXT = "scale 20 40 60 80"  # numbers from the system prompt's wording scale


@dataclass
class TurnState:
    evidence: guard.Evidence = field(default_factory=guard.Evidence)
    citations: dict[str, dict] = field(default_factory=dict)
    alerts: dict[str, dict] = field(default_factory=dict)
    locations: dict[int, dict] = field(default_factory=dict)
    forecasts: list[dict] = field(default_factory=list)
    windows: list[dict] = field(default_factory=list)
    tool_log: list[dict] = field(default_factory=list)
    photos: dict[int, dict] = field(default_factory=dict)


@dataclass
class Session:
    id: str
    history: list[types.Content] = field(default_factory=list)
    last_location_id: int | None = None
    updated_at: float = field(default_factory=time.time)


_sessions: dict[str, Session] = {}
_clients: dict[str, genai.Client] = {}


def _get_client(key: str) -> genai.Client:
    if key not in _clients:
        _clients[key] = genai.Client(api_key=key, http_options=types.HttpOptions(timeout=settings.gemini_timeout_s * 1000))
    return _clients[key]


def get_session(session_id: str | None) -> Session:
    if session_id and session_id in _sessions:
        s = _sessions[session_id]
    else:
        s = Session(id=session_id or uuid.uuid4().hex)
        _sessions[s.id] = s
    s.updated_at = time.time()
    # drop idle sessions after 6 h
    for sid in [k for k, v in _sessions.items() if time.time() - v.updated_at > 6 * 3600]:
        _sessions.pop(sid, None)
    return s


# ---------------------------------------------------------------- tools

def _run_tool(name: str, args: dict, turn: TurnState) -> dict:
    try:
        if name == "geocode":
            res = locations.resolve(str(args.get("query", "")))
            if res.get("status") == "ok":
                alerts = retrieval.get_alerts(res["location_id"])
                res["active_alerts"] = alerts
                _collect_alerts(alerts, turn)
                turn.locations[res["location_id"]] = res
        elif name == "parse_time":
            res = parse_time(str(args.get("phrase", "")), args.get("timezone") or settings.default_timezone)
            turn.windows.append(res)
        elif name == "get_forecast":
            res = retrieval.get_forecast(int(args["location_id"]), str(args["start"]), str(args["end"]))
            if res.get("status") == "ok":
                turn.forecasts.append(res)
        elif name == "get_current":
            res = retrieval.get_current(int(args["location_id"]))
        elif name == "get_alerts":
            res = retrieval.get_alerts(int(args["location_id"]))
            _collect_alerts(res, turn)
        elif name == "get_aqi":
            res = retrieval.get_aqi(int(args["location_id"]), str(args["start"]), str(args["end"]))
        elif name == "get_photos":
            loc = locations.get_location(int(args["location_id"]))
            if not loc:
                res = {"status": "error", "error": "unknown location_id; call geocode first"}
            else:
                found = photos.nearby(loc["lat"], loc["lon"], float(args.get("radius_km") or 10))
                for ph in found:
                    turn.photos[ph["id"]] = ph
                res = {"status": "ok" if found else "no_data", "location": loc["name"], "count": len(found),
                       "photos": [{k: ph[k] for k in ("minutes_ago", "status", "condition", "intensity", "hazards",
                                                       "description", "place", "sample")} for ph in found],
                       "citations": [{"id": "photos:" + ",".join(str(p["id"]) for p in found),
                                      "label": (f"{len(found)} sample photo(s) near {loc['name']} (demo, Wikimedia Commons)"
                                                if all(p.get("sample") for p in found) else
                                                f"{len(found)} citizen photo(s) near {loc['name']}, last 6 h (moderated)"),
                                      "source": "WeatherGPT citizen reports", "url": None, "fetched_at": None}] if found else []}
        elif name == "search_knowledge":
            res = retrieval.search_knowledge(str(args.get("query", "")), args.get("state"))
        else:
            res = {"status": "error", "error": f"unknown tool {name}"}
    except (KeyError, ValueError, TypeError) as e:
        res = {"status": "error", "error": f"bad arguments for {name}: {e}"}
    except Exception as e:  # tool failures are reported to the model, not raised
        log.exception("tool %s failed", name)
        res = {"status": "error", "error": f"{name} failed: {type(e).__name__}"}

    turn.evidence.add_tool_result(name, res)
    for c in _iter_citations(res):
        turn.citations[c["id"]] = c
    turn.tool_log.append({"tool": name, "args": args, "status": res.get("status")})
    return res


def _iter_citations(res: Any):
    if isinstance(res, dict):
        for c in res.get("citations", []) or []:
            yield c
        for v in res.values():
            if isinstance(v, dict):
                yield from _iter_citations(v)


def _collect_alerts(res: dict, turn: TurnState) -> None:
    if res.get("status") != "ok":
        return
    for a in res.get("alerts", []):
        turn.alerts[a["alert_id"]] = a


# ---------------------------------------------------------------- model calls

def _config() -> types.GenerateContentConfig:
    return types.GenerateContentConfig(
        system_instruction=SYSTEM_PROMPT,
        tools=[types.Tool(function_declarations=[types.FunctionDeclaration(**d) for d in TOOL_DECLARATIONS])],
        automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
        thinking_config=types.ThinkingConfig(thinking_level=settings.gemini_thinking_level),
    )


_cooldown: dict[tuple[int, str], float] = {}  # (key index, model) -> retry after


def _retry_delay(e: genai_errors.APIError) -> float:
    m = re.search(r"retryDelay'?:\s*'?(\d+(?:\.\d+)?)s", str(e))
    return float(m.group(1)) if m else 20.0


async def _generate(contents: list, config: types.GenerateContentConfig | None = None) -> types.GenerateContentResponse:
    """Rotate over every (model, API key) pair: primary model on all keys first,
    then the fallback model on all keys.

    * 429 (free tier ~5 requests/min per model per project): cool that pair for Google's retryDelay.
    * 5xx / timeout: cool that model on every key for 5 minutes (outage, not quota).
    If every pair is cooling down, wait for the soonest one (capped) and try again.
    """
    keys = settings.all_gemini_keys()
    if not keys:
        raise RuntimeError("GEMINI_API_KEY is not set (backend/.env)")
    models = [settings.gemini_model]
    if settings.gemini_fallback_model and settings.gemini_fallback_model != settings.gemini_model:
        models.append(settings.gemini_fallback_model)
    pairs = [(ki, m) for m in models for ki in range(len(keys))]
    last_err: Exception | None = None
    for _ in range(3):
        for ki, model in pairs:
            if _cooldown.get((ki, model), 0) > time.time():
                continue
            try:
                return await _get_client(keys[ki]).aio.models.generate_content(
                    model=model, contents=contents, config=config or _config())
            except genai_errors.ClientError as e:
                if e.code != 429:
                    raise
                log.warning("key #%d / %s rate-limited", ki + 1, model)
                _cooldown[(ki, model)] = time.time() + _retry_delay(e)
                last_err = e
            except (genai_errors.ServerError, httpx.TimeoutException) as e:
                log.warning("%s failed (%s)", model, str(e)[:120])
                for k in range(len(keys)):
                    _cooldown[(k, model)] = time.time() + 300
                last_err = e
        wait = min(_cooldown.get(p, 0) for p in pairs) - time.time()
        await asyncio.sleep(min(max(wait, 1.0), 40.0))
    raise last_err or RuntimeError("no Gemini model available")


def _context_note(s: Session, user_lat: float | None, user_lon: float | None, point_source: str = "device") -> str:
    tz = ZoneInfo(settings.default_timezone)
    now = datetime.now(tz)
    note = f"[context: now {now.strftime('%A %d %B %Y, %I:%M %p')} IST (Asia/Kolkata)"
    if user_lat is not None and user_lon is not None:
        if point_source == "map":
            loc = locations.point_location(user_lat, user_lon, label="Map point")
            note += (f"; the user clicked a point on the map: location_id {loc['id']} '{loc['name']}', district "
                     f"{loc['district'] or 'unknown'}, timezone {loc['timezone']}. Answer about this point.")
        else:
            loc = locations.point_location(user_lat, user_lon)
            note += (f"; user's device location: location_id {loc['id']} '{loc['name']}', district "
                     f"{loc['district'] or 'unknown'}, timezone {loc['timezone']}. Use it for 'here' / 'my location'.")
        note += " Call get_alerts for it (it was not geocoded)."
    elif s.last_location_id:
        last = locations.get_location(s.last_location_id)
        if last:
            note += f"; last place discussed: {last['name']} (location_id {last['id']})"
    return note + "]"


async def run_turn(session_id: str | None, message: str, user_lat: float | None = None,
                   user_lon: float | None = None, point_source: str = "device") -> AsyncIterator[dict]:
    s = get_session(session_id)
    yield {"type": "session", "session_id": s.id}
    turn = TurnState()
    turn.evidence.add_text(message)
    turn.evidence.add_text(PROB_SCALE_TEXT)

    note = await asyncio.to_thread(_context_note, s, user_lat, user_lon, point_source)
    base_len = len(s.history)
    contents = list(s.history) + [types.Content(role="user", parts=[types.Part(text=f"{note}\n{message}")])]

    try:
        draft = None
        async for ev in _tool_loop(contents, turn):
            if ev["type"] == "_final":
                draft, contents = ev["text"], ev["contents"]
            else:
                yield ev

        verdict = guard.check(draft or "", turn.evidence)
        if not verdict.ok:
            log.info("guard rejected draft: %s", verdict.unsupported)
            first_rejection = verdict.unsupported
            yield {"type": "status", "text": "Double-checking the numbers against the data…"}
            retry = contents + [types.Content(role="user", parts=[types.Part(
                text=f"[grounding check] {verdict.feedback()}")])]
            async for ev in _tool_loop(retry, turn):
                if ev["type"] == "_final":
                    draft2, contents2 = ev["text"], ev["contents"]
                else:
                    yield ev
            verdict2 = guard.check(draft2 or "", turn.evidence)
            if verdict2.ok and draft2:
                # keep history clean: drop the rejected draft and the feedback message
                draft = draft2
                contents = contents[:-1] + [contents2[-1]]
                grounding = {"status": "passed_after_rewrite", "checked": verdict2.checked,
                             "rejected_first": first_rejection}
            else:
                draft = template_answer(turn)
                contents = contents[:-1] + [types.Content(role="model", parts=[types.Part(text=draft)])]
                grounding = {"status": "fallback_template", "unsupported": verdict2.unsupported,
                             "rejected_first": first_rejection}
        else:
            grounding = {"status": "passed", "checked": verdict.checked}
    except (genai_errors.APIError, httpx.TimeoutException, RuntimeError) as e:
        log.error("LLM error: %s", e)
        draft = template_answer(turn) if turn.forecasts or turn.alerts else None
        grounding = {"status": "llm_unavailable"}
        # don't leave a dangling user turn (or half a tool exchange) in history
        contents = s.history[:base_len]
        if draft:
            contents = contents + [types.Content(role="user", parts=[types.Part(text=message)]),
                                   types.Content(role="model", parts=[types.Part(text=draft)])]
        else:
            yield {"type": "error", "text": "The language model is unavailable right now. Please try again shortly.",
                   "detail": str(e)[:300]}
            yield {"type": "done"}
            return

    s.history = contents[-MAX_HISTORY_CONTENTS:]
    if turn.locations:
        s.last_location_id = list(turn.locations)[-1]

    for loc in turn.locations.values():
        yield {"type": "location", "location": {k: loc.get(k) for k in (
            "location_id", "name", "district", "state", "country", "lat", "lon", "timezone", "ambiguous")},
            "alternatives": loc.get("alternatives", [])}
    if turn.alerts:
        yield {"type": "alerts", "alerts": list(turn.alerts.values())}
    if turn.photos:
        yield {"type": "photos", "photos": list(turn.photos.values())}
    for chunk in _chunks(draft or ""):
        yield {"type": "token", "text": chunk}
        await asyncio.sleep(0.012)
    yield {"type": "citations", "citations": list(turn.citations.values())}
    if (action := map_action(turn)) is not None:
        yield {"type": "map_action", "action": action}
    yield {"type": "grounding", **grounding, "tools": turn.tool_log}
    yield {"type": "done"}


async def _tool_loop(contents: list[types.Content], turn: TurnState) -> AsyncIterator[dict]:
    contents = list(contents)
    for _ in range(settings.max_tool_rounds):
        resp = await _generate(contents)
        cand = resp.candidates[0] if resp.candidates else None
        if cand is None or cand.content is None:
            yield {"type": "_final", "text": resp.text or "", "contents": contents}
            return
        contents.append(cand.content)  # keep thought signatures intact
        calls = [p.function_call for p in (cand.content.parts or []) if p.function_call]
        if not calls:
            text = "".join(p.text for p in (cand.content.parts or []) if p.text and not p.thought)
            yield {"type": "_final", "text": text.strip(), "contents": contents}
            return
        for fc in calls:
            args = dict(fc.args or {})
            yield {"type": "status", "text": STATUS_TEXT.get(fc.name, "Working…").format(
                query=args.get("query", "the place"))}
        results = await asyncio.gather(*(asyncio.to_thread(_run_tool, fc.name, dict(fc.args or {}), turn)
                                         for fc in calls))
        contents.append(types.Content(role="user", parts=[
            types.Part.from_function_response(name=fc.name, response={"result": _compact(res)})
            for fc, res in zip(calls, results)]))
    # tool budget exhausted: ask for a final answer without tools
    contents.append(types.Content(role="user", parts=[types.Part(
        text="[system] Tool budget reached. Answer now using only the tool results above.")]))
    resp = await _generate(contents)
    yield {"type": "_final", "text": (resp.text or "").strip(), "contents": contents + (
        [resp.candidates[0].content] if resp.candidates and resp.candidates[0].content else [])}


def _compact(res: dict) -> dict:
    """Strip fields the model doesn't need (citations are handled in code)."""
    return json.loads(json.dumps(res, default=str, ensure_ascii=False))


def _chunks(text: str, n: int = 24):
    for i in range(0, len(text), n):
        yield text[i:i + n]


# ---------------------------------------------------------------- deterministic outputs

def template_answer(turn: TurnState) -> str:
    """Safe answer assembled directly from tool data (guard fallback)."""
    lines: list[str] = []
    for a in turn.alerts.values():
        lines.append(f"**{(a['color'] or '').upper()} ALERT: {a['event']}** ({a['area']}), valid until "
                     f"{a['valid_until']}. {a['headline']}")
        if a.get("official_instruction"):
            lines.append(f"Official instruction: \"{a['official_instruction']}\"")
    for f in turn.forecasts:
        name = f["location"]["name"]
        if "summary" in f and f.get("summary"):
            sm = f["summary"]
            lines.append(
                f"**{name}, {f['window']['start']} to {f['window']['end']}:** temperature "
                f"{sm['temp_min_c']} to {sm['temp_max_c']} °C; highest rain chance {sm['max_precip_prob_pct']}% "
                f"({sm['max_rain_chance']}); total rain {sm['total_precip_mm']} mm.")
        for d in f.get("daily", [])[:7]:
            lines.append(f"- {name} {d['date']}: {d['condition']}, {d['temp_min_c']} to {d['temp_max_c']} °C, "
                         f"rain chance {d['max_precip_prob_pct']}% ({d['rain_chance']}), {d['precip_total_mm']} mm")
    if not lines:
        return ("I couldn't find data in my sources to answer that reliably. Try asking about a specific place "
                "in the next 7 days, current conditions, or active alerts.")
    intro = ("I couldn't fully verify an answer to that, but here is what my data shows:" if not turn.forecasts
             else "Here is what the data shows:")
    return intro + "\n\n" + "\n".join(lines)


def map_action(turn: TurnState) -> dict | None:
    """Phase-2 contract (05_Architecture §5). Built from the same rows as the answer."""
    if not turn.locations:
        return None
    loc = list(turn.locations.values())[-1]
    focus_row = None
    when = None
    fc = next((f for f in reversed(turn.forecasts) if f["location"]["id"] == loc["location_id"]), None)
    window = turn.windows[-1] if turn.windows else None
    if fc and fc.get("hourly"):
        rows = fc["hourly"]
        if window and window.get("focus_hour_local") is not None:
            focus_row = next((r for r in rows if r["time"].endswith(f"{window['focus_hour_local']:02d}:00")), None)
        focus_row = focus_row or max(rows, key=lambda r: ((r["precip_mm"] or 0), (r["precip_prob_pct"] or 0)))
    if window:
        when = window["start"]
        start, end = datetime.fromisoformat(window["start"]), datetime.fromisoformat(window["end"])
        # whole-day windows start at midnight: show the scene at 1 PM rather than a dark night
        if window.get("focus_hour_local") is None and end - start >= timedelta(hours=12) and start.hour == 0:
            when = (start + timedelta(hours=13)).isoformat(timespec="minutes")
    inputs: dict[str, Any] = {}
    effects: list[str] = []
    if focus_row:
        code = focus_row.get("weather_code")
        inputs = {
            "precip_mm_h": focus_row.get("precip_mm") or 0,
            "precip_prob_pct": focus_row.get("precip_prob_pct"),
            "visibility_km": focus_row.get("visibility_km"),
            "cloud_pct": focus_row.get("cloud_pct"),
            "snow_cm_h": focus_row.get("snow_cm") or 0,
            "wind_kmh": focus_row.get("wind_kmh"),
            "wind_dir_deg": focus_row.get("wind_dir_deg"),
            "temp_c": focus_row.get("temp_c"),
            "thunder": code in THUNDER_CODES,
            "row_time": focus_row["time"],
        }
        if inputs["snow_cm_h"] > 0 or code in SNOW_CODES:
            effects.append("snow")
        elif inputs["precip_mm_h"] > 0.1:
            effects.append("rain")
        if code in FOG_CODES or (inputs["visibility_km"] is not None and inputs["visibility_km"] < 2):
            effects.append("fog")
        if (inputs["cloud_pct"] or 0) >= 50:
            effects.append("clouds")
        if inputs["thunder"]:
            effects.append("lightning")
    layers = ["alerts"] if turn.alerts else []
    if "rain" in effects:
        layers.append("precipitation")
    return {
        "focus": {"name": loc["name"], "lat": loc["lat"], "lon": loc["lon"], "location_id": loc["location_id"]},
        "camera": {"zoom": 10.5, "pitch": 60, "bearing": -15, "style": "cinematic"},
        "time": when,
        "effects": effects,
        "effect_inputs": inputs,
        "layers": layers,
        "highlight": ({"type": "alert", "alert_id": next(iter(turn.alerts))} if turn.alerts else None),
        "others": [{"name": l["name"], "lat": l["lat"], "lon": l["lon"]}
                   for l in list(turn.locations.values())[:-1]],
    }
