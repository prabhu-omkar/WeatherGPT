"use client";

import "maplibre-gl/dist/maplibre-gl.css";

import type { Point } from "geojson";
import { Pause, Play } from "lucide-react";
import maplibregl, { type GeoJSONSource, type Map as MLMap, type RasterTileSource, type StyleSpecification } from "maplibre-gl";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import { MapUnavailable } from "@/components/MapBoundary";
import { WeatherFx } from "@/lib/fx";
import { type HourRow, LIGHT_TINT, lightFor, sceneFor, skyFor } from "@/lib/scene";
import { compass, type Field, fieldAt, type Forecast, getIndiaAqi, getIndiaField, haversine, isoDate, weekday } from "@/lib/weather";
import { WindLayer } from "@/lib/wind";

const INDIA: [number, number] = [80.5, 22.5];
const PANEL = 452; // floating search panel width + margin
const TERRAIN_ZOOM = 5; // DEM tiles (terrain + hillshade) are only fetched from here on

/* Free, keyless tiles: EOX Sentinel-2 cloudless, OpenFreeMap (OSM vector), AWS terrain (Terrarium). */
const TERRAIN = {
  type: "raster-dem" as const,
  tiles: ["https://s3.amazonaws.com/elevation-tiles-prod/terrarium/{z}/{x}/{y}.png"],
  encoding: "terrarium" as const,
  tileSize: 256,
  maxzoom: 13,
};
const FONT = ["Noto Sans Bold"];

/** Small world tiles shipped with the site: the globe is painted at once, and sharp imagery loads over it. */
const LOCAL_TILES = `${typeof window === "undefined" ? "" : window.location.origin}${process.env.NEXT_PUBLIC_BASE_PATH ?? ""}/globe/{z}/{x}/{y}.jpg`;

const LITE = "wgpt:lite";
const readLite = () => {
  try {
    return localStorage.getItem(LITE);
  } catch {
    return null;
  }
};
const savedLite = () => readLite() === "1";
const liteWasChosen = () => readLite() !== null;
const SLOW_FPS = 15;

// default is 16: leave room on slow connections for search and forecast requests
maplibregl.setMaxParallelImageRequests(8);

const reducedMotion = () => window.matchMedia("(prefers-reduced-motion: reduce)").matches;

const STYLES: Record<"satellite" | "map", StyleSpecification | string> = {
  satellite: {
    version: 8,
    glyphs: "https://tiles.openfreemap.org/fonts/{fontstack}/{range}.pbf",
    sources: {
      instant: { type: "raster", tiles: [LOCAL_TILES], tileSize: 256, maxzoom: 2, attribution: "Blue Marble: NASA" },
      base: {
        type: "raster",
        tiles: ["https://tiles.maps.eox.at/wmts/1.0.0/s2cloudless-2021_3857/default/g/{z}/{y}/{x}.jpg"],
        tileSize: 256,
        maxzoom: 15,
        attribution: '<a href="https://s2maps.eu">Sentinel-2 cloudless</a> by EOX (CC BY-NC-SA 4.0)',
      },
    },
    layers: [
      { id: "bg", type: "background", paint: { "background-color": "#0b1020" } },
      { id: "instant", type: "raster", source: "instant", maxzoom: 6, paint: { "raster-fade-duration": 0 } },
      { id: "base", type: "raster", source: "base", paint: { "raster-saturation": 0.08, "raster-contrast": 0.08, "raster-fade-duration": 200 } },
    ],
  },
  // light editorial basemap matching the UI (OpenFreeMap, OSM data)
  map: "https://tiles.openfreemap.org/styles/positron",
};
type StyleName = keyof typeof STYLES;

type LayerKey = "clouds" | "radar" | "temperature" | "precipitation" | "wind" | "aqi";
const LAYER_LABEL: Record<LayerKey, string> = {
  clouds: "Clouds",
  radar: "Radar",
  temperature: "Temperature",
  precipitation: "Rain",
  wind: "Wind",
  aqi: "AQI",
};

