# 04 — Phase-by-Phase Build Plan: WeatherGPT

> Effort is given in **person-days (pd)** so you can map it onto your actual hackathon timeline. Suggested team of 4:
> **A. Backend/Data lead** · **B. AI/LLM lead** · **C. 3D/Frontend lead** · **D. Frontend + Content/Design lead**

---

## Phase 0 — Setup (≈2 pd, everyone, Day 1)

| Task | Owner | Output |
|---|---|---|
| Monorepo: `/frontend` (Next.js), `/backend` (FastAPI), `/workers` (ingestion), `/content` (Academy) | A | Repo + README |
| Get keys: LLM provider, map provider (Mapbox / Cesium ion / Google Map Tiles), image storage | A | `.env.example` |
| Apply for IMD API IP whitelisting (early, it may take time) | A | Request sent |
| Spin up Postgres + PostGIS + TimescaleDB (or Supabase) and Redis | A | DB running |
| Design system: colours, fonts, the alert colour palette (Green/Yellow/Orange/Red), chat and card components | D | Figma/Tailwind tokens |
| Write the 50-question **evaluation set** (questions + expected data source + expected behaviour) | B | `eval/questions.yaml` |

---

## Phase 1 — Grounded Brain (≈14 pd)

### 1A. Data ingestion pipeline (Owner A, ≈5 pd)
1. **Location master table**: load Indian district HQs and the top cities with lat/lon, district, state and population, from the LGD/census list or GeoNames. Add the district boundary GeoJSON.
2. **Forecast worker** (hourly): batch-fetch hourly and daily forecasts (7–16 days) for all master locations from Open-Meteo (multi-location requests). Store as rows `(location_id, valid_time, run_time, variable…)`.
3. **Current and history worker** (hourly): current conditions plus the past 24 h.
4. **Air-quality worker** (hourly): AQI, PM2.5 and PM10.
5. **Alerts worker** (every 5 min): pull the Sachet national and state RSS, follow each item to its CAP 1.2 XML, parse the event, severity, urgency, certainty, area description, **polygon** (swap lat,lon to lon,lat), effective/expires and instruction. Upsert by identifier. Mark expired alerts.
6. **IMD worker** (optional, if whitelisted): district warnings, nowcasts and city forecasts. Otherwise scrape-free fallback: rely on the CAP feed, which carries IMD-originated alerts.
7. **Text indexer**: chunk alert descriptions, bulletins and the glossary, embed them, and upsert into the vector store with metadata `{location_ids, valid_from, valid_to, source}`.
8. **Housekeeping**: TTL expiry, run versioning, retry with backoff, an ingestion health table (`last_success`, `row_count`) shown on an `/status` page.

**Exit:** the `/status` page shows all workers green and data ≤ 1 h old.

### 1B. Retrieval tools and API (Owners A + B, ≈3 pd)
| Tool | Input | Returns |
|---|---|---|
| `geocode(query, near?)` | "Manipal", "near MG Road Bengaluru" | `{name, lat, lon, district, state, confidence, alternatives[]}` |
| `get_forecast(lat, lon, start, end, variables?)` | point + time window | hourly rows + daily summary + provenance |
| `get_current(lat, lon)` | point | latest observation/analysis + provenance |
| `get_alerts(lat, lon)` | point | active CAP/IMD alerts whose polygon contains the point (or whose district matches) |
| `get_aqi(lat, lon, start, end)` | point + window | AQI rows |
| `search_knowledge(query, location?, time?)` | text | top-k chunks (bulletins, glossary, lessons) |
| `get_photos(lat, lon, radius_km, since)` | point | verified photos (Phase 3) |

On-demand: if a point is far from any master location, fetch live, cache it, and add it to the refresh list.

### 1C. Conversational agent (Owner B, ≈5 pd)
1. **System prompt**: role, tone, "use only tool results", citation format, a refusal template, alert-first rule, persona adaptation, language mirroring.
2. **Time parser**: "tonight", "this weekend", "day after tomorrow" → IST windows (a deterministic parser handed to the LLM as a tool, not left to the LLM).
3. **Agent loop**: the LLM with tool calling, max N tool rounds, streaming the final answer.
4. **Grounding guard (post-check)**: extract the numbers and claims from the draft answer and verify each one against the tool outputs, within tolerance. If any fail, regenerate once with the error noted. If it fails again, return a safe template answer built directly from the data.
5. **Answer composer**: plain-language summary → details → advice → alert box → citations → the `map_action` JSON (Phase 2).
6. **Probability wording**: <20% unlikely · 20–40% slight chance · 40–60% possible · 60–80% likely · >80% very likely.
7. **Conversation memory**: last location and time window for follow-ups.
8. **Evaluation harness**: run the 50 questions, auto-score numeric accuracy and citation presence, and report.

