"""Deterministic wording helpers: WMO weather codes, probability words, alert colours.

These live in code (not in the prompt) so the same input always yields the same
words, and the grounding guard can trust them.
"""

WMO_CODES: dict[int, str] = {
    0: "clear sky",
    1: "mainly clear",
    2: "partly cloudy",
    3: "overcast",
    45: "fog",
    48: "depositing rime fog",
    51: "light drizzle",
    53: "moderate drizzle",
    55: "dense drizzle",
    56: "light freezing drizzle",
    57: "dense freezing drizzle",
    61: "slight rain",
    63: "moderate rain",
    65: "heavy rain",
    66: "light freezing rain",
    67: "heavy freezing rain",
    71: "slight snowfall",
    73: "moderate snowfall",
    75: "heavy snowfall",
    77: "snow grains",
    80: "slight rain showers",
    81: "moderate rain showers",
    82: "violent rain showers",
    85: "slight snow showers",
    86: "heavy snow showers",
    95: "thunderstorm",
    96: "thunderstorm with slight hail",
    99: "thunderstorm with heavy hail",
}

THUNDER_CODES = {95, 96, 99}
SNOW_CODES = {71, 73, 75, 77, 85, 86}
FOG_CODES = {45, 48}


def describe_code(code: int | None) -> str | None:
    if code is None:
        return None
    return WMO_CODES.get(int(code), f"weather code {code}")


def chance_words(prob: float | None) -> str | None:
    """PRD 1C.6 fixed scale."""
    if prob is None:
        return None
    if prob < 20:
        return "unlikely"
    if prob < 40:
        return "slight chance"
    if prob < 60:
        return "possible"
    if prob <= 80:
        return "likely"
    return "very likely"


def rain_intensity_words(mm_per_h: float | None) -> str | None:
    """IMD-style hourly intensity buckets (approximate, for plain-language use)."""
    if mm_per_h is None:
        return None
    if mm_per_h <= 0.0:
        return "no rain"
    if mm_per_h < 2.5:
        return "light"
    if mm_per_h < 7.6:
        return "moderate"
    if mm_per_h < 50:
        return "heavy"
    return "very heavy"


def aqi_band(us_aqi: float | None) -> str | None:
    if us_aqi is None:
        return None
    for limit, band in ((50, "good"), (100, "moderate"), (150, "unhealthy for sensitive groups"),
                        (200, "unhealthy"), (300, "very unhealthy")):
        if us_aqi <= limit:
            return band
    return "hazardous"


# CAP severity -> colour used in the UI. IMD's own colour code is not carried in
# the CAP feed, so this is a documented approximation and is labelled as such.
SEVERITY_COLOR = {
    "Extreme": "red",
    "Severe": "orange",
    "Moderate": "yellow",
    "Minor": "green",
    "Unknown": "yellow",
}

COLOR_MEANING = {
    "green": "No warning. Stay informed.",
    "yellow": "Be aware. Weather could affect daily activities; stay updated.",
    "orange": "Be prepared. Severe weather is expected; plan for disruption and follow official advice.",
    "red": "Take action. Extremely severe weather; follow instructions from authorities immediately.",
}
