# 02 — Product Requirements Document (PRD): WeatherGPT

| | |
|---|---|
| **Product** | WeatherGPT: Conversational AI for Weather Forecasting & Alerts |
| **Document owner** | Team (fill in) |
| **Status** | Draft v1.0 |
| **Date** | 29 Oct 2026 |
| **Target** | Hackathon MVP (Phases 1–2 demo-ready; Phases 3–4 working prototypes) |

---

## 1. Purpose

Build a conversational application that **explains weather forecasts, answers location-specific questions and presents relevant alerts using reliable weather data**. It is enhanced with a cinematic 3D map, citizen-sourced live photos, and a visual weather education course.

## 2. Goals and non-goals

### 2.1 Goals
- **G1. Trustworthy answers:** 100% of factual weather claims come from retrieved data and carry a citation. Zero hallucinated numbers.
- **G2. Location precision:** answer at city, district or locality level for anywhere in India, and at city level worldwide.
- **G3. Alert awareness:** if a user's location is under an active official alert, they always see it, unprompted.
- **G4. Understandable:** answers a non-expert understands in one read, with actionable advice.
- **G5. Visual wow:** a 3D map that reacts to every answer with realistic weather effects.
- **G6. Freshness:** data never more than 1–3 hours stale for forecasts and 10 minutes for alerts.

### 2.2 Non-goals
- Running our own numerical weather prediction model.
- Issuing our own official warnings. We relay and explain official ones and never override them.
- A native mobile app (the web app is responsive; mobile is a stretch).
- Professional meteorologist tooling (skew-T diagrams, model comparisons and so on).

## 3. Users and personas

| ID | Persona | Primary need |
|---|---|---|
| P1 | Student / urban commuter | Quick hour-level "will it rain / how hot" answers |
| P2 | Farmer | Rain timing, spraying/irrigation windows, local language, voice |
| P3 | Traveller | Multi-day, multi-location forecasts and route alerts |
| P4 | Coastal / disaster-prone resident | Official alerts, urgency, what to do |
| P5 | Learner (student, curious citizen) | Understand weather phenomena visually |
| P6 | Photo contributor | Easily share what they see, and know it helps others |

## 4. User stories

### Phase 1: Grounded Brain
| ID | As a… | I want to… | So that… | Priority |
|---|---|---|---|---|
| US-1.1 | commuter | ask "will it rain in Indiranagar at 6 PM?" | I can decide whether to take an umbrella | **Must** |
| US-1.2 | any user | use natural time phrases ("tonight", "this weekend", "day after tomorrow") | I don't need exact dates | **Must** |
| US-1.3 | any user | ask follow-ups ("and on Sunday?", "what about Mysuru?") | the conversation feels natural | **Must** |
| US-1.4 | any user | see the source and forecast time for each answer | I can trust it | **Must** |
| US-1.5 | resident | see active alerts for my location automatically | I don't miss danger | **Must** |
| US-1.6 | any user | get "I don't have data for that" instead of a guess | I'm never misled | **Must** |
| US-1.7 | any user | use "my location" (browser geolocation) | I don't have to type it | Should |
| US-1.8 | farmer | ask in Kannada or Hindi and get answers in the same language | I understand fully | Should |
| US-1.9 | farmer | ask by voice | typing is hard | Could |
| US-1.10 | any user | ask "explain this forecast" and get the "why" (e.g. the monsoon trough) | I understand, not just know | Should |
| US-1.11 | traveller | compare places ("Ooty vs Kodaikanal this weekend") | I can choose | Should |