### 1D. Chat UI (Owner D, ≈1 pd)
Streaming chat, citation chips, an alert banner, "data as of" stamps, a "did you mean" chip for ambiguous places, suggested question chips, and a "use my location" button.

**Phase 1 exit criteria:** eval ≥ 95%, 0 fabricated numbers, the refusal case works, alerts are surfaced.

---

## Phase 2 — Living Map (≈14 pd)

### 2A. Base 3D scene (Owner C, ≈3 pd)
- Engine set-up (see the `05_Architecture` recommendation): globe projection, satellite imagery style, **3D terrain** (DEM, exaggeration about 1.3–1.5 for drama), atmosphere/fog/sky, sun position from the selected time.
- The initial view is an India overview at a slight pitch. Add a subtle idle rotation.
- Split layout: chat 35% / map 65%, with a resizable divider. Mobile gets tabs.

### 2B. Map action contract and executor (Owners B + C, ≈2 pd)
- Define the `map_action` JSON schema (in `05_Architecture`). The LLM emits it through a dedicated tool call (`show_on_map`).
- The executor queues actions and runs a **cinematic flyTo**: zoom out slightly, travel, then zoom in with pitch and bearing. Duration scales with distance.
- Location card component anchored at the point.

### 2C. Weather effects (Owner C, ≈4 pd)
| Effect | Driven by | Technique |
|---|---|---|
| Rain | precipitation mm/h at the focus point and time | Engine rain particles (density and intensity mapped from mm/h), plus darker sky and fog |
| Snow | snowfall / weather code + temperature | Engine snow particles |
| Fog / haze / smog | visibility (km), AQI | Engine fog range and colour (grey for fog, brownish for smog) |
| Clouds | cloud cover % | Cloud texture layer or volumetric clouds in a custom WebGL/three.js layer |
| Lightning | thunderstorm weather codes | Random light flashes + a brief sky brighten |
| Sun / heat | temperature, UV | Warm colour grade + heat shimmer shader (stretch) |

Effects only run when the camera is focused on a location (zoom ≥ ~8). At the India/world view, show the data layers instead.

### 2D. Data layers (Owners A + C, ≈4 pd)
- **Backend tile/grid service**: pre-compute gridded fields (temperature, precipitation, wind u/v, cloud) over India at ~0.25° from batch forecasts. Serve them as PNG-encoded data textures or GeoJSON per forecast hour.
- **Temperature heatmap**: colour ramp, smooth interpolation.
- **Wind particles**: GPU particle streamlines from the u/v texture.
- **Precipitation**: forecast precipitation layer (future) plus RainViewer radar (past ~2 h, zoom ≤ 7) for "now".
- **Alert polygons**: CAP polygons filled with the severity colour, pulsing outline, click for details.
- **AQI**: circle markers or heatmap.
- **Layer panel**: toggle chips.

### 2E. Timeline and interactions (Owner D, ≈1 pd)
- A scrubber from −2 h to +72 h with a play button. Changing the time updates layers, effects, the sun and cards.
- Click on the map → reverse geocode → chat query "Weather at {place}".

**Phase 2 exit criteria:** all 5 demo scenarios (below) run smoothly at ≥ 30 FPS.

---

## Phase 3 — Ground Truth (≈8 pd)

### 3A. Upload flow (Owner D, ≈2 pd)
- An "Upload what you see" floating button → camera/gallery → preview → location (EXIF → GPS → pin) → optional tag (rain, flood, fog, clear, storm, hail, snow) and caption → consent checkbox → submit.
- Status: "Checking…" → "Live ✓" or "Couldn't verify".

### 3B. Processing pipeline (Owners A + B, ≈4 pd)
1. Validate the type and size and extract EXIF (GPS, DateTimeOriginal). Reject if older than 3 h (for live).
2. Safety model: NSFW/violence → reject.
3. Vision LLM prompt: "Is this an outdoor photo showing current weather? Label: condition, intensity, visible hazards (waterlogging, fallen trees), time of day. JSON." → reject if not weather.
4. **Trust score** = f(vision label vs forecast/radar at the place and time, EXIF presence, distance between EXIF GPS and the claimed location, user history). Score > 0.7: auto-publish. Between 0.4 and 0.7: publish marked "unverified". Below 0.4: hold for moderation.
5. Privacy: face and plate detection → blur. Strip EXIF. Generate a thumbnail. Round the public location.
6. Store in object storage + CDN. Write the metadata row with PostGIS geography. Embed the caption and labels into the vector store.
7. Expiry: drop out of the live view after 6 h and stay in the archive.

