"""Grounding guard (PRD FR-2.4): every quantitative weather claim in the answer
must match a value present in this turn's tool results (within tolerance).

Numbers are pooled by unit, inferred from JSON key names, so "28 °C" can only
be backed by a temperature field, not by a humidity of 28 %. Numbers that appear
inside free text (alert headlines, glossary) go to a shared pool that backs any unit.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

NUM = r"(\d{1,4}(?:\.\d+)?)"

# unit -> (regex after the number, pool name, absolute tolerance, relative tolerance)
CLAIM_PATTERNS = [
    ("temp", re.compile(NUM + r"\s*(?:°|º|degrees?)\s*(?:c\b|celsius)?", re.I), 0.6, 0.0),
    ("temp", re.compile(NUM + r"\s*c\b(?![a-z])", re.I), 0.6, 0.0),
    ("pct", re.compile(NUM + r"\s*(?:%|percent\b|per cent\b)", re.I), 3.0, 0.0),
    ("mm", re.compile(NUM + r"\s*mm\b", re.I), 0.6, 0.15),
    ("cm", re.compile(NUM + r"\s*cm\b", re.I), 0.3, 0.15),
    ("speed", re.compile(NUM + r"\s*(?:km/h|kmph|km per hour|kilometres per hour|kilometers per hour)", re.I), 2.0, 0.05),
    ("km", re.compile(NUM + r"\s*(?:km|kilomet(?:re|er)s?)\b(?!\s*/|\s*per)", re.I), 0.6, 0.15),
    ("aqi", re.compile(r"\baqi\D{0,25}?" + NUM, re.I), 3.0, 0.0),
    ("uv", re.compile(r"\buv(?: index)?\D{0,15}?" + NUM, re.I), 0.6, 0.0),
]
# "5 PM", "5:30 pm", "17:00"
TIME_12 = re.compile(r"\b(\d{1,2})(?::(\d{2}))?\s*(am|pm|a\.m\.|p\.m\.)", re.I)
TIME_24 = re.compile(r"\b([01]?\d|2[0-3]):([0-5]\d)\b")
# ranges like "21-24 °C" / "21 to 24°C": the first number inherits the unit
RANGE = re.compile(NUM + r"\s*(?:-|–|—|to)\s*" + NUM + r"\s*(°|º|%|mm|cm|km/h|kmph)", re.I)

KEY_POOLS = [
    ("temp", ("temp", "feels")),
    ("pct", ("prob", "pct", "humidity")),
    ("mm", ("mm",)),
    ("cm", ("cm",)),
    ("speed", ("kmh", "gust", "wind_max")),
    ("km", ("visibility_km",)),
    ("aqi", ("aqi",)),
    ("uv", ("uv",)),
]
UNIT_FOR_RANGE = {"°": "temp", "º": "temp", "%": "pct", "mm": "mm", "cm": "cm", "km/h": "speed", "kmph": "speed"}


@dataclass
class Evidence:
    pools: dict[str, set[float]] = field(default_factory=lambda: {p: set() for p, _ in KEY_POOLS})
    text_numbers: set[float] = field(default_factory=set)
    hours: set[int] = field(default_factory=set)       # 0-23 local hours seen in tool output
    successful_data: bool = False

    def add_tool_result(self, name: str, result) -> None:
        if isinstance(result, dict) and result.get("status") == "ok":
            alerts_in_geocode = name == "geocode" and (result.get("active_alerts") or {}).get("count")
            if alerts_in_geocode or name in {"get_forecast", "get_current", "get_alerts", "get_aqi", "search_knowledge", "get_photos"}:
                self.successful_data = True
        self._walk(result, key="")

    def add_text(self, text: str) -> None:
        self._scan_text(text)

    def _walk(self, obj, key: str) -> None:
        if isinstance(obj, dict):
            for k, v in obj.items():
                self._walk(v, k.lower())
        elif isinstance(obj, list):
            for v in obj:
                self._walk(v, key)
        elif isinstance(obj, bool):
            return
        elif isinstance(obj, (int, float)):
            for pool, keys in KEY_POOLS:
                if any(s in key for s in keys) or (pool == "temp" and key.endswith("_c")):
                    self.pools[pool].add(float(obj))
        elif isinstance(obj, str):
            self._scan_text(obj)

    def _scan_text(self, s: str) -> None:
        for m in re.finditer(NUM, s):
            self.text_numbers.add(float(m.group(1)))
        for m in re.finditer(r"\b([01]?\d|2[0-3]):[0-5]\d\b", s):
            self.hours.add(int(m.group(1)))
        for m in TIME_12.finditer(s):
            self.hours.add(_to_24(int(m.group(1)), m.group(3)))

    def supports(self, pool: str, value: float, abs_tol: float, rel_tol: float) -> bool:
        tol = max(abs_tol, abs(value) * rel_tol)
        candidates = self.pools.get(pool, set()) | self.text_numbers
        if pool == "temp":  # derived differences ("3 degrees warmer") are not checkable; allow small deltas
            candidates = candidates | {float(x) for x in range(0, 4)}
        return any(abs(value - c) <= tol for c in candidates)


def _to_24(h: int, ampm: str) -> int:
    h = h % 12
    return h + 12 if ampm.lower().startswith("p") else h


@dataclass
class GuardResult:
    ok: bool
    checked: int
    unsupported: list[str]

    def feedback(self) -> str:
        return ("These values in your draft are not present in the tool results: "
                + "; ".join(self.unsupported)
                + ". Rewrite the answer using only numbers and times that appear in the tool results "
                  "(call more tools if needed), or say the data is not available.")


def check(answer: str, ev: Evidence) -> GuardResult:
    unsupported: list[str] = []
    checked = 0
    seen_spans: list[tuple[int, int]] = []

    def overlaps(span: tuple[int, int]) -> bool:
        return any(span[0] < e and s < span[1] for s, e in seen_spans)

    for m in RANGE.finditer(answer):
        pool = UNIT_FOR_RANGE.get(m.group(3).lower(), "temp")
        tol = next((a, r) for p, _, a, r in CLAIM_PATTERNS if p == pool)
        v = float(m.group(1))
        checked += 1
        if not ev.supports(pool, v, *tol):
            unsupported.append(f"{m.group(1)} (in '{m.group(0)}')")
    for pool, rx, abs_tol, rel_tol in CLAIM_PATTERNS:
        for m in rx.finditer(answer):
            span = m.span(1)
            if overlaps(span):
                continue
            seen_spans.append(span)
            checked += 1
            v = float(m.group(1))
            if not ev.supports(pool, v, abs_tol, rel_tol):
                unsupported.append(f"'{m.group(0).strip()}'")
    for m in TIME_12.finditer(answer):
        checked += 1
        h = _to_24(int(m.group(1)), m.group(3))
        if ev.hours and h not in ev.hours:
            unsupported.append(f"time '{m.group(0).strip()}'")
    for m in TIME_24.finditer(answer):
        if overlaps(m.span()) or TIME_12.match(answer, m.start()):
            continue  # "5:30 pm" was already checked as a 12-hour time
        checked += 1
        h = int(m.group(1))
        # "9:00" without am/pm is often 12-hour style for 21:00
        if ev.hours and h not in ev.hours and not (h <= 12 and (h + 12) % 24 in ev.hours):
            unsupported.append(f"time '{m.group(0)}'")

    if checked and not ev.successful_data and not unsupported:
        # figures with units but no data tool succeeded this turn -> cannot be grounded
        unsupported.append("weather figures given without any successful data lookup")
    return GuardResult(ok=not unsupported, checked=checked, unsupported=unsupported)
