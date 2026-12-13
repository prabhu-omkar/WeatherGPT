"""Deterministic natural-language time parser (PRD 1C.2).

The LLM never does date arithmetic itself: it passes the user's phrase here and
gets back an explicit local window. Handles English phrases; the LLM is told to
translate Hindi/Kannada time words to English before calling the tool.
"""
from __future__ import annotations

import re
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

PARTS = {  # (start_hour, end_hour); end may exceed 24 -> next day
    "early morning": (4, 8),
    "morning": (6, 12),
    "noon": (11, 14),
    "afternoon": (12, 17),
    "evening": (17, 21),
    "night": (21, 30),
    "tonight": (18, 30),
}
WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
MONTHS = {m: i + 1 for i, m in enumerate(
    ["january", "february", "march", "april", "may", "june", "july", "august", "september",
     "october", "november", "december"])}
MONTHS.update({k[:3]: v for k, v in list(MONTHS.items())})
MONTHS["sept"] = 9

_CLOCK = re.compile(r"\b(?:at|around|by|@)?\s*(\d{1,2})(?::(\d{2}))?\s*(am|pm|a\.m\.|p\.m\.)\b|\b(\d{1,2}):(\d{2})\b")
_NEXT_N = re.compile(r"\bnext\s+(\d{1,3})\s+(hours?|days?)\b")
_IN_N = re.compile(r"\bin\s+(\d{1,3})\s+(hours?|days?)\b")
_DATE_DM = re.compile(r"\b(\d{1,2})(?:st|nd|rd|th)?\s+(?:of\s+)?([a-z]{3,9})\b")
_DATE_MD = re.compile(r"\b([a-z]{3,9})\s+(\d{1,2})(?:st|nd|rd|th)?\b")
_DATE_ISO = re.compile(r"\b(\d{4})-(\d{2})-(\d{2})\b")
_DATE_SLASH = re.compile(r"\b(\d{1,2})/(\d{1,2})(?:/(\d{2,4}))?\b")


def _day_window(d: date, tz: ZoneInfo, part: str | None) -> tuple[datetime, datetime]:
    if part:
        sh, eh = PARTS[part]
        start = datetime.combine(d, time(0), tz) + timedelta(hours=sh)
        end = datetime.combine(d, time(0), tz) + timedelta(hours=eh)
    else:
        start = datetime.combine(d, time(0), tz)
        end = start + timedelta(days=1)
    return start, end


def _find_part(text: str) -> str | None:
    for p in ("early morning", "tonight", "morning", "afternoon", "evening", "night", "noon"):
        if re.search(rf"\b{p}\b", text):
            return p
    return None


def _find_clock(text: str) -> int | None:
    m = _CLOCK.search(text)
    if not m:
        return None
    if m.group(1):
        h = int(m.group(1)) % 12
        if m.group(3).startswith("p"):
            h += 12
        return h
    h = int(m.group(4))
    return h if 0 <= h <= 23 else None


