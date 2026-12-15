import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { cached, getJSON, HttpError, peek } from "@/lib/net";
import { lightFor, sceneFor } from "@/lib/scene";
import { type Forecast, isoDate, nameForPoint, tipsFor } from "@/lib/weather";

const reply = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status });

describe("getJSON", () => {
  beforeEach(() => void vi.useFakeTimers());
  afterEach(() => {
    vi.useRealTimers();
    vi.unstubAllGlobals();
  });

  it("retries a server error and then succeeds", async () => {
    const fetch = vi.fn().mockResolvedValueOnce(reply({}, 503)).mockResolvedValueOnce(reply({ ok: 1 }));
    vi.stubGlobal("fetch", fetch);
    const p = getJSON("https://x.test");
    await vi.runAllTimersAsync();
    expect(await p).toEqual({ ok: 1 });
    expect(fetch).toHaveBeenCalledTimes(2);
  });

  it("does not retry a bad request", async () => {
    const fetch = vi.fn().mockResolvedValue(reply({ error: true, reason: "bad latitude" }, 400));
    vi.stubGlobal("fetch", fetch);
    await expect(getJSON("https://x.test")).rejects.toBeInstanceOf(HttpError);
    expect(fetch).toHaveBeenCalledTimes(1);
  });
});

describe("cached", () => {
  it("shares one request between simultaneous callers and reuses the answer", async () => {
    const load = vi.fn().mockResolvedValue(7);
    expect(await Promise.all([cached("a", 1000, load), cached("a", 1000, load)])).toEqual([7, 7]);
    expect(await cached("a", 1000, load)).toBe(7);
    expect(load).toHaveBeenCalledTimes(1);
  });

  it("keeps nothing after a failure", async () => {
    await expect(cached("b", 1000, () => Promise.reject(new Error("x")))).rejects.toThrow();
    expect(peek("b")).toBeNull();
    expect(await cached("b", 1000, async () => 1)).toBe(1);
  });
});

describe("weather rules", () => {
  it("uses the place's own calendar day", () => {
    const t = Date.UTC(2026, 0, 1, 20) / 1000;
    expect(isoDate(t, "Asia/Kolkata")).toBe("2026-01-02");
    expect(isoDate(t, "UTC")).toBe("2026-01-01");
  });

  it("names a clicked point after a nearby city", () => {
    expect(nameForPoint(12.97, 77.6).name).toBe("Bengaluru");
    expect(nameForPoint(0, -150).name).toBe("Selected spot");
  });

  it("warns about rain, heat and bad air", () => {
    const now = Math.floor(Date.now() / 1000);
    const hours = Array.from({ length: 12 }, (_, i) => ({ t: now + i * 3600, temp_c: 34, feels_c: 39, precip_mm: 9, precip_prob: 80, uv: 0, gust_kmh: 10, humidity: 60 }));
    const fc = { timezone: "UTC", days: [{ date: isoDate(now, "UTC") }], hours } as unknown as Forecast;
    const text = tipsFor(fc, 160).map((t) => t.text).join("\n");
    expect(text).toMatch(/Carry an umbrella.*heavy/);
    expect(text).toMatch(/feel like 39°C/);
    expect(text).toMatch(/unhealthy.*mask/);
  });

  it("turns a thunderstorm hour into rain with lightning", () => {
    const row = { t: 0, temp_c: 25, precip_mm: 6, precip_prob: 90, snow_cm: 0, cloud_pct: 100, visibility_km: 5, wind_kmh: 20, wind_dir: 270, gust_kmh: 40, code: 95, condition: "thunderstorm", is_day: 1 };
    const s = sceneFor(row, "day");
    expect(s.lightning).toBe(true);
    expect(s.fx.rain).toBeGreaterThan(0.5);
    expect(lightFor(100, { sunrise: 50_000, sunset: 90_000 })).toBe("night");
  });
});
