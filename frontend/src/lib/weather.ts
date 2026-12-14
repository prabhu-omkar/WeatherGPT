/**
 * All data comes straight from free, keyless, CORS-enabled Open-Meteo APIs,
 * so the site runs as plain static files (GitHub Pages) with no backend.
 */
import type { FeatureCollection, Point } from "geojson";

import { CITIES } from "./cities";
import { cached, getJSON, peek } from "./net";
import type { HourRow } from "./scene";

const FORECAST = "https://api.open-meteo.com/v1/forecast";
const AIR = "https://air-quality-api.open-meteo.com/v1/air-quality";
const GEOCODE = "https://geocoding-api.open-meteo.com/v1/search";

export interface Place {
  name: string;
  sub: string; // "Karnataka, India"
  lat: number;
  lon: number;
}

export interface DayRow {
  date: string; // YYYY-MM-DD local
  code: number | null;
  condition: string | null;
  tmax: number | null;
  tmin: number | null;
  precip_prob: number | null;
  precip_mm: number | null;
  sunrise: number;
  sunset: number;
}

export interface Current {
  t: number;
  temp_c: number | null;
  feels_c: number | null;
  humidity: number | null;
  wind_kmh: number | null;
  wind_dir: number | null;
  precip_mm: number | null;
  code: number | null;
  condition: string | null;
  is_day: number | null;
}

export interface Forecast {
  place: Place;
  timezone: string;
  tzAbbr: string;
  now: number;
  current: Current;
  hours: (HourRow & { feels_c: number | null; humidity: number | null; uv: number | null })[];
  days: DayRow[];
  sun: Record<string, { sunrise: number; sunset: number }>;
}

/* ------------------------------------------------------------------ wording */

const WMO: Record<number, string> = {
  0: "clear sky", 1: "mainly clear", 2: "partly cloudy", 3: "overcast", 45: "fog", 48: "rime fog",
  51: "light drizzle", 53: "drizzle", 55: "dense drizzle", 56: "freezing drizzle", 57: "freezing drizzle",
  61: "light rain", 63: "moderate rain", 65: "heavy rain", 66: "freezing rain", 67: "freezing rain",
  71: "light snow", 73: "moderate snow", 75: "heavy snow", 77: "snow grains",
  80: "rain showers", 81: "heavy showers", 82: "violent showers", 85: "snow showers", 86: "heavy snow showers",
  95: "thunderstorm", 96: "thunderstorm with hail", 99: "thunderstorm with heavy hail",
};
export const describe = (code: number | null | undefined) => (code == null ? null : (WMO[code] ?? `code ${code}`));

export function icon(code: number | null | undefined, day = true): string {
  if (code == null) return "·";
  if (code === 0) return day ? "☀️" : "🌙";
  if (code <= 2) return day ? "🌤️" : "☁️";
  if (code === 3) return "☁️";
  if (code === 45 || code === 48) return "🌫️";
  if (code >= 95) return "⛈️";
  if ((code >= 71 && code <= 77) || code === 85 || code === 86) return "❄️";
  if (code >= 80) return "🌦️";
  return "🌧️";
}

export function compass(deg: number | null | undefined): string {
  if (deg == null) return "";
  return ["N", "NE", "E", "SE", "S", "SW", "W", "NW"][Math.round(deg / 45) % 8];
}

/* ------------------------------------------------------------------ time formatting (Intl objects are slow to build, so reuse them) */

const formatters = new Map<string, Intl.DateTimeFormat>();
function formatter(locale: string, timeZone: string, options: Intl.DateTimeFormatOptions): Intl.DateTimeFormat {
  const key = `${locale}|${timeZone}|${JSON.stringify(options)}`;
  let f = formatters.get(key);
  if (!f) formatters.set(key, (f = new Intl.DateTimeFormat(locale, { ...options, timeZone })));
  return f;
}
const at = (t: number) => new Date(t * 1000);
/** YYYY-MM-DD on the place's own calendar */
export const isoDate = (t: number, tz: string) => formatter("en-CA", tz, { year: "numeric", month: "2-digit", day: "2-digit" }).format(at(t));
/** "5:30 pm" */
export const clock = (t: number, tz: string) => formatter("en-IN", tz, { hour: "numeric", minute: "2-digit", hour12: true }).format(at(t));
/** "5 pm" */
export const hourLabel = (t: number, tz: string) => formatter("en-IN", tz, { hour: "numeric", hour12: true }).format(at(t));
/** "Tue" */
export const weekday = (t: number, tz: string) => formatter("en-IN", tz, { weekday: "short" }).format(at(t));

/* ------------------------------------------------------------------ search */

interface GeoResult {
  name: string;
  latitude: number;
  longitude: number;
  country?: string;
  admin1?: string;
  admin2?: string;
}

