# 05 — Architecture & Tech Stack: WeatherGPT

## 1. High-level architecture

```mermaid
flowchart LR
  subgraph Sources["Reliable data sources"]
    OM[Open-Meteo<br/>forecast · current · AQI · geocoding]
    SA[NDMA Sachet<br/>CAP 1.2 RSS feeds]
    IMD[IMD APIs<br/>if IP-whitelisted]
    RV[RainViewer<br/>past radar tiles]
  end

  subgraph Workers["Ingestion workers (scheduled)"]
    W1[Forecast/current/AQI<br/>hourly]
    W2[Alerts<br/>every 5 min]
    W3[Bulletins/text<br/>3-6x daily]
    W4[Grid builder<br/>per forecast hour]
    W5[Photo pipeline<br/>on upload]
  end

  subgraph Store["Knowledge base"]
    TS[(Postgres + TimescaleDB<br/>+ PostGIS<br/>numeric time-series, alerts, photos)]
    VS[(pgvector<br/>text chunks + metadata)]
    OBJ[(Object storage + CDN<br/>photos, grid textures)]
    RC[(Redis<br/>cache, rate limits)]
  end

  subgraph Backend["FastAPI backend"]
    AG[LLM agent<br/>tool calling]
    GG[Grounding guard]
    API[REST + SSE/WebSocket]
  end

  subgraph Frontend["Next.js frontend"]
    CH[Chat panel]
    MAP[3D map engine<br/>+ effects + layers]
    AC[Weather Academy]
    UP[Photo upload]
  end

  OM --> W1 & W4
  SA --> W2
  IMD --> W3
  W1 & W2 --> TS
  W3 --> VS
  W2 --> VS
  W4 --> OBJ
  W5 --> TS & VS & OBJ
  TS & VS --> AG --> GG --> API
  API <--> CH
  API --> MAP
  RV --> MAP
  OBJ --> MAP
  UP --> W5
  AC <--> API
```

## 2. Grounding design ("answer only from our data")

### 2.1 Why hybrid retrieval
| Data type | Example question | Right retriever |
|---|---|---|
| Numeric time-series (forecast, current, AQI) | "Temp at 4 PM tomorrow in Udupi?" | **SQL by (location, time)**, exact |
| Geospatial (alerts, photos) | "Any alert where I am?" | **PostGIS point-in-polygon / radius** |
| Text (bulletins, alert descriptions, glossary, lessons) | "What did IMD say about the depression?" | **Vector search + metadata filter** |

The LLM can only read data through **tools**. Each tool returns rows with a `source_id`.

### 2.2 Request flow
```
user msg
 → language detect
 → LLM (with tools) decides: geocode → parse_time → get_alerts → get_forecast → (search_knowledge) → (get_photos)
 → draft answer + map_action + cited source_ids
 → Grounding guard:
     1. extract every number/claim (temp, %, mm, km/h, times, alert names)
     2. match each to the tool outputs (tolerance: ±0.5 °C, ±1 mm, exact for alert level)
     3. any unmatched → regenerate once with feedback → still failing → template answer from raw data
 → stream answer + citations + alert box + map_action + photos
```

### 2.3 System prompt rules (summary)
1. Use only facts from tool results in this turn. Never use prior knowledge for current or future weather.
2. If the tools return no data for the requested place or time, say so and suggest what you can answer.
3. Always call `get_alerts` for the resolved location. If alerts exist, lead with them. Never downplay official alerts. Quote the official instruction.
4. Convert probabilities into words using the fixed scale, and mention the number once.
5. Cite the source and issue/run time for every answer.
6. Adapt to the persona and match the user's language.
7. Emit exactly one `show_on_map` call per answer that refers to a place.
8. General science explanations (e.g. "what is a western disturbance") may use `search_knowledge` (Academy/glossary content), and are still cited.

## 3. Data sources

