# 03 — Project Scope: WeatherGPT

## 1. Scope statement

WeatherGPT will deliver a **web application** with four capabilities:

1. A **grounded conversational assistant** that answers weather questions only from an automatically refreshed knowledge base of forecasts, observations, air quality and official alerts.
2. A **cinematic 3D map** synchronised with the conversation, showing realistic weather effects.
3. A **citizen photo layer** of verified, real-time ground images.
4. A **Weather Academy** of visual, course-style lessons.

The geographic focus is **India** at district and locality level, with **world coverage** at city level.

## 2. In scope

### Phase 1: Grounded Brain
- Scheduled ingestion pipeline (hourly forecasts, ≤10-min alerts, daily bulletins)
- Coverage: all Indian district HQs (~780) plus the top ~200 cities. Any other location is fetched on demand and cached.
- Time-series store for numeric data, vector store for text, provenance on every record
- Geocoding (place name, landmark, "my location") and natural-language time parsing
- LLM agent with tools, a grounding guard and citations
- Alert matching by point-in-polygon against CAP polygons, plus district-name fallback
- Alert explainer ("what Orange means, what to do")
- English (Must), Hindi and Kannada (Should)
- A chat UI with streaming, citations, an alert banner and a "data as of" stamp
- An evaluation harness (a set of 50 questions with expected grounded answers)

### Phase 2: Living Map
- 3D globe with satellite imagery, terrain, atmosphere, and day/night lighting
- A chat→map action contract and executor (flyTo, layers, time, highlight, cards)
- Effects: rain, snow, fog/haze, clouds, lightning flash
- Layers: observed radar (where available), forecast precipitation, temperature, wind particles, clouds, AQI, alert polygons
- A timeline scrubber (−2 h to +72 h)
- Map→chat (click to ask)
- Cinematic camera presets for the demo
- A low-end/2D fallback

### Phase 3: Ground Truth
- Photo upload (camera or gallery) with location and time capture
- A moderation pipeline: safety filter, weather classifier, vision labelling, trust score against forecast and radar
- Privacy: face and plate blur, EXIF strip, coarse location
- Storage plus a CDN, an index for retrieval, display in chat and on the map, expiry of live photos
- A report button and a basic admin moderation page

### Phase 4: Weather Academy
- A course shell (modules, lessons, quizzes, progress)
- **6 MVP lessons:**
  1. How Clouds and Rain Form (water cycle, condensation)
  2. The Indian Monsoon (pressure gradient, ITCZ shift, onset over Kerala, retreat)
  3. Thunderstorms & Lightning (convection, charge separation, safety)
  4. Tropical Cyclones (formation over a warm sea, eye and wall, Bay of Bengal vs Arabian Sea)
  5. Western Disturbances (winter rain and snow in North India)
  6. Reading a Forecast & Alerts (probability of precipitation, IMD colour codes, CAP)
- Stretch lessons: Heatwaves, Fog & Smog, El Niño/La Niña, Orographic Rain (Western Ghats), Climate vs Weather
- "Learn from today" links to live events, and an in-lesson tutor chat

## 3. Out of scope
- Running our own numerical weather model or ML forecast model
- Issuing official warnings (we only relay and explain them)
- Native iOS/Android apps (the responsive web app is enough. A PWA is a stretch)
- SMS/WhatsApp/push alert delivery (a stretch for after the hackathon)
- Marine/aviation professional products (METAR, TAF, sea-state charts)
- Long-range seasonal forecasts beyond the data source's horizon (~14–16 days)
- Paid commercial deployment and SLAs
- A full Unreal Engine–grade broadcast renderer (we target browser WebGL realism)

## 4. Assumptions
- Free or academic tiers of weather APIs are enough for demo-scale traffic (e.g. Open-Meteo non-commercial: 10,000 calls/day, no key, CC BY 4.0 attribution).
- NDMA Sachet public CAP RSS feeds stay accessible. Server-side fetching avoids their lack of CORS headers.
- IMD API access may require IP whitelisting. If it isn't granted, IMD becomes optional rather than core.
- A hosted LLM API with tool calling is available within budget.
- A team of 4 (adjust the plan in `04_Phase_Plan` if not).
- The demo runs on a laptop with a decent GPU and a reliable internet connection.