def _explicit_date(text: str, today: date) -> date | None:
    def build(y: int, mo: int, d: int) -> date | None:
        try:
            cand = date(y, mo, d)
        except ValueError:
            return None
        return cand

    if m := _DATE_ISO.search(text):
        return build(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    for rx, order in ((_DATE_DM, "dm"), (_DATE_MD, "md")):
        for m in rx.finditer(text):
            a, b = m.group(1), m.group(2)
            day_s, mon_s = (a, b) if order == "dm" else (b, a)
            if mon_s in MONTHS:
                mo, d = MONTHS[mon_s], int(day_s)
                cand = build(today.year, mo, d)
                if cand and cand < today - timedelta(days=1):
                    cand = build(today.year + 1, mo, d)
                return cand
    if m := _DATE_SLASH.search(text):  # Indian convention: day/month
        d, mo = int(m.group(1)), int(m.group(2))
        y = int(m.group(3)) if m.group(3) else today.year
        if y < 100:
            y += 2000
        return build(y, mo, d)
    return None


def parse_time(phrase: str, tz_name: str = "Asia/Kolkata", now: datetime | None = None) -> dict:
    tz = ZoneInfo(tz_name)
    now = (now or datetime.now(tz)).astimezone(tz)
    text = " ".join(phrase.lower().split())
    today = now.date()
    part = _find_part(text)
    clock = _find_clock(text)
    label = None
    start = end = None
    focus_hour = None

    # 1. relative spans
    if m := (_NEXT_N.search(text) or _IN_N.search(text)):
        n, unit = int(m.group(1)), m.group(2)
        delta = timedelta(hours=n) if unit.startswith("hour") else timedelta(days=n)
        if text[m.start():].startswith("in "):
            start, end = now + delta - timedelta(hours=1), now + delta + timedelta(hours=2)
            label = f"in {n} {unit}"
        else:
            start, end, label = now, now + delta, f"next {n} {unit}"
    elif re.search(r"\b(right now|now|currently|at the moment|current)\b", text):
        start, end, label = now - timedelta(hours=1), now + timedelta(hours=2), "now"
    elif re.search(r"\bnext week\b|\bthis week\b|\bcoming week\b|\b7 days\b|\bweek ahead\b", text):
        start, end, label = now, now + timedelta(days=7), "next 7 days"
    elif re.search(r"\b(next weekend|this weekend|weekend|coming weekend)\b", text):
        days_to_sat = (5 - today.weekday()) % 7
        sat = today + timedelta(days=days_to_sat)
        if "next weekend" in text and today.weekday() < 5:
            sat += timedelta(days=7)
        if today.weekday() == 6 and "next" not in text:  # Sunday: "this weekend" = today
            sat = today - timedelta(days=1)
        start = max(now, datetime.combine(sat, time(0), tz))
        end = datetime.combine(sat + timedelta(days=2), time(0), tz)
        label = f"weekend {sat.isoformat()} to {(sat + timedelta(days=1)).isoformat()}"

    # 2. single named day
    if start is None:
        day = None
        if re.search(r"\bday after tomorrow\b|\bovermorrow\b", text):
            day, label = today + timedelta(days=2), "day after tomorrow"
        elif re.search(r"\btomorrow\b|\btmrw\b|\btmr\b", text):
            day, label = today + timedelta(days=1), "tomorrow"
        elif re.search(r"\btoday\b|\btonight\b|\bthis (morning|afternoon|evening)\b", text):
            day, label = today, "today"
        elif (d := _explicit_date(text, today)) is not None:
            day, label = d, d.strftime("%d %b %Y")
        else:
            for i, wd in enumerate(WEEKDAYS):
                if re.search(rf"\b{wd}\b", text):
                    ahead = (i - today.weekday()) % 7
                    if ahead == 0 and "next" in text:
                        ahead = 7
                    day, label = today + timedelta(days=ahead), wd.capitalize()
                    break
        if day is None and (part or clock is not None):
            day, label = today, "today"
            # "at 5 pm" when it's already 8 pm -> tomorrow
            ref_hour = clock if clock is not None else PARTS[part][1] - 1
            if ref_hour < now.hour and not part == "tonight":
                day, label = today + timedelta(days=1), "tomorrow"
        if day is not None:
            if clock is not None:
                focus_hour = clock
                base = datetime.combine(day, time(0), tz)
                start, end = base + timedelta(hours=clock - 1), base + timedelta(hours=clock + 2)
                label += f" around {datetime.combine(day, time(clock)).strftime('%I %p').lstrip('0')}"
            else:
                start, end = _day_window(day, tz, part)
                if part:
                    label += f" {part}" if part not in label else ""
            if day == today and start < now and end > now:
                start = max(start, now - timedelta(hours=1))

    recognised = start is not None
    if not recognised:
        start, end, label = now, now + timedelta(hours=24), "next 24 hours (no time phrase recognised)"

    return {
        "status": "ok",
        "phrase": phrase,
        "recognised": recognised,
        "label": label,
        "timezone": tz_name,
        "start": start.isoformat(timespec="minutes"),
        "end": end.isoformat(timespec="minutes"),
        "focus_hour_local": focus_hour,
        "now_local": now.isoformat(timespec="minutes"),
        "today_local": f"{today.isoformat()} ({WEEKDAYS[today.weekday()].capitalize()})",
    }
