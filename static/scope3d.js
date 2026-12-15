"use strict";

// The 3D waterfall (2026-12-06): the Xiegu X6200's own picture under
// OpenX6X00 (src/waterfall_view.c d3_*, main at e96d159), ported so the page
// looks like the radio's screen beside it: the flat 2D waterfall showed
// a line where the radio showed signals.
//
// What the radio does, and so this: the newest rows stacked into the screen,
// one trace every D3_STEP-th row by its number (the newest always in front),
// each smaller and higher with its age toward a vanishing point on the dial.
// Each row's noise floor is cut away (its 75th percentile level and FLOOR_ADD
// above it) so only signals stand up over a black floor with a grid and walls.
// Drawn front to back with a horizon per column: a trace shows only where it
// rises above every trace in front of it. A pixel's colour is its height on
// the strength scale, the ridges lighter, the back darker. The newest trace is
// drawn over it all as a line in the accent colour, its peaks held a moment.
//
// The radio's defaults (cfg/settings_manager.h): depth 32 traces, tilt 5,
// floor +6 levels, 40 dB the whole height, Strength colours, peaks on; no
// glide (it only smooths the stack between rows). Levels are the waterfall's
// colours, 0..255 from the scope window's bottom to its top (scopeLevels).

const scope3d = (() => {
  const D3_STEP = 3, DEPTH = 32, TILT = 5, FLOOR_ADD = 6, RANGE_3D = 40, PEAK_DECAY = 90;
  const LABEL_H = 18;
  const GRID = [0x2c, 0x38, 0x48], WALL = [0x22, 0x2c, 0x3a];
  // Strength: dark blue at the floor, cyan, green, yellow, orange, red for the strongest.
  const STRENGTH = [0x001048, 0x0030c0, 0x0090ff, 0x00e0c0, 0x40f040, 0xd8f000, 0xffa000, 0xff3000];
  const ACCENT = [0xff, 0x40, 0x20];

  // theme_ramp_palette(s, n, 0): n colours spread evenly over 256 levels.
  const PAL = (() => {
    const out = new Array(256), n = STRENGTH.length;
    for (let i = 0; i < 256; i++) {
      const x = (i / 255) * (n - 1), k = Math.min(n - 2, Math.floor(x)), u = x - k;
      const a = STRENGTH[k], b = STRENGTH[k + 1];
      out[i] = [16, 8, 0].map((sh) => Math.round(((a >> sh) & 255) + (((b >> sh) & 255) - ((a >> sh) & 255)) * u));
    }
    return out;
  })();
  const light = (c) => c.map((v) => v + ((255 - v) / 3 | 0));
  const dim = (c, a) => c.map((v) => (v * a) >> 8);
  const pack = (c) => (255 << 24) | (c[2] << 16) | (c[1] << 8) | c[0];      // ImageData, little endian

  class Waterfall3D {
    constructor() {
      this.rows = [];             // newest first: {lev: Uint8Array, floor, num, start, end}
      this.num = 0;
      this.peak = null; this.peakAt = 0; this.peakKey = "";
      this.off = document.createElement("canvas");
      this.octx = this.off.getContext("2d");
      this.bgKey = ""; this.bg = null;
      this.pal = PAL;
    }

    // The waterfall palette picked in the theme menu (2026-12-15): a 256 x rgb
    // lut (theme.wfLut), or null for this view's own Strength ramp.
    setPalette(lut) {
      this.pal = lut ? Array.from({ length: 256 }, (_, i) => [lut[i * 3], lut[i * 3 + 1], lut[i * 3 + 2]]) : PAL;
    }

    clear() { this.rows = []; this.peak = null; }

    // A line of scope values (0..160, start..end Hz) as the waterfall's colour
    // levels under the window lo .. lo + range, and the row's floor: the level
    // under which three quarters of it are (waterfall_data()).
    push(start, end, data, lo, range) {
      const n = data.length, lev = new Uint8Array(n), hist = new Uint32Array(256);
      for (let i = 0; i < n; i++) {
        const v = Math.max(0, Math.min(255, ((data[i] - lo) * 255 / range) | 0));
        lev[i] = v; hist[v]++;
      }
      let id = 0, c = 0;
      while (id < 255 && (c += hist[id]) < (n * 3) / 4) id++;
      this.rows.unshift({ lev, floor: id, num: ++this.num, start, end });
      if (this.rows.length > DEPTH * D3_STEP + 1) this.rows.length = DEPTH * D3_STEP + 1;
    }

    // A row's levels by view pixel (W across start..end): the highest bin under
    // each, then smoothed 1 4 6 4 1 but never under the pixel itself (d3_levels).
    pixels(row, W, start, end) {
      const raw = new Uint8Array(W), n = row.lev.length, rs = row.start, rw = row.end - row.start;
      for (let x = 0; x < W; x++) {
        const f0 = start + (x / W) * (end - start), f1 = start + ((x + 1) / W) * (end - start);
        let b0 = Math.floor(((f0 - rs) / rw) * n), b1 = Math.ceil(((f1 - rs) / rw) * n);
        if (b1 <= 0 || b0 >= n) continue;
        b0 = Math.max(0, b0); b1 = Math.min(n, Math.max(b1, b0 + 1));
        let v = 0;
        for (let b = b0; b < b1; b++) if (row.lev[b] > v) v = row.lev[b];
        raw[x] = v;
      }
      const lv = new Uint8Array(W), at = (i) => raw[Math.max(0, Math.min(W - 1, i))];
      for (let i = 0; i < W; i++) {
        lv[i] = Math.max(raw[i], (at(i - 2) + 4 * at(i - 1) + 6 * raw[i] + 4 * at(i + 1) + at(i + 2) + 8) >> 4);
      }
      return lv;
    }

    // The floor, its grid, the back and side walls (d3_grid), on the panel colour.
    background(W, H, sc, refs, panel) {
      const key = [W, H, sc.cx | 0, refs.join(","), panel.join(",")].join("|");
      if (key === this.bgKey) return this.bg;
      this.off.width = W; this.off.height = H;
      const c = this.octx;
      c.fillStyle = `rgb(${panel})`; c.fillRect(0, 0, W, H);
      const line = (x0, y0, x1, y1, col, op) => {
        c.strokeStyle = `rgba(${col},${op})`; c.lineWidth = 1;
        c.beginPath(); c.moveTo(x0 + 0.5, y0 + 0.5); c.lineTo(x1 + 0.5, y1 + 0.5); c.stroke();
      };
      const [s1, f1] = place(sc, 1), [, f0] = place(sc, 0);
      const l0 = xAt(sc, 0, s1), r0 = xAt(sc, W - 1, s1);
      for (let k = 0; k <= 4; k++) {
        const [s, f] = place(sc, k / 4);
        line(xAt(sc, 0, s), f, xAt(sc, W - 1, s), f, GRID, k === 0 ? 0.9 : 0.6);
      }
      line(0, f0, l0, f1, GRID, 0.8); line(W - 1, f0, r0, f1, GRID, 0.8);
      for (const x of refs) line(x, f0, xAt(sc, x, s1), f1, GRID, 0.7);
      for (let k = 1; k <= 4; k++) {
        const yb = f1 - (sc.amp * s1 * k) / 4, yf = f0 - (sc.amp * k) / 4;
        line(l0, yb, r0, yb, WALL, 0.8); line(0, yf, l0, yb, WALL, 0.5); line(W - 1, yf, r0, yb, WALL, 0.5);
      }
      const top = f1 - sc.amp * s1;
      line(l0, f1, l0, top, WALL, 0.9); line(r0, f1, r0, top, WALL, 0.9);
      this.bgKey = key;
      this.bg = c.getImageData(0, 0, W, H);
      return this.bg;
    }

    // The picture into ctx (W x H device px, dpr): the view start..end, the
    // dial at cx (device px), refs the frequency scale's lines (device px).
    // Traces are worked out at CSS pixels and scaled; the lines at device px.
    draw(ctx, Wd, Hd, dpr, view) {
      const W = Math.max(8, Math.round(Wd / dpr)), H = Math.max(8, Math.round(Hd / dpr));
      const sc = { hv: H - LABEL_H - 4 };
      sc.amp = sc.hv * (0.75 - 0.04 * TILT);
      sc.rise = sc.hv - sc.amp - 4;
      sc.shrink = 0.9 - 0.05 * TILT;
      sc.cx = view.cx / dpr;
      sc.span = Math.max(1, Math.min(DEPTH * D3_STEP, H - 1));
      const refs = view.refs.map((f) => Math.round(((f - view.start) / (view.end - view.start)) * W));
      const bg = this.background(W, H, sc, refs, view.panel);
      const img = new ImageData(new Uint8ClampedArray(bg.data), W, H);
      const buf = new Uint32Array(img.data.buffer);
      const horizon = new Int16Array(W).fill(H), front = new Float32Array(W).fill(NaN);
      const scale = Math.max(64, Math.min(64 * 256, ((view.range / RANGE_3D) * 256) | 0));

      for (let age = 0; age < this.rows.length && age <= sc.span; age++) {
        const row = this.rows[age];
        if (age > 0 && row.num % D3_STEP) continue;
        const lv = this.pixels(row, W, view.start, view.end), cut = Math.min(row.floor + FLOOR_ADD, 254);
        for (let i = 0; i < W; i++) lv[i] = lv[i] > cut ? Math.min(255, ((lv[i] - cut) * scale) >> 8) : 0;
        this.trace(buf, W, H, sc, lv, age / sc.span, horizon, age === 0 ? front : null);
      }
      this.octx.putImageData(img, 0, 0);     // the background stays cached as ImageData (this.bg)
      ctx.imageSmoothingEnabled = true;
      ctx.drawImage(this.off, 0, 0, W, H, 0, 0, Wd, Hd);

      // The newest trace's held peaks, then the trace itself over it all.
      const [, f0] = place(sc, 0);
      const now = performance.now(), key = `${view.start}|${view.end}|${W}|${H}`;
      let fall = ((now - this.peakAt) / 1000) * PEAK_DECAY * (sc.amp / 255);
      if (!this.peak || this.peakKey !== key || fall > sc.amp) { this.peak = new Float32Array(W).fill(f0); this.peakKey = key; fall = 0; }
      this.peakAt = now;
      for (let x = 0; x < W; x++) {
        const y = Number.isNaN(front[x]) ? f0 : front[x];
        this.peak[x] = Math.min(Math.min(this.peak[x] + fall, f0), y);
      }
      const k = Wd / W;
      const path = (ys, col, op, width, only) => {
        ctx.beginPath();
        let on = false;
        for (let x = 0; x < W; x++) {
          const y = ys[x];
          if (Number.isNaN(y) || (only && y >= f0 - 1)) { on = false; continue; }
          const px = (x + 0.5) * k, py = y * (Hd / H);
          on ? ctx.lineTo(px, py) : ctx.moveTo(px, py);
          on = true;
        }
        ctx.strokeStyle = `rgba(${col},${op})`; ctx.lineWidth = width * dpr; ctx.stroke();
      };
      path(this.peak, light(ACCENT), 0.55, 1, true);
      path(front, ACCENT, 1, 2, false);

      // The reference frequencies at the front edge, under the floor.
      ctx.font = `${10.5 * dpr}px ${view.mono}`;
      ctx.textAlign = "center"; ctx.textBaseline = "top";
      ctx.fillStyle = "rgba(160,172,184,0.75)";
      view.refs.forEach((f, i) => ctx.fillText(view.label(f), refs[i] * k, (f0 + 3) * (Hd / H)));
    }

    // One trace at depth t (0 front, 1 back): d3_trace, its horizon kept.
    trace(buf, W, H, sc, lv, t, horizon, tops) {
      const [s, foot] = place(sc, t);
      const a = (sc.amp * s) / 255, perPx = 1 / a, cx = sc.cx, inv = 1 / s;
      const footPx = foot | 0, footFrac = foot - footPx;
      const x0 = Math.max(0, Math.ceil(cx - cx * s)), x1 = Math.min(W - 1, Math.floor(cx + (W - 1 - cx) * s));
      const fog = 256 - ((t * 150) | 0), bottomMax = (foot | 0) + 1;
      const ridgeOf = new Map(), fill = [];
      let prev = -1;
      for (let x = x0; x <= x1; x++) {
        const u = cx + (x - cx) * inv;
        const i0 = Math.max(0, Math.min(W - 1, u | 0)), i1 = Math.max(i0, Math.min(W - 1, (u + inv) | 0));
        let v;
        if (i1 > i0 + 1) { v = lv[i0]; for (let i = i0 + 1; i < i1; i++) if (lv[i] > v) v = lv[i]; }
        else { const f = u - i0; v = i0 + 1 < W ? (lv[i0] + (lv[i0 + 1] - lv[i0]) * f + 0.5) | 0 : lv[i0]; }
        const topf = Math.max(0, foot - v * a), top = topf | 0;
        if (tops) tops[x] = foot - v * a;
        if (v === 0 || top >= horizon[x]) { prev = -1; continue; }
        const bottom = Math.min(horizon[x], bottomMax);
        const r0 = prev >= 0 ? Math.min(top + 1, prev) : top + 1;
        const r1 = prev >= 0 ? Math.max(top + 1, Math.min(prev, bottom - 1)) : top + 1;
        let ridge = ridgeOf.get(v);
        if (ridge === undefined) { ridge = dim(light(this.pal[v]), fog); ridgeOf.set(v, ridge); }
        const rp = pack(ridge);
        // the top pixel antialiased over what is there
        const cov = 1 - (topf - top), at = top * W + x, d = buf[at];
        buf[at] = pack([0, 8, 16].map((sh, j) => Math.round(((d >> sh) & 255) * (1 - cov) + ridge[j] * cov)));
        for (let y = r0; y < top; y++) buf[y * W + x] = rp;
        for (let y = top + 1; y < bottom; y++) {
          if (y <= r1) { buf[y * W + x] = rp; continue; }
          const k = Math.max(0, footPx - y);
          while (fill.length <= k) {
            const l = Math.max(0, Math.min(255, ((fill.length + footFrac) * perPx) | 0));
            fill.push(pack(dim(this.pal[l], (fog * 3) >> 2)));
          }
          buf[y * W + x] = fill[k];
        }
        horizon[x] = Math.min(r0, top);
        prev = top + 1;
      }
    }
  }

  // Depth t: the trace's scale and its foot (d3_place); a front x at that depth.
  function place(sc, t) { return [1 - (1 - sc.shrink) * t, sc.hv - 2 - t * sc.rise]; }
  function xAt(sc, fx, s) { return sc.cx + (fx - sc.cx) * s; }

  return { Waterfall3D, PAL, ACCENT };
})();