| Source | Use | Access notes |
|---|---|---|
| **Open-Meteo** Forecast API | Hourly/daily forecast up to 16 days, current conditions, 30+ models (ECMWF, GFS, ICON…) with `best_match` | Free for non-commercial use, up to 10,000 calls/day, no API key, **CC BY 4.0 attribution required**. Supports multi-location requests |
| **Open-Meteo** Air Quality & Geocoding APIs | AQI, PM2.5, PM10; place search | Same terms |
| **NDMA Sachet CAP feeds** | Official alerts (IMD, CWC, INCOIS, state authorities) with polygons | National RSS `sachet.ndma.gov.in/cap_public_website/rss/rss_india.xml` plus state feeds (e.g. `rss_karnataka.xml`). Each item links to CAP 1.2 XML. Polygons are (lat,lon) and roughly district-level. **No CORS**, so fetch server-side |
| **IMD APIs** | District warnings, nowcasts, city forecasts | Requires **IP whitelisting** via the IMD API portal. Attribution required. Treat as optional |
| **RainViewer** Weather Maps API | Observed radar tiles for "now" | Past ~2 h at 10-min steps, **max zoom 7**, nowcast discontinued Jan 2026, intended for personal/educational use. Check the terms |
| District boundaries | Alert fallback, map outlines | Open government GeoJSON (Survey of India / datameet) |
| Elevation + satellite imagery | 3D realism | Provided by the map engine (Mapbox terrain-DEM + satellite, or Cesium World Terrain / Google Photorealistic 3D Tiles) |

## 4. 3D map engine: recommendation

| Option | Pros | Cons | Verdict |
|---|---|---|---|
| **Mapbox GL JS v3** | Globe + 3D terrain + satellite out of the box. **Built-in rain and snow effects** (`setRain`/`setSnow`), fog/atmosphere, smooth `flyTo`, custom WebGL/three.js layers, fast to build | Tile usage billing past the free tier, and the rain/snow API is newer/experimental | ✅ **Primary choice for the hackathon** |
| CesiumJS + Google Photorealistic 3D Tiles | The most photoreal (real 3D cities and mountains), a true globe, time-dynamic data | Heavier, no built-in weather particles (build your own), Google tiles need billing | Use for a "close-up city" wow shot if time allows |
| MapLibre GL JS | Open source, no billing | No built-in rain/snow, needs your own terrain tiles | Fallback if billing is a problem |
| deck.gl (on top) | Great for heatmaps, particles, large data | Not a base map | Use with Mapbox for data layers |
| three.js custom layer | Volumetric clouds, lightning, heat shimmer | Custom shader work | Use for advanced effects |

**Effect mapping (Mapbox):**
```js
// rain intensity from precipitation (mm/h)
const r = Math.min(1, mmPerHour / 10);
map.setRain({ density: r, intensity: r, opacity: 0.4 + 0.4*r,
              'vignette': 0.3 + 0.5*r, color: '#a8adbc' });
map.setFog({ range: [0.5, visibilityKm < 2 ? 2 : 10],
             color: aqi > 200 ? '#b9a88a' : '#cfd6df',
             'horizon-blend': 0.2 });
if (snowfall > 0) map.setSnow({ density: Math.min(1, snowfall/3), intensity: 0.8 });
```
*(Check the parameter names against the current Mapbox docs when building.)*

## 5. The `map_action` contract

The LLM calls `show_on_map(action)`. The backend validates it and forwards it to the frontend.

```json
{
  "focus": { "name": "Madikeri, Kodagu", "lat": 12.4244, "lon": 75.7382 },
  "camera": { "zoom": 11, "pitch": 62, "bearing": -20, "style": "cinematic" },
  "time": "2026-10-31T10:00:00+05:30",
  "effects": ["rain"],
  "effect_inputs": { "precip_mm_h": 6.2, "visibility_km": 4, "cloud_pct": 95, "snow_cm_h": 0, "thunder": false },
  "layers": ["precipitation", "alerts"],
  "highlight": { "type": "alert_polygon", "alert_id": "cap-2.49.0.1.356..." },
  "route": [[77.59,12.97],[75.74,12.42]],
  "card": { "show": true }
}
```

Effect inputs always come from the same tool rows the text answer used, so the visuals and the words can't disagree.

## 6. Data model (core tables)

```sql
locations(id, name, alt_names[], lat, lon, district, state, country, geom GEOGRAPHY, population, is_master BOOL)

forecast_hourly(location_id, valid_time TIMESTAMPTZ, run_time TIMESTAMPTZ, model,
  temp_c, feels_c, rh, precip_mm, precip_prob, snow_cm, wind_kmh, wind_dir, gust_kmh,
  cloud_pct, visibility_km, uv, weather_code, source, fetched_at)
  -- Timescale hypertable on valid_time; PK (location_id, valid_time, run_time)

forecast_daily(location_id, date, run_time, tmin, tmax, precip_sum, precip_prob_max, sunrise, sunset, weather_code, source)

aqi_hourly(location_id, valid_time, aqi, pm25, pm10, source)

alerts(id, identifier UNIQUE, sender, event, severity, urgency, certainty, color_level,
  headline, description, instruction, area_desc, geom GEOGRAPHY(MULTIPOLYGON),
  effective, expires, status, raw_xml, source_url, fetched_at)

documents(id, kind['bulletin','alert','glossary','lesson','photo'], text, embedding VECTOR(1024),
  location_ids[], valid_from, valid_to, source, url)

photos(id, user_id, storage_url, thumb_url, geom_public GEOGRAPHY, geom_exact GEOGRAPHY (private),
  taken_at, uploaded_at, labels JSONB, caption, trust_score, status['live','unverified','held','removed','archived'])

ingestion_runs(id, worker, started_at, finished_at, status, rows, error)

academy_progress(user_id, lesson_id, completed_at, quiz_score)
```

