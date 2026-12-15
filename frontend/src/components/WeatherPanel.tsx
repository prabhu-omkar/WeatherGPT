"use client";

import { Droplets, Sun, Thermometer, Umbrella, Wind } from "lucide-react";

import { type Aqi, clock, compass, type Forecast, hourLabel, icon, type Tip } from "@/lib/weather";

const TIP_ICON = { umbrella: Umbrella, sun: Sun, drop: Droplets, thermo: Thermometer, wind: Wind, air: Wind };

const cap = (s: string | null) => (s ? s[0].toUpperCase() + s.slice(1) : "");

function aqiWord(a: number | null) {
  if (a == null) return "–";
  return a <= 50 ? "Good" : a <= 100 ? "Moderate" : a <= 150 ? "Poor" : "Unhealthy";
}

export function WeatherPanel({ fc, aqi, tips }: { fc: Forecast; aqi: Aqi | null; tips: Tip[] }) {
  const c = fc.current;
  const tz = fc.timezone;
  const today = fc.days[0];
  const time = (t: number) => clock(t, tz);
  const air = aqi?.now ?? null;

  return (
    <div key={fc.place.name + fc.place.lat} className="reveal px-6 pb-6">
      {/* hero */}
      <section className="pt-2">
        <h2 className="display text-[34px] font-medium leading-[1.05] text-ink">{fc.place.name}</h2>
        <p className="mt-1 truncate text-[13px] text-muted">
          {fc.place.sub}, {time(c.t)} local time
        </p>
        <div className="mt-4 flex items-start">
          <span className="display text-[148px] font-extralight leading-[0.78] tracking-[-0.06em] text-ink">{Math.round(c.temp_c ?? 0)}</span>
          <span className="display mt-1 text-[48px] font-extralight leading-none text-ink-2">°</span>
          <span className="ml-auto mt-2 text-[56px] leading-none drop-shadow-[0_8px_24px_rgba(0,0,0,.35)]" aria-hidden>
            {icon(c.code, c.is_day !== 0)}
          </span>
        </div>
        <p className="mt-4 text-[17px] leading-snug text-ink">
          {cap(c.condition)}, feels like {Math.round(c.feels_c ?? 0)}°.
          {today && (
            <span className="text-ink-2">
              {" "}
              High {Math.round(today.tmax ?? 0)}°, low {Math.round(today.tmin ?? 0)}°.
            </span>
          )}
        </p>
        <dl className="mt-5 grid grid-cols-3 gap-px overflow-hidden rounded-2xl bg-white/10">
          <Stat k="Humidity" v={`${Math.round(c.humidity ?? 0)}%`} />
          <Stat k="Wind" v={`${Math.round(c.wind_kmh ?? 0)} km/h ${compass(c.wind_dir)}`} />
          <Stat k="Air" v={air == null ? "–" : `${aqiWord(air)} ${Math.round(air)}`} />
        </dl>
      </section>

      <HourCurve fc={fc} />

      {/* 7 days */}
      <section className="mt-7">
        <h3 className="mb-2 text-[13px] text-muted">This week</h3>
        <WeekList fc={fc} />
        {today && (
          <p className="mt-3 text-[12.5px] text-muted">
            Sunrise {time(today.sunrise)}, sunset {time(today.sunset)}
          </p>
        )}
      </section>

      {tips.length > 0 && (
        <section className="mt-7">
          <h3 className="mb-3 text-[13px] text-muted">Good to know today</h3>
          <ul className="space-y-3">
            {tips.map((t, i) => {
              const Icon = TIP_ICON[t.icon] ?? Sun;
              return (
                <li key={i} className="flex gap-3 text-[14px] leading-snug text-ink-2">
                  <Icon size={16} className={`mt-0.5 flex-none ${t.tone === "warn" ? "text-signal" : "text-muted"}`} />
                  {t.text}
                </li>
              );
            })}
          </ul>
        </section>
      )}
    </div>
  );
}

function Stat({ k, v }: { k: string; v: string }) {
  return (
    <div className="bg-white/[0.06] px-3 py-2.5">
      <dt className="text-[11.5px] text-muted">{k}</dt>
      <dd className="mt-0.5 truncate text-[14px] text-ink">{v}</dd>
    </div>
  );
}