const searches = new Map<string, Place[]>();

export async function searchPlaces(q: string, signal?: AbortSignal): Promise<Place[]> {
  const name = q.trim();
  if (name.length < 2) return [];
  const key = name.toLowerCase();
  const known = searches.get(key);
  if (known) return known;
  const url = `${GEOCODE}?name=${encodeURIComponent(name)}&count=8&language=en&format=json`;
  const d = await getJSON<{ results?: GeoResult[] }>(url, signal);
  const places = (d.results ?? []).map((r) => ({
    name: r.name,
    sub: [r.admin1 ?? r.admin2, r.country].filter(Boolean).join(", "),
    lat: r.latitude,
    lon: r.longitude,
  }));
  searches.set(key, places);
  return places;
}

/** label for a clicked map spot / device location: nearest known city if close, else coordinates */
export function nameForPoint(lat: number, lon: number): Place {
  let best: [string, number, number] | null = null;
  let bestKm = Infinity;
  for (const c of CITIES) {
    const km = haversine(lat, lon, c[1], c[2]);
    if (km < bestKm) [best, bestKm] = [c, km];
  }
  const coords = `${lat.toFixed(3)}, ${lon.toFixed(3)}`;
  if (best && bestKm < 25) return { name: best[0], sub: coords, lat, lon };
  return { name: "Selected spot", sub: best && bestKm < 150 ? `${Math.round(bestKm)} km from ${best[0]} · ${coords}` : coords, lat, lon };
}

/* ------------------------------------------------------------------ one location */

const HOURLY =
  "temperature_2m,apparent_temperature,relative_humidity_2m,precipitation,precipitation_probability,snowfall,cloud_cover,visibility,wind_speed_10m,wind_direction_10m,wind_gusts_10m,weather_code,is_day,uv_index";
const DAILY = "weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max,precipitation_sum,sunrise,sunset";
const CURRENT = "temperature_2m,apparent_temperature,relative_humidity_2m,precipitation,weather_code,wind_speed_10m,wind_direction_10m,is_day";

type Series = Record<string, (number | null)[]>;
interface OMForecast {
  timezone: string;
  timezone_abbreviation: string;
  current: Record<string, number | null> & { time: number };
  hourly: Series & { time: number[] };
  daily: Series & { time: number[] };
}

const FRESH_MS = 15 * 60_000;
const STALE_MS = 6 * 3600_000; // older than this is not worth showing, even while refreshing
const forecastKey = (p: Place) => `fc:${p.lat.toFixed(3)},${p.lon.toFixed(3)}`;

function loadForecast(place: Place): Promise<OMForecast> {
  const url =
    `${FORECAST}?latitude=${place.lat.toFixed(3)}&longitude=${place.lon.toFixed(3)}&hourly=${HOURLY}&daily=${DAILY}&current=${CURRENT}` +
    `&past_hours=2&forecast_hours=72&forecast_days=7&timezone=auto&timeformat=unixtime&wind_speed_unit=kmh`;
  return cached(forecastKey(place), FRESH_MS, () => getJSON<OMForecast>(url));
}

/** Last stored forecast, shown instantly while a fresh one loads. */
export function peekForecast(place: Place): Forecast | null {
  const hit = peek<OMForecast>(forecastKey(place), STALE_MS);
  return hit ? toForecast(place, hit.v) : null;
}

export async function getForecast(place: Place): Promise<Forecast> {
  return toForecast(place, await loadForecast(place));
}

/** Warm the cache for a place the user is about to pick. */
export function prefetchForecast(place: Place): void {
  loadForecast(place).catch(() => undefined);
}