## 7. Tech stack

| Layer | Choice | Why |
|---|---|---|
| Frontend | **Next.js (React) + TypeScript + Tailwind** | Fast UI building, SSR for the Academy pages |
| 3D map | **Mapbox GL JS v3** (+ deck.gl, three.js custom layers) | Terrain, globe, built-in weather effects |
| Animations (Academy) | three.js / React Three Fiber, Lottie, SVG + GSAP | Physics diagrams and scenes |
| Backend | **Python FastAPI** | Async, good LLM and geo libraries |
| Scheduler | APScheduler (simple) or Celery Beat + Redis | Auto-indexing jobs |
| DB | **Postgres + TimescaleDB + PostGIS + pgvector** (or Supabase) | One DB for time-series, geo and vectors |
| Cache | Redis | Tool-result cache, rate limits |
| LLM | Any hosted model with reliable tool calling + vision (for photo labelling) | Agent + photo verification |
| Embeddings | Multilingual embedding model (e.g. bge-m3 / multilingual-e5) | English, Hindi and Kannada retrieval |
| Geocoding | Open-Meteo Geocoding + local master table + Nominatim fallback | India-biased resolution |
| Photo safety | NSFW classifier + face/plate detector (e.g. OpenCV/YOLO-based) + the vision LLM | Moderation and privacy |
| Storage | S3-compatible / Supabase Storage / Cloudinary | Photos, grid textures |
| Voice (stretch) | Browser Web Speech API or a Whisper-class STT | Farmer persona |
| Deploy | Vercel (frontend) + Railway/Render/Fly (backend + workers) + managed Postgres | Quick hackathon deploys |
| Monitoring | `/status` page + ingestion_runs table + basic logs | Show freshness to the judges |

## 8. Key API endpoints

| Method | Path | Purpose |
|---|---|---|
| POST | `/api/chat` (SSE stream) | Message → streamed answer, citations, alerts, map_action, photos |
| GET | `/api/alerts?lat&lon` | Active alerts for a point |
| GET | `/api/alerts/india` | All active alerts (map layer, GeoJSON) |
| GET | `/api/grid/{variable}/{valid_time}` | Gridded data texture for map layers |
| GET | `/api/location/{id}/summary` | Card data |
| POST | `/api/photos` | Upload (multipart) |
| GET | `/api/photos?lat&lon&radius&since` | Nearby verified photos |
| GET | `/api/academy/lessons`, `/api/academy/lessons/{id}` | Course content |
| POST | `/api/academy/progress` | Save progress |
| GET | `/api/status` | Ingestion health & freshness |

## 9. Security & compliance checklist
- All third-party keys stay server-side. The frontend gets only a restricted map token, scoped to the domain.
- Rate-limit chat and uploads per IP/session.
- Validate uploads (MIME sniffing, size), re-encode images (this strips payloads and EXIF).
- Store the exact GPS privately and expose only the rounded location.
- Attribution footer: "Weather data by Open-Meteo.com (CC BY 4.0) · Alerts: NDMA Sachet / IMD · Radar: RainViewer · Map: Mapbox, © OpenStreetMap".
- Disclaimer: "WeatherGPT relays official alerts. In an emergency follow instructions from IMD, NDMA and local authorities."

## 10. Reference links
- Open-Meteo: https://open-meteo.com/
- Mapbox GL JS rain effect example: https://docs.mapbox.com/mapbox-gl-js/example/rain/
- Mapbox GL JS snow effect example: https://docs.mapbox.com/mapbox-gl-js/example/snow/
- Mapbox style spec, rain: https://docs.mapbox.com/style-spec/reference/rain.md
- NDMA Sachet CAP feed index: https://sachet.ndma.gov.in/CapFeed
- CAP in the Indian context (feed URLs, polygon notes): https://thejeshgn.com/2025/05/28/common-alerting-protocol-cap-in-the-indian-context/
- IMD API info: https://mausam.imd.gov.in/responsive/apis.php
- RainViewer API transition FAQ: https://rainviewer.com/api/transition-faq.html