### Phase 2: Living Map
| ID | As a… | I want to… | So that… | Priority |
|---|---|---|---|---|
| US-2.1 | any user | see the map fly to the place I asked about | I visually connect the answer to the place | **Must** |
| US-2.2 | any user | see realistic rain, snow, fog or clouds at that place | I can feel what the weather will be like | **Must** |
| US-2.3 | any user | see real 3D terrain and satellite imagery | it looks like a news weather broadcast | **Must** |
| US-2.4 | any user | scrub a timeline to play the forecast forward | I see the rain approaching | Should |
| US-2.5 | any user | toggle layers (radar, temperature, wind, clouds, alerts, AQI) | I explore myself | Should |
| US-2.6 | any user | click a place on the map to ask about it | I don't have to type | Should |
| US-2.7 | resident | see alert areas as coloured polygons | I know if my area is affected | **Must** |
| US-2.8 | any user | see cyclone tracks with a cone of uncertainty | I understand the threat | Could |
| US-2.9 | judge | switch to "cinematic mode" with an auto-orbiting camera | it's presentation-ready | Could |

### Phase 3: Ground Truth
| ID | As a… | I want to… | So that… | Priority |
|---|---|---|---|---|
| US-3.1 | contributor | upload a photo of current weather in 2 taps | sharing is effortless | **Must** |
| US-3.2 | contributor | have my location auto-detected (GPS/EXIF) or pick it on the map | it's accurate | **Must** |
| US-3.3 | any user | see recent photos near the place I asked about, with the answer | I see the real situation | **Must** |
| US-3.4 | any user | see photo pins on the map | I explore ground reports | Should |
| US-3.5 | any user | trust that photos are real, recent and safe | I'm not misled or exposed to bad content | **Must** |
| US-3.6 | contributor | have faces and number plates blurred automatically | my privacy and others' are protected | Should |
| US-3.7 | any user | report a misleading photo | the community stays clean | Should |

### Phase 4: Weather Academy
| ID | As a… | I want to… | So that… | Priority |
|---|---|---|---|---|
| US-4.1 | learner | browse modules in a course structure | I learn step by step | **Must** |
| US-4.2 | learner | watch interactive visual lessons (3D or animated) | concepts are intuitive | **Must** |
| US-4.3 | learner | take a short quiz after each lesson | I check my understanding | Should |
| US-4.4 | learner | see my progress and earn badges | I stay motivated | Could |
| US-4.5 | learner | get "learn from today" lessons tied to live events | it's relevant | Should |
| US-4.6 | learner | ask the tutor bot questions inside a lesson | I clear my doubts | Should |

## 5. Functional requirements

### 5.1 Data ingestion and knowledge base (Phase 1)
- **FR-1.1** The system shall ingest hourly forecasts (temperature, feels-like, humidity, precipitation amount and probability, wind speed, direction and gusts, cloud cover, visibility, UV, weather code) for at least 7 days for a configured set of locations: all Indian district HQs plus the top 200 cities.
- **FR-1.2** The system shall ingest current conditions and the last 24 h of history for those locations.
- **FR-1.3** The system shall ingest official alerts from NDMA Sachet CAP feeds (national and state RSS, CAP 1.2 XML) every ≤10 minutes, parse polygons, severity, urgency, certainty, event, validity window and instructions.
- **FR-1.4** The system shall ingest IMD text products (district warnings, nowcasts, bulletins) where accessible, and store them as text documents.
- **FR-1.5** The system shall ingest air-quality data (AQI, PM2.5, PM10) for the configured locations.
- **FR-1.6** Ingestion shall be **fully automatic** (scheduled) with retries, deduplication and logging. No manual upload.
- **FR-1.7** Every record shall carry provenance: source, model/run time, fetch time, licence/attribution.
- **FR-1.8** Forecast runs shall be versioned. Queries use the latest run. Data older than a configured TTL is expired.
- **FR-1.9** Text content (bulletins, alert descriptions, glossary, Academy content, photo captions) shall be chunked, embedded and indexed in a vector store with location and time metadata.
- **FR-1.10** On-demand fetch: if a user asks about a location not in the configured set, the system shall geocode it, fetch its forecast live, cache it and add it to the refresh list.