function toForecast(place: Place, d: OMForecast): Forecast {
  const tz = d.timezone;
  const h = d.hourly;

  const hours = h.time.map((t, i) => ({
    t,
    temp_c: h.temperature_2m[i],
    feels_c: h.apparent_temperature[i],
    humidity: h.relative_humidity_2m[i],
    uv: h.uv_index[i],
    precip_mm: h.precipitation[i],
    precip_prob: h.precipitation_probability[i],
    snow_cm: h.snowfall[i],
    cloud_pct: h.cloud_cover[i],
    visibility_km: h.visibility[i] == null ? null : h.visibility[i]! / 1000,
    wind_kmh: h.wind_speed_10m[i],
    wind_dir: h.wind_direction_10m[i],
    gust_kmh: h.wind_gusts_10m[i],
    code: h.weather_code[i],
    condition: describe(h.weather_code[i]),
    is_day: h.is_day[i],
  }));

  const dl = d.daily;
  const days: DayRow[] = dl.time.map((t, i) => ({
    date: isoDate(t, tz),
    code: dl.weather_code[i],
    condition: describe(dl.weather_code[i]),
    tmax: dl.temperature_2m_max[i],
    tmin: dl.temperature_2m_min[i],
    precip_prob: dl.precipitation_probability_max[i],
    precip_mm: dl.precipitation_sum[i],
    sunrise: dl.sunrise[i] as number,
    sunset: dl.sunset[i] as number,
  }));

  const c = d.current;
  return {
    place,
    timezone: tz,
    tzAbbr: d.timezone_abbreviation,
    now: Math.floor(Date.now() / 1000),
    current: {
      t: c.time,
      temp_c: c.temperature_2m,
      feels_c: c.apparent_temperature,
      humidity: c.relative_humidity_2m,
      wind_kmh: c.wind_speed_10m,
      wind_dir: c.wind_direction_10m,
      precip_mm: c.precipitation,
      code: c.weather_code,
      condition: describe(c.weather_code),
      is_day: c.is_day,
    },
    hours,
    days,
    sun: Object.fromEntries(days.map((x) => [x.date, { sunrise: x.sunrise, sunset: x.sunset }])),
  };
}

export interface Aqi {
  now: number | null;
  peak: number | null; // highest value in the next 24 hours
}

export async function getAqi(place: Place): Promise<Aqi> {
  const lat = place.lat.toFixed(2);
  const lon = place.lon.toFixed(2);
  const url = `${AIR}?latitude=${lat}&longitude=${lon}&current=us_aqi&hourly=us_aqi&forecast_hours=24&timeformat=unixtime`;
  const d = await cached(`aqi2:${lat},${lon}`, 30 * 60_000, () => getJSON<{ current?: { us_aqi: number | null }; hourly: { us_aqi: (number | null)[] } }>(url));
  const vals = d.hourly.us_aqi.filter((v): v is number => v != null);
  return { now: d.current?.us_aqi ?? vals[0] ?? null, peak: vals.length ? Math.max(...vals) : null };
}

/* ------------------------------------------------------------------ India-wide map field (one batched request) */

interface CityHours {
  time: number[];
  temp: (number | null)[];
  rain: (number | null)[];
  wind: (number | null)[];
  dir: (number | null)[];
}
export type Field = CityHours[];

export function getIndiaField(): Promise<Field> {
  const lats = CITIES.map((c) => c[1]).join(",");
  const lons = CITIES.map((c) => c[2]).join(",");
  const url =
    `${FORECAST}?latitude=${lats}&longitude=${lons}&hourly=temperature_2m,precipitation,wind_speed_10m,wind_direction_10m` +
    `&past_hours=2&forecast_hours=72&timeformat=unixtime&wind_speed_unit=kmh`;
  return cached("field:v1", 30 * 60_000, async () => {
    const d = await getJSON<{ hourly: Series & { time: number[] } }[]>(url);
    return d.map(({ hourly: h }) => ({
      time: h.time,
      temp: h.temperature_2m,
      rain: h.precipitation,
      wind: h.wind_speed_10m,
      dir: h.wind_direction_10m,
    }));
  }, false);
}

export function getIndiaAqi(): Promise<{ time: number[]; aqi: (number | null)[] }[]> {
  const lats = CITIES.map((c) => c[1]).join(",");
  const lons = CITIES.map((c) => c[2]).join(",");
  const url = `${AIR}?latitude=${lats}&longitude=${lons}&hourly=us_aqi&past_hours=2&forecast_hours=72&timeformat=unixtime`;
  return cached("aqi-field:v1", 30 * 60_000, async () => {
    const d = await getJSON<{ hourly: { time: number[]; us_aqi: (number | null)[] } }[]>(url);
    return d.map(({ hourly: h }) => ({ time: h.time, aqi: h.us_aqi }));
  }, false);
}

function nearestIdx(times: number[], t: number): number {
  let best = 0;
  for (let i = 1; i < times.length; i++) if (Math.abs(times[i] - t) < Math.abs(times[best] - t)) best = i;
  return best;
}

/** GeoJSON of all cities with values at hour t (same shape the map layers expect) */
export function fieldAt(field: Field, aqi: { time: number[]; aqi: (number | null)[] }[] | null, t: number): FeatureCollection<Point> {
  // every city shares the same UTC hours, so look the index up once
  const k = field.length ? nearestIdx(field[0].time, t) : 0;
  const ka = aqi?.length ? nearestIdx(aqi[0].time, t) : 0;
  return {
    type: "FeatureCollection",
    features: field.map((c, i) => {
      const a = aqi?.[i];
      const us_aqi = a ? a.aqi[ka] : null;
      return {
        type: "Feature",
        id: i,
        geometry: { type: "Point", coordinates: [CITIES[i][2], CITIES[i][1]] },
        properties: {
          name: CITIES[i][0],
          temp_c: c.temp[k] ?? 0,
          precip_mm: c.rain[k] ?? 0,
          wind_kmh: c.wind[k] ?? 0,
          wind_dir: c.dir[k] ?? 0,
          ...(us_aqi != null ? { us_aqi } : {}),
        },
      };
    }),
  };
}

