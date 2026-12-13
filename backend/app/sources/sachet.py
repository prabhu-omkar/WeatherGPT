"""NDMA Sachet CAP feeds: RSS index -> CAP 1.2 XML per alert.

Findings from probing the live feed (Oct 2026):
  * The national RSS lists the latest ~100 items; each <link> is a CAP XML URL.
  * CAP files carry event/severity/urgency/certainty/validity/instruction,
    a free-text <areaDesc> and one <geocode> "LGD District Code" per district.
  * Polygons are NOT inline; the "Polygon URL" parameter endpoint is not publicly
    accessible (HTTP 403), so matching is done by district/state name.
"""
from __future__ import annotations

import re
import time
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from datetime import datetime
from email.utils import parsedate_to_datetime

import httpx

from .. import lgd
from ..config import settings
from ..geo_names import normalise_place
from ..weather_terms import SEVERITY_COLOR

CAP_NS = {"cap": "urn:oasis:names:tc:emergency:cap:1.2"}
SOURCE = "NDMA Sachet CAP feed"


@dataclass
class RssItem:
    guid: str
    title: str
    link: str
    author: str
    pub_date: int | None


@dataclass
class CapAlert:
    guid: str
    identifier: str | None
    sender: str | None
    sender_name: str | None
    sent: int | None
    msg_type: str | None
    status: str | None
    event: str | None
    category: str | None
    urgency: str | None
    severity: str | None
    certainty: str | None
    color_level: str
    headline: str | None
    description: str | None
    instruction: str | None
    area_desc: str | None
    state: str | None
    districts: list[str] = field(default_factory=list)
    lgd_codes: list[str] = field(default_factory=list)
    references: list[str] = field(default_factory=list)
    effective: int | None = None
    onset: int | None = None
    expires: int | None = None
    source_url: str = ""
    raw_xml: str = ""


def _client() -> httpx.Client:
    return httpx.Client(timeout=30, headers={"User-Agent": settings.http_user_agent},
                        follow_redirects=True)


def _ts(value: str | None) -> int | None:
    if not value:
        return None
    try:
        return int(datetime.fromisoformat(value.strip()).timestamp())
    except ValueError:
        return None


def fetch_rss(url: str) -> list[RssItem]:
    with _client() as c:
        r = c.get(url)
        r.raise_for_status()
    root = ET.fromstring(r.content)
    items = []
    for it in root.iter("item"):
        guid = (it.findtext("guid") or "").strip()
        link = (it.findtext("link") or "").strip()
        if not guid or not link:
            continue
        pub = it.findtext("pubDate")
        try:
            pub_ts = int(parsedate_to_datetime(pub).timestamp()) if pub else None
        except (TypeError, ValueError):
            pub_ts = None
        author = it.findtext("author") or ""
        m = re.search(r"\(([^)]*)\)", author)
        items.append(RssItem(guid=guid, title=(it.findtext("title") or "").strip(), link=link,
                             author=m.group(1) if m else author, pub_date=pub_ts))
    return items


def fetch_cap_xml(link: str) -> str:
    with _client() as c:
        r = c.get(link)
        r.raise_for_status()
        return r.text


_DISTRICTS_OF = re.compile(r"^(?P<list>.+?)\s+districts?\s+of\s+(?P<state>.+?)\.?$", re.I | re.S)


def parse_area_desc(area_desc: str | None) -> tuple[list[str], str | None]:
    """'A, B and C districts of Odisha' -> (['a','b','c'], 'Odisha').

    Returns raw-ish names normalised with normalise_place(); state kept verbatim.
    Unrecognised shapes return ([], None) and are matched later by fuzzy text.
    """
    if not area_desc:
        return [], None
    text = " ".join(area_desc.split())
    m = _DISTRICTS_OF.match(text)
    if not m:
        return [], None
    parts = re.split(r",|\band\b|&", m.group("list"))
    names = [normalise_place(p) for p in parts]
    # "13 districts of Odisha" -> no names, just the state
    return [n for n in names if n and not n.isdigit()], m.group("state").strip()


def parse_cap(xml_text: str, item: RssItem) -> CapAlert:
    root = ET.fromstring(xml_text)

    def t(el, path):
        v = el.findtext(path, namespaces=CAP_NS) if el is not None else None
        v = v.strip() if v else None
        return v or None

    info = root.find("cap:info", CAP_NS)
    districts: list[str] = []
    lgd_codes: list[str] = []
    area_descs: list[str] = []
    state = None
    if info is not None:
        for area in info.findall("cap:area", CAP_NS):
            desc = t(area, "cap:areaDesc")
            if desc:
                area_descs.append(desc)
                names, st = parse_area_desc(desc)
                districts.extend(names)
                state = state or st
            for gc in area.findall("cap:geocode", CAP_NS):
                if (t(gc, "cap:valueName") or "").lower().startswith("lgd district"):
                    v = t(gc, "cap:value")
                    if v:
                        lgd_codes.append(v)
    # LGD codes are the reliable key; areaDesc text is a fallback for alerts without codes
    for code in lgd_codes:
        hit = lgd.lookup(code)
        if hit:
            districts.append(lgd.canonical(hit[0]))
            state = state or hit[1]
    if not districts:
        sender_state = lgd.state_from_sender(t(root, "cap:sender"))
        text = " ".join(area_descs + [t(info, "cap:headline") or item.title])
        found, found_state = lgd.scan_text(text, state or sender_state)
        districts.extend(found)
        state = state or found_state or sender_state
    refs_raw = t(root, "cap:references") or ""
    # references: "sender,identifier,sent sender,identifier,sent ..."
    refs = [chunk.split(",")[1] for chunk in refs_raw.split() if chunk.count(",") >= 2]
    severity = t(info, "cap:severity")
    return CapAlert(
        guid=item.guid,
        identifier=t(root, "cap:identifier"),
        sender=t(root, "cap:sender"),
        sender_name=item.author or None,
        sent=_ts(t(root, "cap:sent")),
        msg_type=t(root, "cap:msgType"),
        status=t(root, "cap:status"),
        event=t(info, "cap:event"),
        category=t(info, "cap:category"),
        urgency=t(info, "cap:urgency"),
        severity=severity,
        certainty=t(info, "cap:certainty"),
        color_level=SEVERITY_COLOR.get(severity or "Unknown", "yellow"),
        headline=t(info, "cap:headline") or item.title,
        description=t(info, "cap:description"),
        instruction=t(info, "cap:instruction"),
        area_desc="; ".join(area_descs) or None,
        state=state,
        districts=sorted(set(districts)),
        lgd_codes=lgd_codes,
        references=refs,
        effective=_ts(t(info, "cap:effective")),
        onset=_ts(t(info, "cap:onset")),
        expires=_ts(t(info, "cap:expires")),
        source_url=item.link,
        raw_xml=xml_text,
    )


def polite_pause() -> None:
    """Sequential fetches with a small gap: one government server, no hammering."""
    time.sleep(0.4)
