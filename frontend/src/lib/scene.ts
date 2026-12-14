/**
 * Forecast hour -> scene (particles, fog, light tint, sky, lightning).
 * Pure functions so the same data always renders the same sky.
 */
import type { SkySpecification } from "maplibre-gl";

import type { FxParams } from "./fx";

export interface HourRow {
  t: number;
  temp_c: number | null;
  precip_mm: number | null;
  precip_prob: number | null;
  snow_cm: number | null;
  cloud_pct: number | null;
  visibility_km: number | null;
  wind_kmh: number | null;
  wind_dir: number | null;
  gust_kmh: number | null;
  code: number | null;
  condition: string | null;
  is_day: number | null;
}

export type LightPreset = "dawn" | "day" | "dusk" | "night";

const THUNDER = new Set([95, 96, 99]);
const SNOW = new Set([71, 73, 75, 77, 85, 86]);
const FOG = new Set([45, 48]);
const clamp = (x: number, lo = 0, hi = 1) => Math.max(lo, Math.min(hi, x));

export interface Scene {
  fx: FxParams;
  fog: number; // 0..1 haze overlay strength
  light: LightPreset;
  lightning: boolean;
  effects: string[];
}

/** CSS overlay that grades the whole map for time of day */
export const LIGHT_TINT: Record<LightPreset, { color: string; opacity: number; blend: string }> = {
  day: { color: "transparent", opacity: 0, blend: "normal" },
  dawn: { color: "#ffb38a", opacity: 0.22, blend: "soft-light" },
  dusk: { color: "#ff7a45", opacity: 0.3, blend: "soft-light" },
  night: { color: "#0b1638", opacity: 0.55, blend: "multiply" },
};

export function skyFor(light: LightPreset, fog: number): SkySpecification {
  const night = light === "night";
  return {
    "sky-color": night ? "#050a1c" : light === "day" ? "#7fb2ff" : "#f2a07b",
    "horizon-color": night ? "#16224a" : "#fdf4e3",
    "fog-color": fog > 0.2 ? "#d9dcdf" : night ? "#0d1530" : "#f4f1ea",
    "fog-ground-blend": 0.4 - fog * 0.35,
    "horizon-fog-blend": 0.6 + fog * 0.3,
    "sky-horizon-blend": 0.6,
    "atmosphere-blend": ["interpolate", ["linear"], ["zoom"], 0, 1, 6, 0.6, 9, 0],
  } as SkySpecification;
}

export function lightFor(t: number, sun?: { sunrise: number; sunset: number }): LightPreset {
  if (sun) {
    if (t < sun.sunrise - 1800 || t > sun.sunset + 2400) return "night";
    if (t < sun.sunrise + 2700) return "dawn";
    if (t > sun.sunset - 2700) return "dusk";
    return "day";
  }
  const h = new Date(t * 1000).getHours();
  return h < 5 || h >= 20 ? "night" : h < 7 ? "dawn" : h >= 17 ? "dusk" : "day";
}

export function sceneFor(row: HourRow | null, light: LightPreset): Scene {
  const none: FxParams = { rain: 0, snow: 0, cloud: 0, windDir: 0, windKmh: 0 };
  if (!row) return { fx: none, fog: 0, light, lightning: false, effects: [] };
  const mm = row.precip_mm ?? 0;
  const code = row.code ?? 0;
  const vis = row.visibility_km ?? 20;
  const effects: string[] = [];
  const snowy = (row.snow_cm ?? 0) > 0 || SNOW.has(code);
  const rain = !snowy && mm > 0.1 ? clamp(Math.max(mm / 8, 0.18)) : 0;
  const snow = snowy ? clamp(Math.max((row.snow_cm ?? 0) / 1.5, 0.3)) : 0;
  const cloud = clamp((row.cloud_pct ?? 0) / 100);
  const fog = FOG.has(code) || vis < 2 ? clamp(1 - vis / 2.5, 0.35, 0.85) : rain > 0 ? 0.12 + rain * 0.2 : 0;
  if (rain) effects.push("rain");
  if (snow) effects.push("snow");
  if (fog >= 0.35) effects.push("fog");
  if (cloud >= 0.6) effects.push("clouds");
  const lightning = THUNDER.has(code);
  if (lightning) effects.push("lightning");
  return {
    fx: { rain, snow, cloud, windDir: row.wind_dir ?? 0, windKmh: row.wind_kmh ?? 0 },
    fog,
    light,
    lightning,
    effects,
  };
}