### 5.2 Conversational engine (Phase 1)
- **FR-2.1** Extract the **location** (place name, landmark, "my location", "near X") and resolve it to coordinates and an admin hierarchy (locality → district → state).
- **FR-2.2** Extract the **time range** from natural language relative to the user's timezone (IST default).
- **FR-2.3** Retrieve data only through defined tools (`geocode`, `get_forecast`, `get_current`, `get_alerts`, `search_knowledge`, `get_photos`, `get_aqi`).
- **FR-2.4** **Grounding guard:** every numeric or factual claim in an answer must map to a retrieved record. Unsupported claims are removed or the answer is regenerated. If no data exists, respond with an explicit "no data" message.
- **FR-2.5** Show citations (source and run/issue time) under each answer.
- **FR-2.6** Keep conversation context (last location, last time range) for follow-ups.
- **FR-2.7** Proactively prepend active alerts for the resolved location to any answer.
- **FR-2.8** Explain alerts with plain-language "what it means / what to do" text based on official guidance.
- **FR-2.9** Support English (Must), Hindi and Kannada (Should): language auto-detect and reply in the same language.
- **FR-2.10** Stream responses token by token.
- **FR-2.11** Emit a structured **map action** object with each answer (Phase 2 contract, defined in `05_Architecture`).
- **FR-2.12** Express uncertainty in plain words (e.g. map precipitation probability to "unlikely / possible / likely / very likely").

### 5.3 3D map and visualisation (Phase 2)
- **FR-3.1** Render a 3D globe that starts centred on India, with satellite imagery, 3D terrain elevation, atmosphere and sky.
- **FR-3.2** Execute map actions: animated `flyTo` with pitch and bearing, layer toggles, timeline set, highlight polygons, info cards.
- **FR-3.3** Weather effects driven by data at the focused location and time: rain (intensity scaled by mm/h), snow, fog (density scaled by visibility), clouds (cover %), and lightning flashes for thunderstorm codes.
- **FR-3.4** Data layers: precipitation radar (recent observed), forecast precipitation, temperature heatmap, animated wind particles, cloud cover, AQI, alert polygons.
- **FR-3.5** A timeline scrubber (−2 h to +72 h) that animates the layers.
- **FR-3.6** Clicking the map triggers a chat query for that point.
- **FR-3.7** Location cards: current conditions, a 12-hour strip, alert badge, photo count.
- **FR-3.8** Performance fallbacks: reduce effects automatically on low-end GPUs or mobile, and offer a 2D fallback mode.

### 5.4 Citizen photos (Phase 3)
- **FR-4.1** Upload from camera or gallery (JPEG/PNG/HEIC, ≤10 MB), with optional caption and condition tag.
- **FR-4.2** Location from EXIF GPS, then browser geolocation, then a manual map pin. Timestamp from EXIF or upload time.
- **FR-4.3** Reject photos older than a configurable window (default 3 h) for "live" status.
- **FR-4.4** Automated moderation: NSFW and violence filter, "is this outdoor weather?" classifier, and weather-condition labelling by a vision model.
- **FR-4.5** Cross-check the label against forecast or radar at that place and time to compute a trust score. Low-trust photos are hidden or flagged.
- **FR-4.6** Automatic face and licence-plate blurring. Strip EXIF before public storage. Round the public location to about 1 km.
- **FR-4.7** Index photo metadata (location, time, labels, caption) for retrieval by the chatbot.
- **FR-4.8** Show photos in chat answers (carousel) and as map pins. Live photos expire from the live view after N hours.
- **FR-4.9** A report/flag button, plus an admin moderation queue.
- **FR-4.10** Rate limiting per user and device.

### 5.5 Weather Academy (Phase 4)
- **FR-5.1** Course structure: modules → lessons → (visual scene, narration/captions, key takeaways, quiz).
- **FR-5.2** At least 6 lessons for the MVP (see Scope), each with an interactive visual.
- **FR-5.3** Reuse the 3D map engine for geographic lessons (monsoon, cyclones, western disturbances), plus animated diagrams for physics lessons (cloud formation, lightning).
- **FR-5.4** Quizzes with instant feedback and an explanation for each question.
- **FR-5.5** Progress saved per user (local storage for guests, DB for logged-in users).
- **FR-5.6** "Learn from today": surface relevant lessons when matching live events or alerts exist.
- **FR-5.7** The chatbot can link to lessons, and an in-lesson tutor chat is grounded in lesson content.

