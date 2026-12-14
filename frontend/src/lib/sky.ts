/** The panel's sky: a gradient + accent picked from the place's real condition and local time of day. */
export interface Sky {
  a: string;
  b: string;
  c: string;
  accent: string;
}

const SKIES: Record<string, Sky> = {
  night: { a: "#070d26", b: "#15215a", c: "#2b2266", accent: "#a9c4ff" },
  dawn: { a: "#2a2457", b: "#9a4f7a", c: "#f19a7a", accent: "#ffc49a" },
  day: { a: "#0d4fa8", b: "#2f86d6", c: "#7cc3f0", accent: "#ffe08a" },
  dusk: { a: "#1c1748", b: "#5b2a74", c: "#d1577a", accent: "#ffad86" },
  cloud: { a: "#1d2736", b: "#3b4b61", c: "#6a7c93", accent: "#d7e3f2" },
  rain: { a: "#0f1b2b", b: "#21384f", c: "#3f6280", accent: "#8fe1ff" },
  storm: { a: "#120d24", b: "#2c1e4d", c: "#4f3b73", accent: "#d4b8ff" },
  fog: { a: "#2a2f3a", b: "#4d5563", c: "#8b939f", accent: "#eef2f7" },
  snow: { a: "#2a3a58", b: "#5f7aa3", c: "#b9cbe6", accent: "#ffffff" },
};

export function skyFor(code: number | null, t: number, sun?: { sunrise: number; sunset: number }): Sky {
  const c = code ?? 0;
  if (c >= 95) return SKIES.storm;
  if ((c >= 71 && c <= 77) || c === 85 || c === 86) return SKIES.snow;
  if (c >= 51) return SKIES.rain;
  if (c === 45 || c === 48) return SKIES.fog;
  let phase = "day";
  if (sun) {
    if (t < sun.sunrise - 1800 || t > sun.sunset + 2400) phase = "night";
    else if (t < sun.sunrise + 3600) phase = "dawn";
    else if (t > sun.sunset - 3600) phase = "dusk";
  }
  if (c === 3 && phase === "day") return SKIES.cloud;
  return SKIES[phase];
}

export const DEFAULT_SKY = SKIES.night;

export function applySky(s: Sky) {
  const r = document.documentElement.style;
  r.setProperty("--sky-a", s.a);
  r.setProperty("--sky-b", s.b);
  r.setProperty("--sky-c", s.c);
  r.setProperty("--accent", s.accent);
}
