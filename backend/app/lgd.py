"""LGD district directory: code -> (district, state), and district-name scanning
for CAP alerts whose areaDesc is free text ("MurshidabadBirbhum", "few places of
DEHRADUN TEHRI ...").

Data: Local Government Directory (lgdirectory.gov.in) via
ramseraph.github.io/opendata/lgd (ODC-By), snapshot in data/lgd_districts.json.
"""
from __future__ import annotations

import json
import re
from functools import lru_cache

from .config import BACKEND_DIR
from .geo_names import normalise_place, normalise_state

# LGD official names that differ from common/geocoder names
LGD_ALIASES = {
    "kataka": "cuttack",
    "debagarh": "deogarh",
    "anugul": "angul",
    "sonepur": "subarnapur",
}


@lru_cache(maxsize=1)
def _data() -> dict[str, tuple[str, str]]:
    raw = json.loads((BACKEND_DIR / "data" / "lgd_districts.json").read_text(encoding="utf-8"))
    return {code: (name, state) for code, (name, state) in raw["districts"].items()}


def canonical(name: str) -> str:
    n = normalise_place(name)
    return LGD_ALIASES.get(n, n)


def lookup(code: str) -> tuple[str, str] | None:
    return _data().get(str(code).strip())


@lru_cache(maxsize=1)
def _state_index() -> dict[str, list[str]]:
    idx: dict[str, list[str]] = {}
    for name, state in _data().values():
        idx.setdefault(normalise_state(state), []).append(canonical(name))
    return idx


def all_states() -> list[str]:
    return list(_state_index())


def state_from_sender(sender: str | None) -> str | None:
    """'West-Bengal-SDMA' -> 'west bengal' (only SDMA senders map to one state)."""
    if not sender or "sdma" not in sender.lower():
        return None
    st = normalise_state(re.sub(r"-?sdma$", "", sender, flags=re.I).replace("-", " "))
    return st if st in _state_index() else None


def scan_text(text: str, state: str | None) -> tuple[list[str], str | None]:
    """Find LGD district names mentioned in free text. Without a known state, a
    state name must also appear in the text (CWC: 'River, Station, District, State')."""
    flat = normalise_place(text, use_aliases=False)
    squashed = flat.replace(" ", "")
    states = [normalise_state(state)] if state else [s for s in _state_index() if s and f" {s} " in f" {flat} "]
    found: list[str] = []
    found_state = None
    for st in states:
        for d in _state_index().get(st, []):
            if not d:
                continue
            hit = f" {d} " in f" {flat} " or (len(d) >= 6 and d.replace(" ", "") in squashed)
            if hit and d not in found:
                found.append(d)
                found_state = st
    return found, (found_state or (normalise_state(state) if state else None))
