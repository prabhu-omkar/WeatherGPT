# WeatherGPT

Search any city, town or village and get its live weather on a 3D globe: current conditions, the next 24 hours, a 7-day outlook and simple tips for today. The globe flies to the place and shows its weather (rain, snow, fog, clouds, lightning, time-of-day light) for any hour on the timeline.

It is a fully static site (Next.js static export). The site uses no backend, no API key and no AI model. All data comes straight from the browser to free public APIs, so it can be hosted on GitHub Pages.

## Features
- **Search** with autocomplete (Open-Meteo geocoding), quick-pick cities, "use my location", or click anywhere on the globe.
- **Weather panel:** now, feels-like, humidity, wind, current AQI, 24-hour strip, 7-day range bars, sunrise/sunset, rule-based tips.
- **Globe** (desktop): satellite or light map style, real VIIRS cloud imagery, 3D terrain when zoomed in, India-wide temperature / rain / wind / AQI layers, RainViewer radar, a −2 h to +72 h timeline with play, and a Lite mode that turns on by itself on slow graphics. On phones only the panel loads (no map), so it stays fast.

## Data sources (all free, no key)
| What | Source |
|---|---|
| Forecast, current weather | [Open-Meteo](https://open-meteo.com) (CC BY 4.0) |
| Air quality | Open-Meteo Air Quality |
| Place search | Open-Meteo Geocoding |
| Satellite base | EOX Sentinel-2 cloudless |
| Clouds | NASA GIBS (VIIRS true colour, NOAA-20) |
| Instant globe image (`public/globe/`) | NASA Blue Marble |
| Terrain | AWS Terrain Tiles |
| Light map | OpenFreeMap (OSM) |
| Radar | RainViewer |

## Run locally
```bash
cd frontend
npm install
npm run dev            # http://localhost:3000 (npm run dev -- -p 3001 for another port)
npm run lint && npm run typecheck && npm test   # checks (also run before every deploy)
```

## Deploy to GitHub Pages
1. Push this repo to GitHub (the workflow builds on pushes to `main` or `master`).
2. In the repo: **Settings → Pages → Build and deployment → Source: GitHub Actions**.
3. Push (or run the "Deploy to GitHub Pages" workflow by hand). The site appears at `https://<your-username>.github.io/<repo-name>/`.

The workflow (`.github/workflows/deploy.yml`) runs `npm run build` in `frontend/` with `NEXT_PUBLIC_BASE_PATH=/<repo-name>`, and publishes `frontend/out`.

To build the static files yourself: `cd frontend && NEXT_PUBLIC_BASE_PATH=/<repo-name> npm run build`. The site is then in `frontend/out/`.

## Project layout
```
frontend/src/app/page.tsx            page: search panel + globe
frontend/src/components/Search.tsx   autocomplete search box
frontend/src/components/WeatherPanel.tsx  current, hourly, 7-day, tips
frontend/src/components/MapStage.tsx globe, layers, timeline, weather scene
frontend/src/components/MapBoundary.tsx  message shown if the globe cannot start
frontend/src/lib/weather.ts          Open-Meteo calls, tips
frontend/src/lib/net.ts              timeouts, retries, caching
frontend/tests/                      unit tests
frontend/src/lib/scene.ts, fx.ts, wind.ts  weather visuals
frontend/src/lib/cities.ts           124 Indian cities for the India-wide layers
```

History: this started as a hackathon project with a Python backend, a Gemini chat assistant, NDMA alerts and citizen photo uploads. The site no longer uses them. The old code is still in `backend/`, but it is not connected or deployed. The planning documents are still in `docs/`.
