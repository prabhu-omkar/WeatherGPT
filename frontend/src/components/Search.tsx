"use client";

import { LocateFixed, MapPin, Search as SearchIcon, X } from "lucide-react";
import { useEffect, useRef, useState } from "react";

import { friendlyError } from "@/lib/net";
import { type Place, prefetchForecast, searchPlaces } from "@/lib/weather";

// coordinates included, so a tap goes straight to the forecast without a search request
const QUICK: Place[] = [
  { name: "Udupi", sub: "Karnataka, India", lat: 13.33, lon: 74.75 },
  { name: "Bengaluru", sub: "Karnataka, India", lat: 12.97, lon: 77.59 },
  { name: "Mumbai", sub: "Maharashtra, India", lat: 19.07, lon: 72.88 },
  { name: "New Delhi", sub: "Delhi, India", lat: 28.62, lon: 77.21 },
  { name: "Kolkata", sub: "West Bengal, India", lat: 22.56, lon: 88.36 },
  { name: "Chennai", sub: "Tamil Nadu, India", lat: 13.09, lon: 80.28 },
];

export function Search({ onSelect, onLocate, locating }: { onSelect: (p: Place) => void; onLocate: () => void; locating: boolean }) {
  const [q, setQ] = useState("");
  const [results, setResults] = useState<Place[]>([]);
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [active, setActive] = useState(0);
  const box = useRef<HTMLDivElement>(null);

  // resting the mouse on a place loads its forecast early
  const hover = useRef<ReturnType<typeof setTimeout>>(undefined);
  const warm = (p: Place) => ({
    onMouseEnter: () => {
      clearTimeout(hover.current);
      hover.current = setTimeout(() => prefetchForecast(p), 90);
    },
    onMouseLeave: () => clearTimeout(hover.current),
  });

  // debounced autocomplete
  useEffect(() => {
    const name = q.trim();
    if (name.length < 2) {
      setResults([]);
      setError(null);
      return;
    }
    const ctl = new AbortController();
    const id = setTimeout(() => {
      setBusy(true);
      searchPlaces(name, ctl.signal)
        .then((r) => {
          setResults(r);
          setActive(0);
          setError(r.length ? null : `No place called “${name}” found`);
        })
        .catch((e) => !ctl.signal.aborted && setError(friendlyError(e)))
        .finally(() => !ctl.signal.aborted && setBusy(false));
    }, 180);
    return () => {
      clearTimeout(id);
      ctl.abort();
    };
  }, [q]);

  useEffect(() => {
    const close = (e: MouseEvent) => box.current && !box.current.contains(e.target as Node) && setOpen(false);
    document.addEventListener("mousedown", close);
    return () => document.removeEventListener("mousedown", close);
  }, []);

  const pick = (p: Place) => {
    onSelect(p);
    setQ("");
    setResults([]);
    setOpen(false);
    (document.activeElement as HTMLElement | null)?.blur();
  };

  // Enter pressed before the suggestions arrived
  const submit = async () => {
    try {
      const [first] = await searchPlaces(q);
      if (first) pick(first);
      else setError(`No place called “${q.trim()}” found`);
    } catch (e) {
      setError(friendlyError(e));
    }
  };
  const showList = open && q.trim().length >= 2;

  return (
    <div ref={box} className="relative px-6">
      <form
        onSubmit={(e) => {
          e.preventDefault();
          if (results[active]) pick(results[active]);
          else if (q.trim().length >= 2) submit();
        }}
        className="flex items-center gap-2.5 rounded-full border border-white/15 bg-white/10 px-4 py-3 shadow-[inset_0_1px_0_rgba(255,255,255,.1)] transition focus-within:border-white/40 focus-within:bg-white/15"
      >
        <SearchIcon size={16} className="flex-none text-muted" />
        <input
          value={q}
          onChange={(e) => {
            setQ(e.target.value);
            setResults([]); // never let Enter pick a result from the previous text
            setOpen(true);
          }}
          onFocus={() => setOpen(true)}
          onKeyDown={(e) => {
            if (e.key === "ArrowDown") {
              e.preventDefault();
              setActive((a) => Math.max(0, Math.min(a + 1, results.length - 1)));
            } else if (e.key === "ArrowUp") {
              e.preventDefault();
              setActive((a) => Math.max(a - 1, 0));
            } else if (e.key === "Escape") setOpen(false);
          }}
          placeholder="Search a place"
          aria-label="Search location"
          role="combobox"
          aria-expanded={showList}
          aria-controls="place-results"
          aria-autocomplete="list"
          aria-activedescendant={showList && results[active] ? `place-${active}` : undefined}
          autoComplete="off"
          className="min-w-0 flex-1 bg-transparent text-[15.5px] text-ink outline-none placeholder:text-muted [&:focus-visible]:outline-none"
        />
        {q && (
          <button type="button" onClick={() => setQ("")} aria-label="Clear search" className="text-muted hover:text-ink">
            <X size={15} />
          </button>
        )}
        <button
          type="button"
          onClick={onLocate}
          title="Use my location"
          aria-label="Use my location"
          className={`flex-none rounded-full p-1 text-ink-2 hover:text-ink ${locating ? "animate-pulse text-signal" : ""}`}
        >
          <LocateFixed size={16} />
        </button>
      </form>

      {showList && (
        <div id="place-results" role="listbox" aria-label="Places" className="scroll-thin absolute left-6 right-6 top-full z-30 mt-2 max-h-80 overflow-y-auto rounded-3xl border border-white/15 bg-[#0d1430]/90 p-1.5 shadow-[0_24px_60px_-20px_rgba(0,0,0,.8)] backdrop-blur-xl">
          {busy && !results.length && <p className="px-3 py-2 text-sm text-muted">Searching…</p>}
          {error && !busy && <p className="px-3 py-2 text-sm text-muted">{error}</p>}
          {results.map((r, i) => (
            <button
              key={`${r.lat},${r.lon}`}
              id={`place-${i}`}
              type="button"
              role="option"
              aria-selected={i === active}
              {...warm(r)}
              onMouseMove={() => setActive(i)}
              onClick={() => pick(r)}
              className={`flex w-full items-start gap-2.5 rounded-2xl px-3 py-2.5 text-left ${i === active ? "bg-white/10" : ""}`}
            >
              <MapPin size={15} className="mt-0.5 flex-none text-signal" />
              <span className="min-w-0">
                <span className="block truncate text-[14.5px] text-ink">{r.name}</span>
                <span className="block truncate text-[12px] text-muted">{r.sub}</span>
              </span>
            </button>
          ))}
        </div>
      )}

      <div className="mt-3 flex flex-wrap gap-1.5">
        {QUICK.map((p) => (
          <button key={p.name} type="button" {...warm(p)} onClick={() => pick(p)} className="rounded-full bg-white/[0.07] px-3 py-1 text-[12.5px] text-ink-2 transition hover:bg-white/15 hover:text-ink">
            {p.name}
          </button>
        ))}
      </div>
    </div>
  );
}