### 5.6 Accounts and settings (cross-cutting)
- **FR-6.1** Guest use without login (chat, map, Academy).
- **FR-6.2** Optional login (Google or email OTP) for uploads, saved locations, progress and alert subscriptions.
- **FR-6.3** Saved locations ("Home", "College", "Farm") with an alert banner on open.
- **FR-6.4** Units (°C/°F, km/h, mm), language and persona preferences.

## 6. Non-functional requirements

| ID | Category | Requirement |
|---|---|---|
| NFR-1 | **Accuracy** | 0 numeric hallucinations on the evaluation set. 100% of answers cite a source. |
| NFR-2 | **Latency** | First token ≤ 2 s, full answer ≤ 6 s (p90). Map flyTo starts ≤ 300 ms after the map action arrives. |
| NFR-3 | **Freshness** | Forecasts ≤ 3 h old. Alerts ≤ 10 min old. The UI shows the "data as of" time. |
| NFR-4 | **Availability** | Demo-grade: graceful degradation. If the weather API is down, serve the cache with a staleness warning. |
| NFR-5 | **Performance** | Map at ≥ 30 FPS on a mid-range laptop GPU, with auto-degrade on weak devices. |
| NFR-6 | **Scalability** | Architecture supports horizontal scaling. The demo target is 100 concurrent users. |
| NFR-7 | **Security** | API keys server-side only, upload validation, rate limiting, no PII in logs. |
| NFR-8 | **Privacy** | EXIF stripped, faces and plates blurred, coarse public location, explicit consent on upload. |
| NFR-9 | **Accessibility** | WCAG AA contrast, keyboard navigation, screen-reader text for map cards, captions on lessons. |
| NFR-10 | **Responsiveness** | Desktop first. On mobile, the chat and map stack and swipe. |
| NFR-11 | **Compliance** | Respect source licences and attribution (Open-Meteo CC BY 4.0, IMD attribution, map provider terms). |
| NFR-12 | **Safety** | Never contradict or downplay an official alert. For life-threatening alerts, always show the official instruction text verbatim. |

## 7. Success metrics

### Hackathon (demo) metrics
- The grounding evaluation set (50 curated Q&A) scores ≥ 95% correct, with 0 hallucinated numbers.
- The live demo covers 5 scripted scenarios end to end without failure (see `04_Phase_Plan`).
- Alert match: for 10 test locations under known alerts, 10 of 10 alerts are surfaced.

### Product metrics (post-hackathon)
- The answer-helpfulness thumbs-up rate is ≥ 80%.
- At least 1 photo per active district during rain events.
- Academy lesson completion rate is ≥ 50%.
- 7-day returning users.

## 8. Release plan and phase gates

| Release | Contents | Gate to pass |
|---|---|---|
| R1 (Phase 1) | Ingestion + chat + alerts + citations | Evaluation set ≥ 95%, refusal behaviour verified |
| R2 (Phase 2) | 3D map + map actions + effects + layers + timeline | 5 demo scenarios run smoothly at ≥ 30 FPS |
| R3 (Phase 3) | Upload + moderation + trust score + display | Bad photos (NSFW, indoor, mismatched) are rejected in tests |
| R4 (Phase 4) | Academy with 6 lessons + quizzes + live links | All lessons playable, quiz scoring works |

## 9. Open questions
1. The hackathon duration and judging criteria decide where the MVP cut line falls. See `03_Project_Scope §6`.
2. Can we get IMD API IP-whitelisting in time? If not, Sachet CAP plus Open-Meteo are the primary sources.
3. Map engine choice: Mapbox GL JS v3 (built-in rain/snow/fog, simpler) vs CesiumJS + Google Photorealistic 3D Tiles (more photoreal, heavier). Recommendation in `05_Architecture`.
4. LLM provider and budget (hosted API vs open-source model). This affects multilingual quality and cost.
5. Do we need login for the demo, or is guest-only enough?