/** next 24 h as one smooth temperature line, with rain chance as bars underneath */
function HourCurve({ fc }: { fc: Forecast }) {
  const now = Math.floor(Date.now() / 1000);
  const hrs = fc.hours.filter((h) => h.t >= now - 1800).slice(0, 25);
  if (hrs.length < 2) return null;
  const STEP = 46;
  const W = STEP * (hrs.length - 1) + 40;
  const H = 150;
  const temps = hrs.map((h) => h.temp_c ?? 0);
  const lo = Math.min(...temps);
  const hi = Math.max(...temps);
  const y = (v: number) => 46 + (1 - (v - lo) / Math.max(hi - lo, 1)) * 44;
  const pts = hrs.map((h, i) => [20 + i * STEP, y(h.temp_c ?? 0)] as const);
  // Catmull-Rom → cubic Bézier for a soft curve
  let d = `M${pts[0][0]},${pts[0][1]}`;
  for (let i = 0; i < pts.length - 1; i++) {
    const [p0, p1, p2, p3] = [pts[i - 1] ?? pts[i], pts[i], pts[i + 1], pts[i + 2] ?? pts[i + 1]];
    d += ` C${p1[0] + (p2[0] - p0[0]) / 6},${p1[1] + (p2[1] - p0[1]) / 6} ${p2[0] - (p3[0] - p1[0]) / 6},${p2[1] - (p3[1] - p1[1]) / 6} ${p2[0]},${p2[1]}`;
  }
  const area = `${d} L${pts.at(-1)![0]},112 L${pts[0][0]},112 Z`;
  const hour = (t: number) => hourLabel(t, fc.timezone).replace(" ", "").toLowerCase();

  return (
    <section className="mt-7">
      <h3 className="mb-1 text-[13px] text-muted">Next 24 hours</h3>
      <div className="scroll-thin -mx-6 overflow-x-auto px-3">
        <svg width={W} height={H} className="block" role="img" aria-label="Temperature and rain chance for the next 24 hours">
          <defs>
            <linearGradient id="curveFill" x1="0" y1="0" x2="0" y2="1">
              <stop offset="0" stopColor="var(--accent)" stopOpacity="0.35" />
              <stop offset="1" stopColor="var(--accent)" stopOpacity="0" />
            </linearGradient>
          </defs>
          <path d={area} fill="url(#curveFill)" />
          <path d={d} fill="none" stroke="var(--accent)" strokeWidth="2" strokeLinecap="round" />
          {hrs.map((h, i) => {
            const [x, py] = pts[i];
            const prob = h.precip_prob ?? 0;
            const show = i % 2 === 0;
            return (
              <g key={h.t}>
                {show && (
                  <>
                    <text x={x} y={14} textAnchor="middle" fontSize="15">
                      {icon(h.code, h.is_day !== 0)}
                    </text>
                    <text x={x} y={py - 10} textAnchor="middle" fontSize="13" fill="var(--ink)">
                      {Math.round(h.temp_c ?? 0)}°
                    </text>
                    <circle cx={x} cy={py} r={i === 0 ? 4 : 2.5} fill={i === 0 ? "#fff" : "var(--accent)"} />
                  </>
                )}
                <rect x={x - 6} y={130 - prob * 0.16} width={12} height={Math.max(prob * 0.16, 1.5)} rx={2} fill="#8fd8ff" opacity={prob >= 30 ? 0.85 : 0.3} />
                {show && (
                  <text x={x} y={146} textAnchor="middle" fontSize="11" fill="var(--muted)">
                    {i === 0 ? "Now" : hour(h.t)}
                  </text>
                )}
              </g>
            );
          })}
        </svg>
      </div>
      <p className="mt-1 text-[11.5px] text-muted">Blue bars show the chance of rain.</p>
    </section>
  );
}

function WeekList({ fc }: { fc: Forecast }) {
  const lo = Math.min(...fc.days.map((d) => d.tmin ?? 99));
  const hi = Math.max(...fc.days.map((d) => d.tmax ?? -99));
  const span = Math.max(hi - lo, 1);
  // colour the bar by its real temperatures: cool sky blue to warm coral
  const col = (v: number) => `color-mix(in oklch, #ff9a6b ${Math.round(Math.min(Math.max((v - 12) / 24, 0), 1) * 100)}%, #8fd8ff)`;
  return (
    <ul>
      {fc.days.map((d, i) => {
        const a = d.tmin ?? lo;
        const b = d.tmax ?? hi;
        const wet = (d.precip_prob ?? 0) >= 40;
        return (
          <li key={d.date} className="grid grid-cols-[52px_26px_38px_30px_1fr_30px] items-center gap-2 py-2">
            <span className="text-[14px] text-ink">{i === 0 ? "Today" : new Date(`${d.date}T12:00:00`).toLocaleDateString("en-IN", { weekday: "short" })}</span>
            <span className="text-[17px]" title={d.condition ?? ""}>
              {icon(d.code)}
            </span>
            <span className={`text-[12px] ${wet ? "text-sea" : "text-transparent"}`}>{Math.round(d.precip_prob ?? 0)}%</span>
            <span className="text-right text-[13px] text-muted">{Math.round(a)}°</span>
            <span className="relative h-[5px] rounded-full bg-white/10">
              <span
                className="absolute inset-y-0 rounded-full"
                style={{ left: `${((a - lo) / span) * 100}%`, width: `${Math.max(((b - a) / span) * 100, 6)}%`, background: `linear-gradient(90deg, ${col(a)}, ${col(b)})` }}
              />
            </span>
            <span className="text-[13px] text-ink">{Math.round(b)}°</span>
          </li>
        );
      })}
    </ul>
  );
}

/** Same shape as the real panel, so nothing jumps when the forecast arrives. */
export function WeatherSkeleton({ name, sub }: { name: string; sub: string }) {
  const bar = "animate-pulse rounded-xl bg-white/10";
  return (
    <div className="px-6 pb-6 pt-2" role="status" aria-label={`Loading the forecast for ${name}`}>
      <h2 className="display text-[34px] font-medium leading-[1.05] text-ink">{name}</h2>
      <p className="mt-1 truncate text-[13px] text-muted">{sub}</p>
      <div className={`mt-4 h-[116px] w-44 ${bar}`} />
      <div className={`mt-4 h-6 w-3/4 ${bar}`} />
      <div className={`mt-5 h-[60px] ${bar}`} />
      <div className={`mt-12 h-[140px] ${bar}`} />
      <div className={`mt-12 h-[220px] ${bar}`} />
    </div>
  );
}
