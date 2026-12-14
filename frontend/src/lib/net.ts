/** Network + cache helpers: timeout, retry with backoff, request de-duplication, stale-while-revalidate storage. */

const TIMEOUT_MS = 12_000;
const RETRIES = 2;
const PREFIX = "wgpt:c:";
const MAX_ENTRIES = 12;

export class HttpError extends Error {
  constructor(
    message: string,
    readonly status: number,
  ) {
    super(message);
  }
}

const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));
const retryable = (e: unknown) => !(e instanceof HttpError) || e.status === 429 || e.status >= 500;

export async function getJSON<T>(url: string, signal?: AbortSignal, retries = RETRIES): Promise<T> {
  for (let attempt = 0; ; attempt++) {
    const ctl = new AbortController();
    const stop = () => ctl.abort();
    if (signal?.aborted) stop();
    signal?.addEventListener("abort", stop, { once: true });
    const timer = setTimeout(stop, TIMEOUT_MS);
    try {
      const res = await fetch(url, { signal: ctl.signal, priority: "high" }); // ahead of map tiles
      const body = await res.json().catch(() => null);
      if (!res.ok || body == null || body.error) throw new HttpError(body?.reason ?? `Request failed (${res.status})`, res.status);
      return body as T;
    } catch (e) {
      if (signal?.aborted || attempt >= retries || !retryable(e)) throw e;
    } finally {
      clearTimeout(timer);
      signal?.removeEventListener("abort", stop);
    }
    await sleep(400 * 2 ** attempt + Math.random() * 200);
  }
}

/** Message safe to show to people (no raw "Failed to fetch" / "AbortError"). */
export function friendlyError(e: unknown): string {
  if (typeof navigator !== "undefined" && navigator.onLine === false) return "You're offline. Check your connection and try again.";
  if (e instanceof HttpError && e.status === 429) return "The weather service is busy right now. Try again in a minute.";
  return "The weather service didn't respond. Try again in a moment.";
}

/* ------------------------------------------------------------------ cache */

export interface Entry<T> {
  at: number;
  v: T;
}
const memory = new Map<string, Entry<unknown>>();
const inflight = new Map<string, Promise<unknown>>();

export function peek<T>(key: string, maxAgeMs = Infinity): Entry<T> | null {
  let hit = memory.get(key) as Entry<T> | undefined;
  if (!hit) {
    try {
      const raw = localStorage.getItem(PREFIX + key);
      if (raw) {
        hit = JSON.parse(raw) as Entry<T>;
        memory.set(key, hit);
      }
    } catch {
      /* storage unavailable or corrupt */
    }
  }
  return hit && Date.now() - hit.at < maxAgeMs ? hit : null;
}

function save<T>(key: string, v: T, persist: boolean) {
  const entry: Entry<T> = { at: Date.now(), v };
  memory.set(key, entry);
  if (!persist) return;
  try {
    prune(MAX_ENTRIES - 1);
    localStorage.setItem(PREFIX + key, JSON.stringify(entry));
  } catch {
    /* quota / private mode: the memory copy still works */
  }
}

/** keep only the newest `keep` stored responses */
function prune(keep: number) {
  const mine: [string, number][] = [];
  for (let i = 0; i < localStorage.length; i++) {
    const k = localStorage.key(i);
    if (!k?.startsWith(PREFIX)) continue;
    const at = /^\{"at":(\d+)/.exec(localStorage.getItem(k) ?? "");
    mine.push([k, at ? Number(at[1]) : 0]);
  }
  mine.sort((a, b) => b[1] - a[1]);
  for (const [k] of mine.slice(keep)) localStorage.removeItem(k);
}

/** Fresh cached value, or load it once even if several callers ask at the same time. */
export function cached<T>(key: string, maxAgeMs: number, load: () => Promise<T>, persist = true): Promise<T> {
  const hit = peek<T>(key, maxAgeMs);
  if (hit) return Promise.resolve(hit.v);
  const running = inflight.get(key) as Promise<T> | undefined;
  if (running) return running;
  const p = load()
    .then((v) => {
      save(key, v, persist);
      return v;
    })
    .finally(() => inflight.delete(key));
  inflight.set(key, p);
  return p;
}
