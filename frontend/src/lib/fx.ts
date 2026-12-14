/**
 * Weather particles drawn on a canvas over the map: rain streaks angled by the
 * real wind, snow with depth/parallax, and drifting cloud shadows. Intensities
 * (0..1) come from forecast data via scene.ts. Fog, light tint and lightning
 * are CSS layers in MapStage.
 */
export interface FxParams {
  rain: number;
  snow: number;
  cloud: number;
  windDir: number; // degrees, meteorological (from)
  windKmh: number;
}

interface Drop {
  x: number;
  y: number;
  z: number; // depth 0.3 (far) .. 1 (near)
  len: number;
}

export class WeatherFx {
  private ctx: CanvasRenderingContext2D;
  private drops: Drop[] = [];
  private flakes: (Drop & { sway: number })[] = [];
  private noise: HTMLCanvasElement | null = null; // built on first use (it is costly)
  private shaded: { level: number; tex: HTMLCanvasElement } | null = null;
  private offset = [0, 0, 0, 0];
  private p: FxParams = { rain: 0, snow: 0, cloud: 0, windDir: 0, windKmh: 0 };
  private visible = 0; // eased 0..1, fades effects in/out with zoom
  private target = 0;
  private raf = 0;
  private last = 0;

  constructor(private canvas: HTMLCanvasElement) {
    this.ctx = canvas.getContext("2d")!;
    this.resize();
    window.addEventListener("resize", this.resize);
  }

  set(p: FxParams, visible: boolean) {
    this.p = p;
    this.target = visible && (p.rain > 0 || p.snow > 0 || p.cloud >= 0.05) ? 1 : 0;
    if (!this.raf && this.target) {
      this.last = 0;
      this.raf = requestAnimationFrame(this.frame);
    }
  }

  destroy() {
    cancelAnimationFrame(this.raf);
    window.removeEventListener("resize", this.resize);
  }

  private resize = () => {
    const dpr = Math.min(window.devicePixelRatio || 1, 1.25); // soft particles do not need full resolution
    const { clientWidth: w, clientHeight: h } = this.canvas;
    this.canvas.width = w * dpr;
    this.canvas.height = h * dpr;
    this.ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  };

  private frame = (now: number) => {
    const dt = Math.min(0.05, (now - (this.last || now)) / 1000);
    this.last = now;
    this.visible += (this.target - this.visible) * Math.min(1, dt * 2.5);
    const w = this.canvas.clientWidth,
      h = this.canvas.clientHeight,
      ctx = this.ctx;
    ctx.clearRect(0, 0, w, h);
    if (this.visible > 0.01) {
      this.drawClouds(ctx, w, h, dt);
      this.drawRain(ctx, w, h, dt);
      this.drawSnow(ctx, w, h, dt);
    } else if (!this.target) {
      this.raf = 0; // nothing to draw: stop until set() asks for effects again
      return;
    }
    this.raf = requestAnimationFrame(this.frame);
  };

  /** cloud texture, darkened for rain (pre-tinted, because ctx.filter is slow on every frame) */
  private cloudTexture(rainy: number): HTMLCanvasElement {
    this.noise ??= makeCloudTexture(512);
    const level = Math.round(rainy * 10) / 10;
    if (level <= 0.1) return this.noise;
    if (this.shaded?.level !== level) {
      const tex = document.createElement("canvas");
      tex.width = tex.height = 512;
      const c = tex.getContext("2d")!;
      c.drawImage(this.noise, 0, 0);
      c.globalCompositeOperation = "source-in";
      const g = Math.round(255 * (1 - level * 0.45));
      c.fillStyle = `rgb(${g},${g},${g})`;
      c.fillRect(0, 0, 512, 512);
      this.shaded = { level, tex };
    }
    return this.shaded.tex;
  }

  /** wind pushes particles downwind (screen x); "from" 270 (westerly) -> moves right */
  private drift() {
    const rad = (this.p.windDir * Math.PI) / 180;
    return -Math.sin(rad) * Math.min(this.p.windKmh, 60) * 6;
  }

  private drawRain(ctx: CanvasRenderingContext2D, w: number, h: number, dt: number) {
    const want = Math.round(this.p.rain * 900 * this.visible);
    while (this.drops.length < want) this.drops.push(this.spawn(w, h, true));
    if (this.drops.length > want) this.drops.length = want;
    if (!want) return;
    const vx = this.drift();
    ctx.lineCap = "round";
    for (const d of this.drops) {
      const vy = 1500 * d.z;
      d.x += vx * d.z * dt;
      d.y += vy * dt;
      if (d.y > h + 20 || d.x < -40 || d.x > w + 40) Object.assign(d, this.spawn(w, h, false));
      const k = d.len / vy;
      ctx.strokeStyle = `rgba(214,224,236,${(0.18 + 0.4 * d.z) * this.visible})`;
      ctx.lineWidth = 0.6 + d.z * 0.9;
      ctx.beginPath();
      ctx.moveTo(d.x, d.y);
      ctx.lineTo(d.x - vx * d.z * k, d.y - d.len);
      ctx.stroke();
    }
  }

