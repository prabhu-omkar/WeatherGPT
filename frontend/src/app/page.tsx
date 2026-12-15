"use client";

import dynamic from "next/dynamic";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import { MapBoundary } from "@/components/MapBoundary";
import type { Focus } from "@/components/MapStage";
import { Search } from "@/components/Search";
import { WeatherPanel, WeatherSkeleton } from "@/components/WeatherPanel";
import { friendlyError } from "@/lib/net";
import { applySky, DEFAULT_SKY, skyFor } from "@/lib/sky";
import { type Aqi, clock, type Forecast, getAqi, getForecast, nameForPoint, peekForecast, type Place, tipsFor } from "@/lib/weather";

// maplibre-gl touches `window`, so the map only renders client-side (and only on desktop-sized screens)
const loadMap = () => import("@/components/MapStage").then((m) => m.MapStage);
const MapStage = dynamic(loadMap, { ssr: false });

const DESKTOP = "(min-width: 768px)";
// start downloading the map code right away instead of after the first render
if (typeof window !== "undefined" && window.matchMedia(DESKTOP).matches) loadMap().catch(() => undefined);

const REFRESH_MS = 15 * 60_000;

const LAST = "wgpt:last-place";

const samePlace = (a: Place, b: Place) => a.lat === b.lat && a.lon === b.lon;