export interface Focus {
  key: number;
  name: string;
  lat: number;
  lon: number;
}

export function MapStage({
  focus,
  forecast,
  onPick,
}: {
  focus: Focus | null;
  forecast: Forecast | null;
  onPick: (lat: number, lon: number) => void;
}) {
  const container = useRef<HTMLDivElement>(null);
  const windCanvas = useRef<HTMLCanvasElement>(null);
  const fxCanvas = useRef<HTMLCanvasElement>(null);
  const mapRef = useRef<MLMap | null>(null);
  const windRef = useRef<WindLayer | null>(null);
  const fxRef = useRef<WeatherFx | null>(null);
  const markerRef = useRef<maplibregl.Marker | null>(null);
  const spinning = useRef(true);
  const styleRef = useRef<StyleName>("satellite");
  const onPickRef = useRef(onPick);

  const [failed, setFailed] = useState(false); // no WebGL on this device
  const [loaded, setLoaded] = useState(false); // first paint of the globe (for the fade-in)
  const [ready, setReady] = useState(false); // current style + our layers are in place
  const [styleName, setStyleName] = useState<StyleName>("satellite");
  const [layers, setLayers] = useState<Record<LayerKey, boolean>>({
    clouds: true,
    radar: false,
    temperature: false,
    precipitation: true,
    wind: false,
    aqi: false,
  });
  const [lite, setLite] = useState(savedLite);
  const autoLite = useRef(!liteWasChosen()); // may we switch Lite on by ourselves?
  const [field, setField] = useState<Field | null>(null);
  const [aqiField, setAqiField] = useState<Awaited<ReturnType<typeof getIndiaAqi>> | null>(null);
  const [t, setT] = useState<number>(() => Math.floor(Date.now() / 1000));
  const [playing, setPlaying] = useState(false);
  const [flash, setFlash] = useState(false);
  const [zoom, setZoom] = useState(2.6);

  useEffect(() => {
    onPickRef.current = onPick;
  }, [onPick]);

  // ---------------------------------------------------------------- init
  useEffect(() => {
    if (!container.current || mapRef.current) return;
    let map: MLMap;
    try {
      map = new maplibregl.Map({
        container: container.current,
        style: STYLES[styleRef.current],
        center: INDIA,
        zoom: 2.6,
        pitch: 0,
        maxPitch: 80,
        // fewer pixels to fill on hi-dpi screens = faster first paint and smoother spin
        pixelRatio: Math.min(window.devicePixelRatio || 1, 1.5),
        maxTileCacheSize: 300,
        refreshExpiredTiles: false,
        fadeDuration: 150,
        attributionControl: { compact: true, customAttribution: "Weather: Open-Meteo (CC BY 4.0)" },
      });
    } catch {
      setFailed(true); // the forecast panel keeps working without the globe
      return;
    }
    mapRef.current = map;
    if (window.innerWidth >= 768) map.setPadding({ left: PANEL, right: 0, top: 0, bottom: 90 });
    map.addControl(new maplibregl.NavigationControl({ visualizePitch: true }), "bottom-right");

    // custom sources/layers are added on every style load (style switch wipes them)
    map.on("style.load", () => {
      map.setProjection({ type: "globe" });
      addDataLayers(map);
      setReady(true);
    });
    // reveal the globe as soon as its first tiles are drawn, not after every last tile has arrived
    let revealed = false;
    const reveal = () => {
      if (revealed) return;
      revealed = true;
      setLoaded(true);
      container.current?.querySelector(".maplibregl-ctrl-attrib")?.classList.remove("maplibregl-compact-show");
    };
    map.once("load", reveal);
    map.on("sourcedata", function onBase(e) {
      if (e.sourceId === "instant" && e.tile && map.isSourceLoaded("instant")) {
        map.off("sourcedata", onBase);
        reveal();
      }
    });
    // A missing tile is normal for map services. Without this listener every one is printed as an error.
    let checkingClouds = false;
    map.on("error", (e) => {
      if ((e as { sourceId?: string }).sourceId !== "viirs" || checkingClouds) return;
      checkingClouds = true; // check once: is the whole day missing, or did one tile just fail?
      latestCloudDay().then((day) => {
        const src = map.getSource("viirs") as RasterTileSource | undefined;
        if (day && day !== cloudDay(0)) src?.setTiles([cloudTiles(day)]);
      });
    });
    const revealTimer = setTimeout(reveal, 4000);

    map.on("zoomend", () => setZoom(map.getZoom()));
    map.on("click", (e) => {
      const p = e.lngLat.wrap(); // the spinning globe can report longitudes beyond ±180
      onPickRef.current(p.lat, p.lng);
    });

    const stopSpin = () => (spinning.current = false);
    map.on("mousedown", stopSpin);
    map.on("touchstart", stopSpin);
    map.on("wheel", stopSpin);

    // slow idle rotation until the user or a search takes the camera; paused while the tab is hidden
    if (reducedMotion()) spinning.current = false;
    const DEG_PER_SEC = 5;
    let spinRaf = 0;
    let last = 0;
    let ease = 0;
    const spin = (now: number) => {
      if (!spinning.current) return;
      const dt = last ? Math.min(0.05, (now - last) / 1000) : 0;
      last = now;
      if (!document.hidden && map.getZoom() <= 5 && !map.isMoving()) {
        ease = Math.min(1, ease + dt * 1.2);
        const c = map.getCenter();
        map.jumpTo({ center: [c.lng + DEG_PER_SEC * dt * ease, c.lat] });
      }
      spinRaf = requestAnimationFrame(spin);
    };
    // start spinning only once the first tiles are on screen, so the spin doesn't compete with loading
    map.once("idle", () => (spinRaf = requestAnimationFrame(spin)));

    if (windCanvas.current) windRef.current = new WindLayer(map, windCanvas.current);
    if (fxCanvas.current) fxRef.current = new WeatherFx(fxCanvas.current);
    return () => {
      cancelAnimationFrame(spinRaf);
      clearTimeout(revealTimer);
      windRef.current?.destroy();
      fxRef.current?.destroy();
      map.remove();
      mapRef.current = null;
    };
  }, []);

  // ---------------------------------------------------------------- terrain only when zoomed into a region
  const terrainOn = !lite && zoom >= TERRAIN_ZOOM;
  useEffect(() => {
    if (!ready) return;
    mapRef.current!.setTerrain(terrainOn ? { source: "dem", exaggeration: 1.6 } : null);
  }, [ready, terrainOn]);

  // ---------------------------------------------------------------- India-wide data: fetched after the globe is idle
  const needField = layers.precipitation || layers.temperature || layers.wind || zoom >= 4.5;
  useEffect(() => {
    if (!loaded || field || !needField) return;
    const map = mapRef.current!;
    const go = () => getIndiaField().then(setField).catch(() => undefined);
    if (map.loaded()) go();
    else map.once("idle", go);
  }, [loaded, field, needField]);

  useEffect(() => {
    if (!loaded || aqiField || !layers.aqi) return;
    getIndiaAqi().then(setAqiField).catch(() => undefined);
  }, [loaded, aqiField, layers.aqi]);

  // radar tiles are only requested when the layer is switched on
  useEffect(() => {
    if (!ready || !layers.radar) return;
    addRadar(mapRef.current!);
  }, [ready, layers.radar]);

  // ---------------------------------------------------------------- layer visibility
  useEffect(() => {
    if (!ready) return;
    const map = mapRef.current!;
    const vis = (id: string, on: boolean) => map.getLayer(id) && map.setLayoutProperty(id, "visibility", on ? "visible" : "none");
    vis("sat-clouds", layers.clouds);
    vis("radar", layers.radar);
    vis("temp-field", layers.temperature);
    vis("rain-field", layers.precipitation);
    vis("aqi-field", layers.aqi);
    if (layers.wind && !lite) windRef.current?.start();
    else windRef.current?.stop();
  }, [ready, layers, lite]);

  // ---------------------------------------------------------------- values at time t
  useEffect(() => {
    if (!ready || !field) return;
    const fc = fieldAt(field, aqiField, t);
    (mapRef.current?.getSource("points") as GeoJSONSource | undefined)?.setData(fc);
    windRef.current?.setStations(
      fc.features.map((f) => {
        const [lon, lat] = (f.geometry as Point).coordinates;
        const p = f.properties as { wind_kmh: number; wind_dir: number };
        return { lon, lat, speed: p.wind_kmh, dir: p.wind_dir };
      }),
    );
  }, [ready, field, aqiField, t]);

  // ---------------------------------------------------------------- fly to the searched place
  useEffect(() => {
    if (!ready || !focus) return;
    const map = mapRef.current!;
    spinning.current = false;
    const from = map.getCenter();
    const km = haversine(from.lat, from.lng, focus.lat, focus.lon);
    const camera = { center: [focus.lon, focus.lat] as [number, number], zoom: 9.5, pitch: lite ? 30 : 62, bearing: -15 };
    if (reducedMotion()) map.jumpTo(camera);
    else map.flyTo({
      ...camera,
      curve: 1.6,
      speed: 0.9,
      duration: Math.min(7000, 2200 + km * 1.1),
      essential: true,
    });
    markerRef.current?.remove();
    const el = document.createElement("div");
    el.className = "focus-marker";
    markerRef.current = new maplibregl.Marker({ element: el }).setLngLat([focus.lon, focus.lat]).addTo(map);
    // `lite` read at fly time only; toggling it shouldn't re-fly
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [ready, focus]);

  // slow graphics: measure the frame rate once the camera has landed, and fall back to Lite mode
  useEffect(() => {
    if (!ready || !focus || lite || !autoLite.current) return;
    const map = mapRef.current!;
    let raf = 0;
    const measure = () => {
      let frames = 0;
      const start = performance.now();
      const tick = (now: number) => {
        if (document.hidden) return; // background tabs are throttled, so the number would be wrong
        frames++;
        if (now - start < 2500) raf = requestAnimationFrame(tick);
        else if ((frames * 1000) / (now - start) < SLOW_FPS && autoLite.current) setLite(true);
      };
      raf = requestAnimationFrame(tick);
    };
    map.once("moveend", measure);
    return () => {
      map.off("moveend", measure);
      cancelAnimationFrame(raf);
    };
  }, [ready, focus, lite]);

  // Lite also draws fewer pixels
  useEffect(() => {
    if (ready) mapRef.current!.setPixelRatio(lite ? 1 : Math.min(window.devicePixelRatio || 1, 1.5));
  }, [ready, lite]);

  // jump the timeline to "now" for a newly loaded forecast
  useEffect(() => {
    if (!forecast) return;
    const best = nearestHour(forecast.hours, forecast.now);
    if (best) setT(best.t);
  }, [forecast]);

  // ---------------------------------------------------------------- scene
  const row = useMemo(() => (forecast ? nearestHour(forecast.hours, t) : null), [forecast, t]);
  const sun = useMemo(() => (forecast && row ? forecast.sun[isoDate(row.t, forecast.timezone)] : undefined), [forecast, row]);
  const scene = useMemo(() => sceneFor(row, lightFor(t, sun)), [row, t, sun]);
  const local = zoom >= 6.5 && !!row;

  useEffect(() => {
    fxRef.current?.set(scene.fx, local && !lite);
    if (ready) mapRef.current!.setSky(skyFor(scene.light, local ? scene.fog : 0));
  }, [ready, scene, local, lite]);

  // lightning: irregular double-flashes while a thunderstorm hour is in view
  useEffect(() => {
    if (!scene.lightning || lite || !local || reducedMotion()) return;
    let alive = true;
    const strike = () => {
      if (!alive) return;
      setFlash(true);
      setTimeout(() => setFlash(false), 70);
      setTimeout(() => alive && setFlash(true), 160);
      setTimeout(() => setFlash(false), 230 + Math.random() * 120);
      setTimeout(strike, 2200 + Math.random() * 5000);
    };
    const id = setTimeout(strike, 900);
    return () => {
      alive = false;
      clearTimeout(id);
    };
  }, [scene.lightning, lite, local]);

  // ---------------------------------------------------------------- timeline
  const hours = useMemo(() => {
    if (forecast?.hours.length) return forecast.hours.map((h) => h.t);
    if (field?.[0]?.time.length) return field[0].time;
    const now = Math.floor(Date.now() / 1000);
    const base = now - (now % 3600) - 2 * 3600;
    return Array.from({ length: 75 }, (_, i) => base + i * 3600);
  }, [forecast, field]);
  const idx = Math.max(0, hours.findIndex((h) => h >= t - 1800));

  useEffect(() => {
    if (!playing) return;
    const iv = setInterval(() => {
      setT((cur) => {
        const i = hours.findIndex((h) => h >= cur - 1800);
        return hours[(i + 1) % hours.length];
      });
    }, 650);
    return () => clearInterval(iv);
  }, [playing, hours]);

  const tz = forecast?.timezone ?? "Asia/Kolkata";
  const label = useCallback(
    (ts: number) => new Date(ts * 1000).toLocaleString("en-IN", { timeZone: tz, weekday: "short", hour: "numeric", hour12: true }),
    [tz],
  );
  // first hour of each day (works for half-hour time zones too)
  const dayTicks = useMemo(() => hours.filter((h, i) => i === 0 || isoDate(h, tz) !== isoDate(hours[i - 1], tz)), [hours, tz]);

  function switchStyle(k: StyleName) {
    if (k === styleRef.current || !mapRef.current) return;
    styleRef.current = k;
    setStyleName(k);
    setReady(false);
    mapRef.current.setStyle(STYLES[k]);
  }

  if (failed) return <MapUnavailable />;

  const tint = LIGHT_TINT[local ? scene.light : "day"];

  return (
    <div className="relative h-full w-full overflow-hidden bg-[#0b1020]">
      {/* h-full, not absolute: maplibre CSS forces position:relative on this node */}
      <div className={`h-full w-full transition-opacity duration-700 ${loaded ? "opacity-100" : "opacity-0"}`}>
        {/* maplibre adds its own classes to this node, so React must not own its className */}
        <div ref={container} className="h-full w-full" />
      </div>
      {!loaded && <GlobeLoader />}
      {/* time-of-day grade, haze and weather particles sit above the map */}
      <div
        className="pointer-events-none absolute inset-0 transition-[opacity,background-color] duration-1000"
        style={{ backgroundColor: tint.color, opacity: tint.opacity, mixBlendMode: tint.blend as React.CSSProperties["mixBlendMode"] }}
      />
      <div
        className="pointer-events-none absolute inset-0 transition-opacity duration-1000"
        style={{ background: "linear-gradient(to bottom, rgba(226,229,232,0.95), rgba(226,229,232,0.55) 55%, rgba(226,229,232,0.25))", opacity: local ? scene.fog : 0 }}
      />
      <canvas ref={fxCanvas} className="pointer-events-none absolute inset-0 h-full w-full" />
      <canvas ref={windCanvas} className="pointer-events-none absolute inset-0 transition-opacity duration-500" style={{ opacity: 0 }} />
      <div className={`pointer-events-none absolute inset-0 bg-white transition-opacity duration-75 ${flash ? "opacity-50" : "opacity-0"}`} />
      <div
        className="pointer-events-none absolute inset-0 transition-opacity duration-1000"
        style={{
          background: "radial-gradient(circle at 88% 8%, rgba(255,196,140,0.55), rgba(255,140,80,0.12) 28%, transparent 55%)",
          mixBlendMode: "screen",
          opacity: local && (scene.light === "dawn" || scene.light === "dusk") ? 1 : 0,
        }}
      />
      <div className="pointer-events-none absolute inset-0 shadow-[inset_0_0_220px_rgba(0,0,0,0.45)]" />
      <div className="grain pointer-events-none absolute inset-0 opacity-[0.025] " />

      {/* layers + style */}
      <div className="float-card absolute top-4 hidden flex-wrap items-center gap-0.5 rounded-full p-1 md:flex" style={{ left: PANEL }}>
        {(Object.keys(LAYER_LABEL) as LayerKey[]).map((k) => (
          <button
            key={k}
            onClick={() => setLayers((l) => ({ ...l, [k]: !l[k] }))}
            aria-pressed={layers[k]}
            className={`rounded-full px-3 py-1.5 text-[12.5px] transition ${layers[k] ? "bg-white text-[#0a1024]" : "text-ink-2 hover:bg-white/10"}`}
          >
            {LAYER_LABEL[k]}
          </button>
        ))}
        <span className="mx-1 h-4 w-px bg-white/15" />
        <button
          onClick={() => {
            autoLite.current = false; // the user's choice wins from now on
            try {
              localStorage.setItem(LITE, lite ? "0" : "1");
            } catch {
              /* ignore */
            }
            setLite(!lite);
          }}
          title="Lite mode: no 3D terrain, particles or wind. Turns on by itself when the graphics are slow."
          aria-pressed={lite}
          className={`rounded-full px-3 py-1.5 text-[12.5px] transition ${lite ? "bg-signal text-[#0a1024]" : "text-ink-2 hover:bg-white/10"}`}
        >
          Lite
        </button>
      </div>

      {/* base map style, kept apart from the weather layers */}
      <div className="float-card absolute right-4 top-4 hidden items-center gap-0.5 rounded-full p-1 md:flex" role="group" aria-label="Map style">
        {(Object.keys(STYLES) as StyleName[]).map((k) => (
          <button
            key={k}
            onClick={() => switchStyle(k)}
            aria-pressed={styleName === k}
            className={`rounded-full px-3 py-1.5 text-[12.5px] capitalize transition ${styleName === k ? "bg-white text-[#0a1024]" : "text-ink-2 hover:bg-white/10"}`}
          >
            {k}
          </button>
        ))}
      </div>

      {layers.temperature && (
        <div className="float-card absolute bottom-[112px] hidden rounded-2xl px-3 py-2 text-[11px] text-ink-2 md:block" style={{ left: PANEL + 110 }}>
          <div className="h-1.5 w-52 rounded-full" style={{ background: "linear-gradient(90deg,#5e4fa2,#3288bd,#66c2a5,#abdda4,#fee08b,#fdae61,#f46d43,#d53e4f)" }} />
          <div className="mt-1 flex justify-between">
            <span>−10°</span>
            <span>18°</span>
            <span>42°C</span>
          </div>
        </div>
      )}

      {/* timeline */}
      <div className="float-card absolute bottom-4 right-4 hidden rounded-[22px] px-4 pb-2.5 pt-3 md:block" style={{ left: PANEL }}>
        <div className="flex items-center gap-4">
          <button
            onClick={() => setPlaying((p) => !p)}
            aria-label={playing ? "Pause forecast" : "Play forecast"}
            className="flex h-10 w-10 flex-none items-center justify-center rounded-full bg-white text-[#0a1024] shadow-[0_0_24px_color-mix(in_srgb,var(--accent)_50%,transparent)] transition hover:scale-105"
          >
            {playing ? <Pause size={15} fill="currentColor" /> : <Play size={15} fill="currentColor" className="ml-0.5" />}
          </button>
          <div className="min-w-0 flex-1">
            <input
              type="range"
              min={0}
              max={hours.length - 1}
              value={idx}
              onChange={(e) => {
                setPlaying(false);
                setT(hours[Number(e.target.value)]);
              }}
              className="scrub w-full"
              aria-label="Forecast time"
            />
            <div className="relative h-4 text-[11px] text-muted">
              {dayTicks.map((h) => (
                <span key={h} className="absolute" style={{ left: `${(hours.indexOf(h) / Math.max(hours.length - 1, 1)) * 100}%` }}>
                  {weekday(h, tz)}
                </span>
              ))}
            </div>
          </div>
          <div className="w-[190px] flex-none pr-6 text-right">
            <div className="display text-[22px] font-light leading-tight text-ink">
              {row ? `${Math.round(row.temp_c ?? 0)}° ` : ""}
              <span className="text-ink-2">{label(hours[idx] ?? t)}</span>
            </div>
            <div className="truncate text-[11.5px] text-muted">
              {row ? `${(row.condition ?? "").replace(/^./, (c) => c.toUpperCase())}${(row.precip_prob ?? 0) >= 20 ? `, ${Math.round(row.precip_prob ?? 0)}% rain` : ""}, wind ${Math.round(row.wind_kmh ?? 0)} ${compass(row.wind_dir)}` : "Search a place to see its hours"}
            </div>
          </div>
        </div>
      </div>

      {loaded && (
        <div className="float-card pointer-events-none absolute bottom-[108px] right-14 hidden rounded-full px-3 py-1 text-[11.5px] text-ink-2 md:block">
          Click anywhere for its weather
        </div>
      )}
    </div>
  );
}

function GlobeLoader() {
  return (
    <div className="pointer-events-none absolute inset-0 flex items-center justify-center md:pl-[452px]">
      <div className="globe-loader" aria-label="Loading globe" />
    </div>
  );
}

/** Day of the cloud image. 30 h back, so that the satellite's daily pass is complete. */
const cloudDay = (stepsBack: number) => new Date(Date.now() - (30 + 24 * stepsBack) * 3600_000).toISOString().slice(0, 10);
const cloudTiles = (day: string) =>
  `https://gibs.earthdata.nasa.gov/wmts/epsg3857/best/VIIRS_NOAA20_CorrectedReflectance_TrueColor/default/${day}/GoogleMapsCompatible_Level9/{z}/{y}/{x}.jpg`;

async function latestCloudDay(): Promise<string | null> {
  for (let back = 0; back < 4; back++) {
    const day = cloudDay(back);
    const res = await fetch(cloudTiles(day).replace("{z}/{y}/{x}", "0/0/0")).catch(() => null);
    if (res?.ok) return day;
  }
  return null;
}

/** Our data layers, added on top of whichever base style is active. */
function addDataLayers(map: MLMap) {
  // Real clouds: NASA GIBS VIIRS true colour (NOAA-20), latest complete daily pass. Visible on the
  // globe, fading out as you zoom in. The layer's maxzoom stops tile requests once it's invisible.
  map.addSource("viirs", {
    type: "raster",
    tiles: [cloudTiles(cloudDay(0))],
    tileSize: 512, // soft imagery: a quarter of the requests
    maxzoom: 6,
    attribution: "Clouds: NASA GIBS / VIIRS",
  });
  map.addLayer({
    id: "sat-clouds",
    type: "raster",
    source: "viirs",
    maxzoom: 7,
    paint: { "raster-opacity": ["interpolate", ["linear"], ["zoom"], 3.5, 0.92, 5.5, 0.55, 7, 0], "raster-contrast": 0.1, "raster-fade-duration": 400 },
  });
  // terrain + hillshade (separate DEM sources, as maplibre recommends); hillshade only from TERRAIN_ZOOM,
  // so no elevation tiles are downloaded while looking at the whole globe
  map.addSource("dem", TERRAIN);
  map.addSource("dem-hs", { ...TERRAIN, attribution: "Terrain: AWS Terrain Tiles (Mapzen)" });
  const firstLabel = map.getStyle().layers.find((l) => l.type === "symbol")?.id;
  map.addLayer(
    { id: "hills", type: "hillshade", source: "dem-hs", minzoom: TERRAIN_ZOOM, paint: { "hillshade-exaggeration": 0.3, "hillshade-shadow-color": "#1a1d24" } },
    firstLabel,
  );
  map.addSource("points", { type: "geojson", data: { type: "FeatureCollection", features: [] } });
  map.addLayer({
    id: "temp-field",
    type: "circle",
    source: "points",
    layout: { visibility: "none" },
    paint: {
      "circle-radius": ["interpolate", ["exponential", 2], ["zoom"], 3, 26, 6, 90, 9, 400],
      "circle-blur": 1,
      "circle-opacity": 0.55,
      "circle-color": ["interpolate", ["linear"], ["get", "temp_c"], -10, "#5e4fa2", 0, "#3288bd", 10, "#66c2a5", 18, "#abdda4", 24, "#fee08b", 30, "#fdae61", 36, "#f46d43", 42, "#d53e4f"],
    },
  });
  map.addLayer({
    id: "rain-field",
    type: "circle",
    source: "points",
    filter: [">", ["get", "precip_mm"], 0.05],
    paint: {
      "circle-radius": ["interpolate", ["exponential", 2], ["zoom"], 3, 18, 6, 70, 9, 300],
      "circle-blur": 0.9,
      "circle-opacity": ["interpolate", ["linear"], ["get", "precip_mm"], 0.05, 0.25, 2, 0.5, 8, 0.7],
      "circle-color": ["interpolate", ["linear"], ["get", "precip_mm"], 0.1, "#7fd3ff", 2.5, "#2f7bff", 7.6, "#7a3cff", 20, "#ff3c9b"],
    },
  });
  map.addLayer({
    id: "aqi-field",
    type: "circle",
    source: "points",
    layout: { visibility: "none" },
    filter: ["has", "us_aqi"],
    paint: {
      "circle-radius": ["interpolate", ["linear"], ["zoom"], 3, 6, 8, 14],
      "circle-stroke-width": 1.5,
      "circle-stroke-color": "#fffdf8",
      "circle-color": ["step", ["get", "us_aqi"], "#1f9d55", 51, "#e0b100", 101, "#f07a1a", 151, "#d93025", 201, "#8f3f97", 301, "#7e0023"],
    },
  });
  map.addLayer({
    id: "city-labels",
    type: "symbol",
    source: "points",
    minzoom: 4.5,
    layout: {
      "text-field": ["concat", ["get", "name"], "  ", ["to-string", ["round", ["get", "temp_c"]]], "°"],
      "text-font": FONT,
      "text-size": 11,
      "text-offset": [0, 1.1],
    },
    paint: { "text-color": "#fffdf8", "text-halo-color": "rgba(21,23,26,0.8)", "text-halo-width": 1.3 },
  });
}

/** Observed radar, latest frame (RainViewer, max zoom 7). Added on demand. */
function addRadar(map: MLMap) {
  if (map.getSource("radar")) return;
  fetch("https://api.rainviewer.com/public/weather-maps.json")
    .then((r) => r.json())
    .then((d: { host: string; radar: { past: { path: string }[] } }) => {
      const last = d.radar.past.at(-1);
      if (!last || map.getSource("radar")) return;
      map.addSource("radar", { type: "raster", tiles: [`${d.host}${last.path}/256/{z}/{x}/{y}/4/1_1.png`], tileSize: 256, maxzoom: 7, attribution: "Radar: RainViewer" });
      map.addLayer({ id: "radar", type: "raster", source: "radar", paint: { "raster-opacity": 0.75 } }, "temp-field");
    })
    .catch(() => undefined);
}

function nearestHour<T extends HourRow>(hours: T[], t: number): T | null {
  let best: T | null = null;
  for (const h of hours) if (!best || Math.abs(h.t - t) < Math.abs(best.t - t)) best = h;
  return best;
}