  private drawSnow(ctx: CanvasRenderingContext2D, w: number, h: number, dt: number) {
    const want = Math.round(this.p.snow * 700 * this.visible);
    while (this.flakes.length < want) this.flakes.push({ ...this.spawn(w, h, true), sway: Math.random() * 6.28 });
    if (this.flakes.length > want) this.flakes.length = want;
    if (!want) return;
    const vx = this.drift() * 0.35;
    ctx.fillStyle = `rgba(255,255,255,${0.85 * this.visible})`;
    for (const f of this.flakes) {
      f.sway += dt * (1 + f.z);
      f.x += (vx * f.z + Math.sin(f.sway) * 18) * dt;
      f.y += 90 * f.z * dt + 20 * dt;
      if (f.y > h + 10 || f.x < -20 || f.x > w + 20) Object.assign(f, this.spawn(w, h, false));
      ctx.globalAlpha = 0.35 + 0.65 * f.z;
      ctx.beginPath();
      ctx.arc(f.x, f.y, 0.8 + f.z * 2.2, 0, 6.283);
      ctx.fill();
    }
    ctx.globalAlpha = 1;
  }

  /** two parallax layers of tiled fBm noise drifting with the wind: a believable cloud deck */
  private drawClouds(ctx: CanvasRenderingContext2D, w: number, h: number, dt: number) {
    const cover = this.p.cloud * this.visible;
    if (cover < 0.05) return;
    const rad = (this.p.windDir * Math.PI) / 180;
    const speed = 8 + Math.min(this.p.windKmh, 50) * 0.8;
    const dx = -Math.sin(rad) * speed,
      dy = Math.cos(rad) * speed * 0.5;
    const layers: [number, number, number][] = [
      [0.55, 1.6, 0], // far, big, slow
      [0.85, 1.0, 2], // near, smaller, faster
    ];
    const tex = this.cloudTexture(Math.min(1, this.p.rain * 1.5));
    for (const [k, scale, o] of layers) {
      this.offset[o] = (this.offset[o] + dx * k * dt) % (512 * scale);
      this.offset[o + 1] = (this.offset[o + 1] + dy * k * dt) % (512 * scale);
      ctx.save();
      ctx.globalAlpha = Math.min(0.75, cover * (o ? 0.55 : 0.4));
      const size = 512 * scale;
      for (let x = (this.offset[o] % size) - size; x < w; x += size)
        for (let y = (this.offset[o + 1] % size) - size; y < h; y += size) ctx.drawImage(tex, x, y, size, size);
      ctx.restore();
    }
  }

  private spawn(w: number, h: number, anywhere: boolean): Drop {
    const z = 0.3 + Math.random() * 0.7;
    return { x: Math.random() * (w + 80) - 40, y: anywhere ? Math.random() * h : -20 - Math.random() * 60, z, len: 10 + z * 22 };
  }
}

/** Seamless fBm value-noise cloud texture (white, alpha = density), generated once. */
function makeCloudTexture(n: number): HTMLCanvasElement {
  const c = document.createElement("canvas");
  c.width = c.height = n;
  const ctx = c.getContext("2d")!;
  const img = ctx.createImageData(n, n);
  const grid = (g: number) => Array.from({ length: g * g }, () => Math.random());
  const octaves = [4, 8, 16, 32].map((g) => ({ g, v: grid(g) }));
  const smooth = (t: number) => t * t * (3 - 2 * t);
  const sample = ({ g, v }: { g: number; v: number[] }, x: number, y: number) => {
    const fx = (x / n) * g,
      fy = (y / n) * g;
    const x0 = Math.floor(fx),
      y0 = Math.floor(fy);
    const tx = smooth(fx - x0),
      ty = smooth(fy - y0);
    const at = (i: number, j: number) => v[((j + g) % g) * g + ((i + g) % g)]; // wraps -> seamless tile
    const a = at(x0, y0) + (at(x0 + 1, y0) - at(x0, y0)) * tx;
    const b = at(x0, y0 + 1) + (at(x0 + 1, y0 + 1) - at(x0, y0 + 1)) * tx;
    return a + (b - a) * ty;
  };
  for (let y = 0; y < n; y++)
    for (let x = 0; x < n; x++) {
      let v = 0,
        amp = 0.55;
      for (const o of octaves) {
        v += sample(o, x, y) * amp;
        amp *= 0.5;
      }
      const d = Math.max(0, Math.min(1, (v - 0.48) * 2.6)); // threshold -> distinct cloud shapes
      const i = (y * n + x) * 4;
      img.data[i] = img.data[i + 1] = img.data[i + 2] = 255;
      img.data[i + 3] = Math.round(d * d * 255);
    }
  ctx.putImageData(img, 0, 0);
  return c;
}