## 5. Constraints
| Constraint | Impact | Mitigation |
|---|---|---|
| API rate limits | Can't fetch everything for every query | Grid-based batch fetch plus caching, with multi-location requests |
| RainViewer free radar: past ~2 h only, max zoom 7, no nowcast since Jan 2026 | Radar can't show the future or street level | Use model forecast precipitation for the future and radar only for "now" at regional zoom |
| CAP polygons are district-level | No street-level alerts | Show district polygons and say so clearly |
| Browser GPU limits | Heavy effects lag on weak laptops | Quality tiers plus auto-degrade |
| Map provider costs (tiles, 3D tiles) | Could exceed free quotas | Cache, cap the session count, pick the provider with the best free tier |
| Hackathon time | Can't build all 4 phases fully | Strict MVP cut line (§6) |

## 6. Hackathon MVP cut line

If time runs short, keep everything **above the line** and treat everything below it as a stretch goal.

**Must demo (above the line)**
- Auto-ingestion running (show the scheduler log and fresh timestamps)
- Grounded chat with citations, refusal and follow-ups
- Live alerts banner, plus an alert polygon on the map
- 3D map flyTo with terrain and satellite imagery, plus rain, snow and fog effects driven by real data
- Temperature and wind layers, plus the timeline scrubber
- Photo upload, then the photo shows in an answer and on the map (moderation can be one vision-model call)
- Academy: 3 lessons fully done (Monsoon, Cyclones, Reading Alerts), each with a quiz

------------------------------------------------------------------------

**Stretch (below the line)**
- Hindi and Kannada, voice input
- Trust score using radar cross-check, face blur
- Cinematic auto-tour mode
- Cyclone track cone
- The remaining Academy lessons and progress badges
- Logins, saved locations, alert subscriptions
- PWA / mobile layout polish

## 7. Deliverables
1. Source code repository (frontend, backend, ingestion workers)
2. Deployed demo URL
3. Architecture diagram and these docs
4. Grounding evaluation report (question set plus results)
5. Demo video (2–3 min) and pitch deck
6. README with setup instructions and data attributions

## 8. Risks and mitigations

| # | Risk | Likelihood | Impact | Mitigation |
|---|---|---|---|---|
| R1 | LLM states numbers not in the data | Med | **High** | Tool-only data access, a post-generation claim checker, low temperature, evaluation set |
| R2 | Wrong place resolved ("Salem": Tamil Nadu or US?) | Med | High | India-first geocoding bias, show the resolved place in the answer, a "did you mean" chip |
| R3 | Weather API outage during the demo | Low | High | Pre-warmed cache, a recorded fallback dataset, a staleness banner |
| R4 | 3D map too heavy / laggy | Med | High | Quality tiers, test on the demo laptop early, a 2D fallback |
| R5 | No active alerts on demo day | High | Med | "Replay mode" with archived real CAP alerts (clearly labelled as replay) |
| R6 | Inappropriate photo uploads | Med | High | Moderation before publish, rate limits, admin removal |
| R7 | Clear weather on demo day makes effects boring | High | Med | Timeline to a rainy region or forecast hour, plus Academy scenes |
| R8 | Map tile/3D tile cost overrun | Low | Med | Usage caps, cache, monitor dashboards |
| R9 | Scope creep across 4 phases | High | High | MVP cut line, phase gates, one owner per phase |

## 9. Acceptance criteria (definition of done)
- **Phase 1:** 50-question evaluation ≥ 95% correct, 0 fabricated numbers, alerts surfaced for 10 of 10 test locations, data ≤ 3 h old visible in the UI.
- **Phase 2:** 5 scripted queries each trigger the correct flyTo, effect and layers, sustain ≥ 30 FPS on the demo machine, and the timeline animates.
- **Phase 3:** Upload to visible in ≤ 30 s. Test NSFW, indoor and mismatched photos are rejected or flagged. Photos appear for a matching location query.
- **Phase 4:** The MVP lessons play end to end, the quizzes score correctly, and at least one "learn from today" link triggers from live data.
