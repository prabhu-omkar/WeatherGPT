"""Offline unit tests: time parsing, grounding guard, CAP parsing, name matching."""
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from app.agent import guard
from app.geo_names import names_match, normalise_place
from app.sources import sachet
from app.timeparse import parse_time

IST = ZoneInfo("Asia/Kolkata")
NOW = datetime(2026, 10, 29, 14, 30, tzinfo=IST)  # Thursday


def window(phrase):
    r = parse_time(phrase, "Asia/Kolkata", now=NOW)
    return r["start"][:16], r["end"][:16], r["recognised"]


def test_tomorrow_evening():
    assert window("tomorrow evening") == ("2026-10-30T17:00", "2026-10-30T21:00", True)


def test_clock_time_today():
    assert window("will it rain at 5 pm")[:2] == ("2026-10-29T16:00", "2026-10-29T19:00")


def test_clock_time_already_passed_rolls_to_tomorrow():
    assert window("at 9 am")[0] == "2026-10-30T08:00"


def test_tonight():
    s, e, _ = window("tonight")
    assert s == "2026-10-29T18:00" and e == "2026-10-30T06:00"


def test_day_after_tomorrow():
    assert window("day after tomorrow")[:2] == ("2026-10-31T00:00", "2026-11-01T00:00")


def test_weekend():
    assert window("this weekend")[:2] == ("2026-10-31T00:00", "2026-11-02T00:00")


def test_weekday_name():
    assert window("on sunday morning")[:2] == ("2026-11-01T06:00", "2026-11-01T12:00")


def test_explicit_date_next_year():
    assert window("15 December")[0] == "2026-12-15T00:00"
    assert window("Jan 3")[0] == "2027-01-03T00:00"


def test_next_days_and_now():
    assert window("next 3 days")[:2] == ("2026-10-29T14:30", "2026-11-01T14:30")
    assert window("right now")[0] == "2026-10-29T13:30"


def test_unrecognised_defaults_to_24h():
    s, e, rec = window("hmm")
    assert not rec and s == "2026-10-29T14:30"


# ---------------------------------------------------------------- guard

def evidence():
    ev = guard.Evidence()
    ev.add_tool_result("get_forecast", {
        "status": "ok",
        "hourly": [{"time": "Fri 30 Oct 17:00", "temp_c": 27.6, "precip_prob_pct": 72.0, "precip_mm": 3.4,
                    "wind_kmh": 12.0, "gust_kmh": 30.0, "humidity_pct": 81.0, "snow_cm": 0.0},
                   {"time": "Fri 30 Oct 18:00", "temp_c": 26.1, "precip_prob_pct": 64.0, "precip_mm": 1.2}],
        "summary": {"temp_min_c": 26.1, "temp_max_c": 27.6, "total_precip_mm": 4.6},
    })
    return ev


def test_guard_accepts_grounded_answer():
    ans = "Yes, carry an umbrella: rain is likely around 5 PM (72% chance, about 3.4 mm), 26-28 °C, gusts to 30 km/h."
    r = guard.check(ans, evidence())
    assert r.ok, r.unsupported


def test_guard_rejects_invented_numbers():
    r = guard.check("Expect 35 °C and a 90% chance of rain at 3 PM.", evidence())
    assert not r.ok
    assert any("35" in u for u in r.unsupported) and any("90" in u for u in r.unsupported)
    assert any("3 PM" in u for u in r.unsupported)


def test_guard_unit_pools_are_separate():
    # 81 exists as humidity, must not back a temperature claim
    assert not guard.check("It will be 81 °C.", evidence()).ok


def test_guard_numbers_without_data_lookup_fail():
    r = guard.check("Tomorrow will be 30 °C.", guard.Evidence())
    assert not r.ok


def test_guard_plain_text_passes():
    assert guard.check("I don't have forecast data that far ahead.", guard.Evidence()).ok


# ---------------------------------------------------------------- names & CAP

def test_normalise_and_aliases():
    assert normalise_place("Cuttack(Including Cuttack City)") == "cuttack"
    assert normalise_place("Kāngra District") == "kangra"
    assert names_match(normalise_place("Balasore"), normalise_place("Baleshwar"))
    assert names_match(normalise_place("Bangalore Urban"), normalise_place("Bengaluru Urban"))


def test_area_desc_parsing():
    names, state = sachet.parse_area_desc("Baleshwar, Bhadrak, Cuttack districts of Odisha")
    assert names == ["baleshwar", "bhadrak", "cuttack"] and state == "Odisha"
    names, state = sachet.parse_area_desc("13 districts of Odisha")
    assert names == [] and state == "Odisha"


CAP_SAMPLE = (Path(__file__).parent / "fixtures" / "cap_sample.xml").read_text(encoding="utf-8")


def test_parse_cap_uses_lgd_codes():
    item = sachet.RssItem(guid="1", title="t", link="https://example/1", author="IMD Guwahati", pub_date=None)
    a = sachet.parse_cap(CAP_SAMPLE, item)
    assert a.event == "Thunderstorm with Lightning"
    assert a.severity == "Moderate" and a.color_level == "yellow"
    assert a.districts == ["cachar"] and a.state == "Assam"
    assert a.lgd_codes == ["282"]
    assert a.expires and a.effective and a.expires > a.effective
    assert a.references == ["IN-1793294058125010_44"]


def test_guard_accepts_alert_figures_from_geocode():
    ev = guard.Evidence()
    ev.add_tool_result("geocode", {"status": "ok", "active_alerts": {"status": "ok", "count": 1, "alerts": [
        {"headline": "winds reaching 30-40 gusting to 50 kmph", "valid_until": "Fri 30 Oct 01:36"}]}})
    assert guard.check("Gusts may reach 50 km/h until 1:36 AM.", ev).ok


def test_guard_bare_clock_time_as_12_hour():
    ev = evidence()  # has 17:00 and 18:00
    assert guard.check("Rain is likely around 5:00 to 6:00 this evening.", ev).ok
    assert not guard.check("Rain is likely around 3:00.", ev).ok
