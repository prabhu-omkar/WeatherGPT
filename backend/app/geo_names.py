"""Place-name normalisation and matching between geocoder output and CAP area text.

Indian district names have many spellings (Baleshwar/Balasore, Kodagu/Coorg,
Gurugram/Gurgaon). We normalise, apply an alias table, then fuzzy-match.
"""
from __future__ import annotations

import re
import unicodedata

from rapidfuzz import fuzz

# alias -> canonical (both already normalised). Extend as mismatches show up.
ALIASES = {
    "balasore": "baleshwar",
    "jajpur": "jajapur",
    "keonjhar": "kendujhar",
    "khurda": "khordha",
    "coorg": "kodagu",
    "gurgaon": "gurugram",
    "bangalore": "bengaluru",
    "bangalore urban": "bengaluru urban",
    "bengaluru": "bengaluru urban",
    "bangalore rural": "bengaluru rural",
    "mysore": "mysuru",
    "mangalore": "dakshina kannada",
    "south canara": "dakshina kannada",
    "belgaum": "belagavi",
    "gulbarga": "kalaburagi",
    "shimoga": "shivamogga",
    "tumkur": "tumakuru",
    "bellary": "ballari",
    "bijapur karnataka": "vijayapura",
    "chikmagalur": "chikkamagaluru",
    "allahabad": "prayagraj",
    "faizabad": "ayodhya",
    "calcutta": "kolkata",
    "bombay": "mumbai",
    "madras": "chennai",
    "trivandrum": "thiruvananthapuram",
    "calicut": "kozhikode",
    "cochin": "ernakulam",
    "kochi": "ernakulam",
    "pondicherry": "puducherry",
    "baroda": "vadodara",
    "poona": "pune",
    "nasik": "nashik",
    "ahmadnagar": "ahilyanagar",
    "ahmednagar": "ahilyanagar",
    "osmanabad": "dharashiv",
    "east singhbhum": "purbi singhbhum",
    "west singhbhum": "pashchimi singhbhum",
    "north 24 parganas": "north twenty four parganas",
    "south 24 parganas": "south twenty four parganas",
}

STATE_ALIASES = {
    "orissa": "odisha",
    "pondicherry": "puducherry",
    "nct of delhi": "delhi",
    "national capital territory of delhi": "delhi",
    "jammu & kashmir": "jammu and kashmir",
    "andaman & nicobar": "andaman and nicobar islands",
    "andaman and nicobar": "andaman and nicobar islands",
    "uttaranchal": "uttarakhand",
}

_DROP_WORDS = re.compile(
    r"\b(district|districts|dist|city|including|urban agglomeration|municipal corporation)\b")


def _fold(text: str) -> str:
    text = unicodedata.normalize("NFKD", text)
    return "".join(ch for ch in text if not unicodedata.combining(ch)).lower()


def normalise_place(text: str | None, use_aliases: bool = True) -> str:
    if not text:
        return ""
    t = _fold(text)
    t = re.sub(r"\(.*?\)", " ", t)          # "Cuttack(Including Cuttack City)"
    t = t.replace("&", " and ")
    t = _DROP_WORDS.sub(" ", t)
    t = re.sub(r"[^a-z0-9 ]+", " ", t)
    t = " ".join(t.split())
    return ALIASES.get(t, t) if use_aliases else t


def normalise_state(text: str | None) -> str:
    if not text:
        return ""
    t = " ".join(re.sub(r"[^a-z& ]+", " ", _fold(text)).split())
    t = STATE_ALIASES.get(t, t)
    return t.replace("&", "and")


def names_match(a: str, b: str, threshold: int = 88) -> bool:
    if not a or not b:
        return False
    if a == b:
        return True
    a2, b2 = ALIASES.get(a, a), ALIASES.get(b, b)
    if a2 == b2:
        return True
    return fuzz.ratio(a2, b2) >= threshold


def states_match(a: str | None, b: str | None) -> bool:
    na, nb = normalise_state(a), normalise_state(b)
    if not na or not nb:
        return True  # unknown state: don't block on it
    return na == nb or fuzz.ratio(na, nb) >= 90