export default function Home() {
  const [desktop, setDesktop] = useState(false);
  const [place, setPlace] = useState<Place | null>(null);
  const [focus, setFocus] = useState<Focus | null>(null);
  const [fc, setFc] = useState<Forecast | null>(null);
  const [aqi, setAqi] = useState<Aqi | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [locating, setLocating] = useState(false);
  const req = useRef(0);
  const shown = useRef<Place | null>(null);

  useEffect(() => {
    const mq = window.matchMedia(DESKTOP);
    const set = () => setDesktop(mq.matches);
    set();
    mq.addEventListener("change", set);
    return () => mq.removeEventListener("change", set);
  }, []);

  /** Show a place: the stored forecast at once if there is one, then the fresh one. */
  const load = useCallback((p: Place) => {
    const id = ++req.current;
    const mine = () => id === req.current; // ignore answers for a place the user has already left
    setPlace(p);
    setFc((cur) => peekForecast(p) ?? (cur && samePlace(cur.place, p) ? cur : null));
    setAqi((cur) => (shown.current && samePlace(shown.current, p) ? cur : null));
    shown.current = p;
    setLoading(true);
    setError(null);
    getForecast(p)
      .then((f) => mine() && setFc(f))
      .catch((e) => mine() && setError(friendlyError(e)))
      .finally(() => mine() && setLoading(false));
    getAqi(p)
      .then((a) => mine() && setAqi(a))
      .catch(() => undefined);
    return id;
  }, []);

  const select = useCallback(
    (p: Place) => {
      const id = load(p);
      setFocus({ key: id, name: p.name, lat: p.lat, lon: p.lon });
      try {
        localStorage.setItem(LAST, JSON.stringify(p));
      } catch {
        /* ignore */
      }
    },
    [load],
  );

  // reopen the last searched place (without flying the globe on first load)
  useEffect(() => {
    try {
      const p = JSON.parse(localStorage.getItem(LAST) ?? "null") as Place | null;
      if (p && typeof p.name === "string" && Number.isFinite(p.lat) && Number.isFinite(p.lon)) load(p);
    } catch {
      /* ignore */
    }
  }, [load]);

  // keep a tab that stays open up to date, and recover by itself when the connection returns
  useEffect(() => {
    if (!place) return;
    let last = Date.now();
    const refresh = () => {
      last = Date.now();
      load(place);
    };
    const onVisible = () => !document.hidden && Date.now() - last > REFRESH_MS && refresh();
    const iv = setInterval(onVisible, 60_000);
    document.addEventListener("visibilitychange", onVisible);
    window.addEventListener("online", refresh);
    return () => {
      clearInterval(iv);
      document.removeEventListener("visibilitychange", onVisible);
      window.removeEventListener("online", refresh);
    };
  }, [place, load]);

  const locate = useCallback(() => {
    if (!navigator.geolocation) return setError("Location isn't available in this browser.");
    setLocating(true);
    navigator.geolocation.getCurrentPosition(
      (pos) => {
        setLocating(false);
        const p = nameForPoint(pos.coords.latitude, pos.coords.longitude);
        select({ ...p, name: p.name === "Selected spot" ? "Your location" : p.name });
      },
      (e) => {
        setLocating(false);
        setError(e.code === e.PERMISSION_DENIED ? "Location permission was denied. Search for a place instead." : "Couldn't find your location. Search for a place instead.");
      },
      { enableHighAccuracy: false, timeout: 10_000, maximumAge: 600_000 },
    );
  }, [select]);

  const onPick = useCallback((lat: number, lon: number) => select(nameForPoint(lat, lon)), [select]);
  const tips = useMemo(() => (fc ? tipsFor(fc, aqi?.peak ?? null) : null), [fc, aqi]);

  // paint the panel with this place's sky right now
  useEffect(() => {
    if (!fc) return applySky(DEFAULT_SKY);
    applySky(skyFor(fc.current.code, fc.current.t, fc.sun[fc.days[0]?.date]));
  }, [fc]);

  return (
    <div className="relative h-dvh overflow-hidden bg-paper text-ink">
      {desktop && (
        <div className="absolute inset-0">
          <MapBoundary>
            <MapStage focus={focus} forecast={fc} onPick={onPick} />
          </MapBoundary>
        </div>
      )}

      <aside className="sky-panel relative z-10 flex h-full flex-col md:absolute md:bottom-4 md:left-4 md:top-4 md:h-auto md:w-[420px] md:overflow-hidden md:rounded-[28px] md:border md:border-white/15 md:shadow-[0_30px_80px_-30px_rgba(0,0,0,.8)]">
        <header className="flex items-center justify-between px-6 pb-4 pt-5">
          <h1 className="display text-[22px] font-semibold tracking-[-0.02em] text-ink">WeatherGPT</h1>
          {loading && <span className="h-2 w-2 animate-ping rounded-full bg-signal" aria-label="Loading" />}
        </header>

        <div className="relative z-20">
          <Search onSelect={select} onLocate={locate} locating={locating} />
        </div>

        <div className="scroll-thin mt-5 min-h-0 flex-1 overflow-y-auto">
          {error && (
            <div role="alert" className="mx-6 mb-4 flex items-center gap-3 rounded-2xl bg-white/10 px-4 py-3 text-[13.5px] text-ink">
              <p className="flex-1">
                {error}
                {fc && ` Showing the forecast from ${clock(fc.current.t, fc.timezone)}.`}
              </p>
              {place && (
                <button type="button" onClick={() => load(place)} className="flex-none rounded-full bg-white/15 px-3 py-1.5 text-[12.5px] hover:bg-white/25">
                  Try again
                </button>
              )}
            </div>
          )}
          {fc && <WeatherPanel fc={fc} aqi={aqi} tips={tips ?? []} />}
          {loading && !fc && place && <WeatherSkeleton name={place.name} sub={place.sub} />}
          {!fc && !loading && !error && (
            <div className="reveal px-6 pt-6">
              <p className="display text-[64px] font-extralight leading-[0.9] tracking-[-0.05em] text-ink">What&apos;s the sky doing?</p>
              <p className="mt-5 max-w-[30ch] text-[15px] leading-relaxed text-ink-2">
                Search any town on Earth, tap a city above, or use your location{desktop ? ". You can also click anywhere on the globe" : ""}.
              </p>
            </div>
          )}
        </div>

        <footer className="px-6 pb-4 pt-3 text-[11px] leading-relaxed text-muted">
          Forecast by{" "}
          <a href="https://open-meteo.com" target="_blank" rel="noreferrer" className="underline decoration-white/30 underline-offset-2 hover:text-ink">
            Open-Meteo
          </a>
          . In an emergency, follow IMD and NDMA instructions.
        </footer>
      </aside>
    </div>
  );
}
