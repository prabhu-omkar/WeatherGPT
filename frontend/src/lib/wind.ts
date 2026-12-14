/**
 * Animated wind streamlines on a canvas over the map. The vector field is an
 * inverse-distance blend of the city wind values (screen space), recomputed when
 * the camera moves. Meteorological direction = where the wind blows FROM.
 */
import type { Map as MapboxMap } from "maplibre-gl";

interface Station {
  lon: number;
  lat: number;
  speed: number; // km/h
  dir: number; // degrees, from
}

const CELL = 28; // px between precomputed wind vectors
const COLORS = ["rgba(180,220,255,0.55)", "rgba(120,230,200,0.7)", "rgba(255,220,120,0.8)", "rgba(255,120,110,0.9)"];

export class WindLayer {
  private ctx: CanvasRenderingContext2D;
  private stations: Station[] = [];
  private projected: { x: number; y: number; u: number; v: number }[] = [];
  private particles: { x: number; y: number; age: number }[] = [];
  private grid: ([number, number] | null)[] = [];
  private cols = 0;
  private dirty = true;
  private raf = 0;
  private running = false;

  constructor(private map: MapboxMap, private canvas: HTMLCanvasElement, private count = 1400) {
    this.ctx = canvas.getContext("2d")!;
    map.on("move", this.invalidate);
    map.on("resize", this.resize);
    this.resize();
  }

  setStations(stations: Station[]) {
    this.stations = stations.filter((s) => s.speed != null && s.dir != null);
    this.dirty = true;
  }

  start() {
    if (this.running) return;
    this.running = true;
    this.dirty = true;
    this.canvas.style.opacity = "1";
    this.loop();
  }

  stop() {
    this.running = false;
    cancelAnimationFrame(this.raf);
    this.canvas.style.opacity = "0";
    this.ctx.clearRect(0, 0, this.canvas.width, this.canvas.height);
  }

  destroy() {
    this.stop();
    this.map.off("move", this.invalidate);
    this.map.off("resize", this.resize);
  }

  private resize = () => {
    const c = this.map.getCanvas();
    const dpr = Math.min(window.devicePixelRatio || 1, 1.5);
    this.canvas.width = c.clientWidth * dpr;
    this.canvas.height = c.clientHeight * dpr;
    this.canvas.style.width = `${c.clientWidth}px`;
    this.canvas.style.height = `${c.clientHeight}px`;
    this.ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    this.dirty = true;
  };

  /** the camera moved: old trails no longer match the map */
  private invalidate = () => {
    if (!this.running) return;
    this.dirty = true;
    this.particles = [];
  };

  /** project the stations and blend them onto a coarse grid, once per camera position */
  private rebuild(w: number, h: number) {
    this.dirty = false;
    this.projected = this.stations.map((s) => {
      const p = this.map.project([s.lon, s.lat]);
      const rad = (s.dir * Math.PI) / 180;
      // screen-space velocity (y grows downward)
      return { x: p.x, y: p.y, u: -s.speed * Math.sin(rad), v: s.speed * Math.cos(rad) };
    });
    this.cols = Math.ceil(w / CELL) + 1;
    const rows = Math.ceil(h / CELL) + 1;
    this.grid = Array.from({ length: this.cols * rows }, (_, i) => this.blend((i % this.cols) * CELL, Math.floor(i / this.cols) * CELL));
  }

  private field(x: number, y: number): [number, number] | null {
    return this.grid[Math.round(y / CELL) * this.cols + Math.round(x / CELL)] ?? null;
  }

  private blend(x: number, y: number): [number, number] | null {
    let wu = 0,
      wv = 0,
      wsum = 0,
      nearest = Infinity;
    for (const p of this.projected) {
      const d2 = (p.x - x) ** 2 + (p.y - y) ** 2 + 1;
      nearest = Math.min(nearest, d2);
      const w = 1 / (d2 * d2);
      wu += p.u * w;
      wv += p.v * w;
      wsum += w;
    }
    // no stations within ~250 px: no wind drawn there (e.g. open ocean far from India)
    if (!wsum || nearest > 250 * 250) return null;
    return [wu / wsum, wv / wsum];
  }

  private loop = () => {
    if (!this.running) return;
    const w = this.canvas.clientWidth,
      h = this.canvas.clientHeight,
      ctx = this.ctx;
    if (this.dirty) this.rebuild(w, h);
    // fade previous frame -> trails
    ctx.globalCompositeOperation = "destination-out";
    ctx.fillStyle = "rgba(0,0,0,0.08)";
    ctx.fillRect(0, 0, w, h);
    ctx.globalCompositeOperation = "source-over";

    while (this.particles.length < this.count) {
      this.particles.push({ x: Math.random() * w, y: Math.random() * h, age: Math.random() * 80 });
    }
    ctx.lineWidth = 1.2;
    const paths = COLORS.map(() => new Path2D());
    for (const p of this.particles) {
      const f = this.field(p.x, p.y);
      if (!f || p.age > 90 || p.x < 0 || p.y < 0 || p.x > w || p.y > h) {
        p.x = Math.random() * w;
        p.y = Math.random() * h;
        p.age = 0;
        continue;
      }
      const speed = Math.hypot(f[0], f[1]);
      const k = 0.06; // px per frame per km/h
      const nx = p.x + f[0] * k,
        ny = p.y + f[1] * k;
      const path = paths[speed < 10 ? 0 : speed < 25 ? 1 : speed < 40 ? 2 : 3];
      path.moveTo(p.x, p.y);
      path.lineTo(nx, ny);
      p.x = nx;
      p.y = ny;
      p.age++;
    }
    paths.forEach((path, i) => {
      ctx.strokeStyle = COLORS[i];
      ctx.stroke(path);
    });
    this.raf = requestAnimationFrame(this.loop);
  };
}