### 3C. Display (Owners C + D, ≈2 pd)
- `get_photos` tool → the chat answer includes a photo carousel: "📸 3 recent photos near you".
- Map photo pins (clustered), with a popup showing the image, time ago, label and a verified badge.
- The chatbot can mention reports: "2 people near Kankanady reported waterlogging 40 min ago."
- A report button and an admin page listing held or flagged photos with approve/remove.

**Phase 3 exit criteria:** upload to visible in ≤ 30 s, and the bad-photo test set is rejected.

---

## Phase 4 — Weather Academy (≈10 pd)

### 4A. Course shell (Owner D, ≈2 pd)
- A `/learn` page with a module grid, lesson page layout (visual stage + narration/captions + takeaways + quiz), progress bar, badges, and progress stored in localStorage or the DB.
- Lesson content in MDX/JSON under `/content/academy/` so it's easy to author.

### 4B. Lesson visuals (Owners C + D, ≈6 pd, ~1 pd per lesson)
| Lesson | Visual concept | Interactive "Try it" |
|---|---|---|
| How Clouds & Rain Form | Animated air parcel rising, cooling, condensing, droplets growing | Slider: humidity/temperature → when a cloud forms |
| The Indian Monsoon | 3D India: summer heating low over the land, high over the sea, moisture-laden SW winds (wind particles), onset line advancing from Kerala by date | Scrub the month (May→Oct) to watch onset and withdrawal |
| Thunderstorms & Lightning | Cross-section of a cumulonimbus: updrafts, ice collisions, charge layers, a lightning strike | Toggle "updraft strength", plus a lightning safety checklist |
| Tropical Cyclones | 3D Bay of Bengal: warm sea → convection → spiral bands → eye; a past cyclone track replayed | Slider: sea temperature / wind shear → intensity |
| Western Disturbances | Globe: a trough moving from the Mediterranean → Himalaya, with snow in J&K/HP and rain in the plains | Play the winter timeline |
| Reading a Forecast & Alerts | Annotated real forecast card, a PoP explainer, IMD colour codes, a CAP alert anatomy | "Decide": given a forecast, pick the action |

Reuse the Phase-2 map engine (camera scripts + layers + effects) for the geographic lessons. Use SVG/Canvas/Lottie or three.js scenes for the physics lessons.

### 4C. Smart integration (Owner B, ≈2 pd)
- Quiz engine (MCQ + explanation). Index lesson content into the vector store for the in-lesson tutor and for chatbot answers.
- **Learn from today**: a rule engine maps live alerts and conditions to lessons (cyclone alert → Cyclones lesson, heavy rain in the Ghats → Orographic Rain). Shown as a banner on `/learn` and as a chat suggestion.

**Phase 4 exit criteria:** the MVP lessons play end to end, the quizzes score, and one live link triggers.

---

## Integration, testing and demo prep (≈4 pd, everyone)
- End-to-end test on the actual demo laptop and network. Test GPU performance early (Day 3–4, not the last day).
- Load test: 50–100 concurrent chats.
- **Replay mode**: pre-recorded real past alerts and a rainy day dataset (labelled "Replay") in case demo-day weather is calm.
- Pre-warm caches for the demo locations.
- Record a backup demo video.

### Demo script (5 scenarios, ~4 minutes)
1. **"Will it rain in Manipal at 5 PM today?"** → plain answer + citations → the map flies from India to Manipal with 3D Western Ghats and the rain effect. *(Phase 1+2)*
2. **"Show me what the weather will be like in Gulmarg tomorrow morning"** → flies to the Himalaya, snow effect, timeline set to 06:00. *(Phase 2)*
3. **"Are there any alerts for Chennai?"** → official alert banner + "what to do" + red/orange polygon on the map (live or replay). *(Phase 1+2)*
4. **"How's it looking in Mangaluru right now?"** → forecast + a carousel of citizen photos uploaded minutes ago (a teammate uploads live on stage). *(Phase 3)*
5. **"Why does Delhi get fog in winter?"** → explanation + the Fog & Smog lesson link → open the Academy lesson and run the interactive. *(Phase 4)*
6. Bonus: **"What's the weather on 15 December?"** → the bot politely refuses (beyond the forecast horizon). This shows grounding.

---

## Effort summary

| Phase | Person-days | Main owners |
|---|---|---|
| 0 Setup | 2 | All |
| 1 Grounded Brain | 14 | A, B |
| 2 Living Map | 14 | C, A |
| 3 Ground Truth | 8 | A, B, D |
| 4 Weather Academy | 10 | D, C |
| Integration + demo | 4 | All |
| **Total** | **≈52 pd** | ≈13 days for a team of 4 |

**For a 24–48 h hackathon:** build only the MVP cut line (`03_Project_Scope §6`) and pre-build what the rules allow before the event. Priority order: 1A → 1C → 2A → 2B → 2C (rain/snow/fog) → 1D → 3A/3B (simple) → 4 (3 lessons).