/* ------------------------------------------------------------------ rule-based tips (no AI) */

export interface Tip {
  icon: "umbrella" | "sun" | "drop" | "thermo" | "wind" | "air";
  tone: "ok" | "warn";
  text: string;
}

export function tipsFor(fc: Forecast, aqi: number | null): Tip[] {
  const today = fc.days[0]?.date;
  const now = Math.floor(Date.now() / 1000) - 1800;
  const dateOf = (t: number) => isoDate(t, fc.timezone);
  const hhmm = (t: number) => clock(t, fc.timezone);
  let hours = fc.hours.filter((h) => h.t >= now && dateOf(h.t) === today);
  if (hours.length < 3) hours = fc.hours.filter((h) => h.t >= now).slice(0, 12); // late night: look ahead
  const tips: Tip[] = [];
  if (!hours.length) return tips;
  const max = (f: (h: (typeof hours)[number]) => number | null) => Math.max(...hours.map((h) => f(h) ?? 0));

  const wet = hours.filter((h) => (h.precip_prob ?? 0) >= 50 || (h.precip_mm ?? 0) >= 0.5);
  if (wet.length) {
    const heavy = Math.max(...wet.map((h) => h.precip_mm ?? 0));
    tips.push({
      icon: "umbrella",
      tone: "warn",
      text: `Carry an umbrella: rain is likely between ${hhmm(wet[0].t)} and ${hhmm(wet[wet.length - 1].t)}${heavy >= 7.6 ? " and could be heavy. Avoid low-lying roads." : "."}`,
    });
  } else {
    const top = max((h) => h.precip_prob);
    tips.push({ icon: "sun", tone: "ok", text: top < 5 ? "No umbrella needed: no rain expected in the coming hours." : `No umbrella needed: rain chance stays under ${Math.round(top)}%.` });
  }
  const tmax = max((h) => h.temp_c);
  const fmax = max((h) => h.feels_c);
  if (fmax >= 35) {
    const hot = hours.find((h) => h.feels_c === fmax) ?? hours[0];
    tips.push({ icon: "drop", tone: "warn", text: `It will feel like ${Math.round(fmax)}°C around ${hhmm(hot.t)}. Drink water often and take breaks in the shade.` });
  } else {
    tips.push({ icon: "thermo", tone: "ok", text: `Up to ${Math.round(tmax)}°C, feeling like ${Math.round(fmax)}°C at most.` });
  }
  const uv = max((h) => h.uv);
  if (uv >= 6) tips.push({ icon: "sun", tone: "warn", text: `UV index reaches ${Math.round(uv)}. Use sunscreen and a cap between 11 AM and 3 PM.` });
  const gust = max((h) => h.gust_kmh);
  if (gust >= 40) tips.push({ icon: "wind", tone: "warn", text: `Gusts up to ${Math.round(gust)} km/h. Two-wheeler riders, take care on flyovers.` });
  else if (gust >= 25) tips.push({ icon: "wind", tone: "ok", text: `Breezy at times, gusts up to ${Math.round(gust)} km/h.` });
  else tips.push({ icon: "wind", tone: "ok", text: `Light winds (gusts up to ${Math.round(gust)} km/h): fine for a walk or a ride.` });
  const humid = max((h) => h.humidity);
  if (humid >= 85) tips.push({ icon: "drop", tone: "ok", text: `Humidity up to ${Math.round(humid)}%: it will feel sticky, so wear light cotton.` });
  if (aqi != null) {
    const band = aqi <= 50 ? "good" : aqi <= 100 ? "moderate" : aqi <= 150 ? "unhealthy for sensitive groups" : "unhealthy";
    tips.push({
      icon: "air",
      tone: aqi > 100 ? "warn" : "ok",
      text: `Air quality is ${band} (US AQI up to ${Math.round(aqi)}).${aqi > 100 ? " Consider a mask outdoors." : ""}`,
    });
  }
  return tips.slice(0, 6);
}

export function haversine(lat1: number, lon1: number, lat2: number, lon2: number): number {
  const r = 6371,
    rad = Math.PI / 180;
  const a = Math.sin(((lat2 - lat1) * rad) / 2) ** 2 + Math.cos(lat1 * rad) * Math.cos(lat2 * rad) * Math.sin(((lon2 - lon1) * rad) / 2) ** 2;
  return 2 * r * Math.asin(Math.sqrt(a));
}
