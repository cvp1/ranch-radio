"use strict";

// The page's theme (2026-11-19). Loaded in <head>, before the body paints, so
// the page never flashes the wrong colours. The choice lives in this
// browser's localStorage ("rr.theme"); the station's radio and packet tabs are
// same-origin iframes, so one pick reaches them all (the storage event).
// The palettes themselves are themes.css; this file only names them.
//
// Distance units live here too (2026-12-16, "rr.units": km or mi), a display
// pick like the theme: one choice for every tab and frame. theme.units.dist(km)
// formats a distance in it; a change fires "rr-units" on window, and each tab
// that shows a distance redraws on it.

const theme = (() => {
  const KEY = "rr.theme";
  const DEFAULT = "midnight";
  // [id, label, background, accent, group]: the swatch in the menu. Group
  // "nexus" (2026-12-15): Nexus's dark themes (themes.css), under their own
  // heading so the radio pages can match the Nexus app beside them.
  const THEMES = [
    ["midnight", "Midnight blue", "#060a18", "#6ea8ff"],
    ["ranch", "Ranch", "#10191c", "#ffad6a"],          // opt-in instrument look (2026-12-19)
    ["classic", "Mint (classic)", "#07090d", "#39e1c6"],
    ["amber", "Amber", "#0c0905", "#ffb547"],
    ["sandstone", "Sandstone", "#120b09", "#e8875b"],
    ["aurora", "Aurora", "#0b0816", "#b18cff"],
    ["forest", "Forest", "#070d0a", "#a6e05c"],
    ["rose", "Rose", "#110811", "#f472d0"],
    ["contrast", "High contrast", "#000000", "#ffd60a"],
    ["x6200", "X6200 (OpenX6X00)", "#08090c", "#e5a823"],
    ["nx-amber-lcd", "Amber LCD", "#0c0a07", "#e9dcc3", "nexus"],
    ["nx-green-lcd", "Green LCD", "#070a08", "#cfe3d1", "nexus"],
    ["nx-blue-vfd", "Blue VFD", "#06090f", "#7fb6ff", "nexus"],
    ["nx-midnight", "Midnight", "#000000", "#4cc9f0", "nexus"],
    ["nx-slate", "Slate", "#14181f", "#88c4d6", "nexus"],
    ["nx-lagoon", "Lagoon", "#001a20", "#66d1d6", "nexus"],
    ["nx-ember", "Ember", "#1a1613", "#89c4c0", "nexus"],
    ["nx-nebula", "Nebula", "#16151e", "#b79bfa", "nexus"],
    ["nx-console", "Console", "#050709", "#6cb4c8", "nexus"],
  ];
  const known = (id) => THEMES.some((t) => t[0] === id);

  // The picks live in localStorage, and here too (2026-12-15): a browser that
  // refuses this site its storage (every call throws) still keeps a pick for
  // this page, and the station hands it to its frames (rrTheme.sync), which
  // no storage event would reach. Storage, when it answers, wins.
  const mem = {};
  function read(k) {
    try { const v = localStorage.getItem(k); if (v !== null) return v; } catch { /* blocked: this page's own */ }
    return mem[k] ?? null;
  }
  function write(k, v) {
    mem[k] = v;
    try { localStorage.setItem(k, v); } catch { /* blocked: this page and its frames only */ }
  }
  // A frame starts from its parent's picks (same origin: the station's radio and packet tabs).
  try {
    const p = window.parent !== window ? window.parent.rrTheme : null;
    if (p) { const c = p.current(); mem[KEY] = c.theme; mem["rr.wf"] = c.wf; if (c.units) mem["rr.units"] = c.units; }
  } catch { /* not same-origin, or no theme there: storage alone */ }

  function get() {
    const id = read(KEY);
    return known(id) ? id : DEFAULT;
  }

  // Each same-origin frame gets the picks now, storage or no storage.
  function syncFrames() {
    for (const f of document.querySelectorAll("iframe")) {
      try { f.contentWindow.rrTheme?.sync(get(), wfGet(), unitsGet()); } catch { /* another origin */ }
    }
  }

  function apply(id) {
    const t = THEMES.find((x) => x[0] === id) || THEMES[0];
    document.documentElement.dataset.theme = t[0];
    const meta = document.querySelector('meta[name="theme-color"]');
    if (meta) meta.content = t[2];
    // Canvases (waterfall, scopes) read their colours from CSS; tell them.
    window.dispatchEvent(new CustomEvent("rr-theme", { detail: t[0] }));
    for (const el of document.querySelectorAll(".theme-pick")) render(el);
  }

  function set(id) {
    if (!known(id)) return;
    write(KEY, id);
    apply(id);
    syncFrames();
  }

  // "r, g, b" of a CSS variable that holds one (e.g. --accent-rgb), as numbers.
  function rgb(name, fallback) {
    const v = getComputedStyle(document.documentElement).getPropertyValue(name).trim();
    const p = v.split(",").map(Number);
    return p.length === 3 && p.every((n) => Number.isFinite(n)) ? p : fallback;
  }

  // The waterfall's colours, 256 levels of r, g, b (2026-12-06): the theme's
  // --wf-stops ("pos r g b, ..."), or these, the page's own since the start.
  // The radio page's scope and the Shack's mini scopes both draw with it.
  const WF_DEFAULT = [[0, [4, 6, 10]], [0.22, [10, 30, 72]], [0.42, [14, 96, 140]], [0.58, [32, 200, 180]],
    [0.74, [245, 215, 80]], [0.88, [255, 120, 60]], [1, [255, 250, 240]]];

  // "pos r g b, ..." (the --wf-stops form) to [[pos, [r, g, b]], ...], or null.
  function parseStops(v) {
    if (!v) return null;
    const stops = v.split(",").map((s) => s.trim().split(/\s+/).map(Number));
    const ok = stops.length >= 2 && stops.every((s) => s.length === 4 && s.every(Number.isFinite)) &&
      stops[0][0] === 0 && stops[stops.length - 1][0] === 1 && stops.every((s, i) => !i || s[0] > stops[i - 1][0]);
    return ok ? stops.map(([p, r, g, b]) => [p, [r, g, b]]) : null;
  }

  // The waterfall's own palette (2026-12-15), chosen apart from the page's
  // theme and kept in "rr.wf": "theme" follows the theme (its --wf-stops, or
  // the page's own), the rest are fixed. [id, label, stops or null].
  // Blue, Viridis, Inferno, Cividis, SDR green and Amber CRT are Nexus's
  // (colormaps.ts, v1.26.1), sampled in linear light as Nexus draws them; each
  // Nexus theme's Match theme is one of them (2026-12-15).
  // x6200 is the X6200 theme's --wf-stops (themes.css), copied:
  // tests/waterfall_theme_page_test.py fails when the two differ.
  const WF_KEY = "rr.wf";
  const WATERFALLS = [
    ["theme", "Match theme", null],
    ["ranch", "Ranch Radio", WF_DEFAULT],
    ["x6200", "X6200 (gauss)", parseStops(
      "0 0 0 33, 0.0627 0 4 81, 0.125 0 16 120, 0.188 0 41 135, 0.251 3 78 124, " +
      "0.314 10 125 94, 0.376 26 161 63, 0.439 53 177 41, 0.502 95 169 29, 0.565 145 146 29, " +
      "0.627 195 119 38, 0.69 228 104 54, 0.753 242 104 77, 0.816 241 120 108, 0.878 235 153 148, " +
      "0.941 237 197 196, 1 255 255 255")],
    ["blue", "Blue (Nexus)", [[0, [0, 0, 16]], [0.0625, [0, 9, 41]], [0.125, [0, 16, 56]], [0.1875, [0, 25, 74]], [0.25, [0, 37, 97]], [0.3125, [0, 45, 115]], [0.375, [0, 61, 137]], [0.4375, [0, 76, 158]], [0.5, [0, 88, 176]], [0.5625, [17, 113, 196]], [0.625, [27, 133, 213]], [0.6875, [56, 152, 228]], [0.75, [95, 175, 240]], [0.8125, [121, 194, 251]], [0.875, [172, 216, 255]], [0.9375, [219, 236, 255]], [1, [255, 255, 255]]]],
    ["viridis", "Viridis", [[0, [68, 1, 84]], [0.0625, [70, 30, 106]], [0.125, [71, 45, 123]], [0.1875, [65, 67, 131]], [0.25, [59, 82, 139]], [0.3125, [52, 100, 141]], [0.375, [44, 114, 142]], [0.4375, [39, 131, 141]], [0.5, [33, 145, 140]], [0.5625, [37, 160, 134]], [0.625, [40, 174, 128]], [0.6875, [73, 188, 114]], [0.75, [94, 201, 98]], [0.8125, [141, 211, 78]], [0.875, [173, 220, 48]], [0.9375, [218, 226, 43]], [1, [253, 231, 37]]]],
    ["cividis", "Cividis", [[0, [0, 34, 78]], [0.0625, [10, 45, 97]], [0.125, [18, 53, 112]], [0.1875, [44, 64, 110]], [0.25, [59, 73, 108]], [0.3125, [75, 84, 109]], [0.375, [87, 93, 109]], [0.4375, [100, 104, 112]], [0.5, [112, 113, 115]], [0.5625, [126, 125, 118]], [0.625, [138, 135, 121]], [0.6875, [152, 146, 119]], [0.75, [165, 156, 116]], [0.8125, [181, 168, 111]], [0.875, [195, 179, 105]], [0.9375, [227, 208, 85]], [1, [254, 232, 56]]]],
    ["inferno", "Inferno", [[0, [0, 0, 4]], [0.0625, [17, 6, 46]], [0.125, [27, 12, 65]], [0.1875, [56, 12, 89]], [0.25, [74, 12, 107]], [0.3125, [100, 21, 108]], [0.375, [120, 28, 109]], [0.4375, [145, 37, 103]], [0.5, [165, 44, 96]], [0.5625, [188, 57, 84]], [0.625, [207, 68, 70]], [0.6875, [223, 89, 56]], [0.75, [237, 105, 37]], [0.8125, [244, 132, 26]], [0.875, [251, 154, 6]], [0.9375, [252, 212, 120]], [1, [252, 255, 164]]]],
    ["sdr-green", "SDR green", [[0, [0, 0, 0]], [0.0625, [0, 19, 0]], [0.125, [0, 30, 0]], [0.1875, [0, 39, 0]], [0.25, [0, 57, 0]], [0.3125, [0, 72, 0]], [0.375, [0, 84, 0]], [0.4375, [0, 102, 0]], [0.5, [0, 120, 0]], [0.5625, [0, 136, 0]], [0.625, [12, 154, 12]], [0.6875, [30, 176, 30]], [0.75, [41, 195, 41]], [0.8125, [68, 211, 68]], [0.875, [123, 227, 123]], [0.9375, [157, 242, 157]], [1, [184, 255, 184]]]],
    ["amber-crt", "Amber CRT", [[0, [0, 0, 0]], [0.0625, [13, 5, 0]], [0.125, [21, 11, 0]], [0.1875, [36, 20, 0]], [0.25, [56, 32, 0]], [0.3125, [70, 41, 0]], [0.375, [95, 59, 0]], [0.4375, [119, 77, 0]], [0.5, [138, 90, 0]], [0.5625, [169, 114, 0]], [0.625, [194, 133, 0]], [0.6875, [215, 151, 13]], [0.75, [233, 171, 35]], [0.8125, [250, 189, 47]], [0.875, [255, 207, 114]], [0.9375, [255, 224, 164]], [1, [255, 240, 200]]]],
    ["rainbow", "Rainbow", [[0, [0, 0, 40]], [0.2, [0, 60, 255]], [0.4, [0, 220, 220]], [0.6, [60, 230, 40]], [0.8, [255, 200, 0]], [1, [255, 30, 0]]]],
    ["gray", "Grayscale", [[0, [0, 0, 0]], [1, [255, 255, 255]]]],
  ];
  const wfKnown = (id) => WATERFALLS.some((w) => w[0] === id);

  function wfGet() {
    const id = read(WF_KEY);
    return wfKnown(id) ? id : "theme";
  }

  function wfSet(id) {
    if (!wfKnown(id)) return;
    write(WF_KEY, id);
    apply(get());                      // the canvases rebuild their colours on rr-theme
    syncFrames();
  }

  function wfStops() {
    const pick = WATERFALLS.find((w) => w[0] === wfGet());
    if (pick && pick[2]) return pick[2];
    return parseStops(getComputedStyle(document.documentElement).getPropertyValue("--wf-stops").trim()) || WF_DEFAULT;
  }

  // A palette's swatch: its stops as a CSS gradient. "Match theme" shows the theme's.
  function wfGradient(stops) {
    return `linear-gradient(90deg,${stops.map(([p, [r, g, b]]) => `rgb(${r},${g},${b}) ${Math.round(p * 100)}%`).join(",")})`;
  }

  function wfLut() {
    const stops = wfStops();
    const lut = new Uint8ClampedArray(256 * 3);
    for (let i = 0; i < 256; i++) {
      const t = i / 255;
      let k = 1; while (k < stops.length - 1 && stops[k][0] < t) k++;
      const [t0, c0] = stops[k - 1], [t1, c1] = stops[k];
      const u = (t - t0) / (t1 - t0);
      for (let j = 0; j < 3; j++) lut[i * 3 + j] = c0[j] + (c1[j] - c0[j]) * u;
    }
    return lut;
  }

  // Distance units: km (the default, what every tab showed before) or mi.
  const UNITS_KEY = "rr.units";
  const UNITS = [["km", "Kilometres (km)"], ["mi", "Miles (mi)"]];
  const KM_PER_MI = 1.609344;
  function unitsGet() { return read(UNITS_KEY) === "mi" ? "mi" : "km"; }
  function unitsApply() {
    window.dispatchEvent(new CustomEvent("rr-units", { detail: unitsGet() }));
    for (const el of document.querySelectorAll(".theme-pick")) render(el);
  }
  function unitsSet(u) {
    if (!UNITS.some((x) => x[0] === u)) return;
    write(UNITS_KEY, u);
    unitsApply();
    syncFrames();
  }
  // A distance in km, as a number in the chosen unit.
  const unitsOf = (km) => (unitsGet() === "mi" ? km / KM_PER_MI : km);
  // "1,234 km" or "767 mi". fine: one decimal under 10 (a mesh hop); bare: the number alone.
  function dist(km, { fine = false, bare = false } = {}) {
    if (km == null || !Number.isFinite(Number(km))) return "";
    const v = unitsOf(Number(km));
    const n = fine && v < 10 ? v.toFixed(1) : Math.round(v).toLocaleString();
    return bare ? n : `${n} ${unitsGet()}`;
  }

  const ICON ='<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 3a9 9 0 1 0 0 18c1.1 0 1.7-.8 1.7-1.7 0-.5-.2-.9-.5-1.2-.3-.3-.5-.7-.5-1.2 0-.9.8-1.7 1.7-1.7H16a5 5 0 0 0 5-5c0-3.9-4-7.2-9-7.2z"/><circle cx="7.5" cy="11" r="1.2"/><circle cx="10.5" cy="7.2" r="1.2"/><circle cx="15" cy="7.5" r="1.2"/></svg>';

  function render(el) {
    const cur = get(), wcur = wfGet(), ucur = unitsGet();
    const open = el.classList.contains("open");
    // "Match theme"'s swatch: what the current theme gives the waterfall.
    const themeStops = () => parseStops(getComputedStyle(document.documentElement).getPropertyValue("--wf-stops").trim()) || WF_DEFAULT;
    el.innerHTML = `<button type="button" title="Display: theme, waterfall, distance" aria-label="Display" aria-haspopup="true" aria-expanded="${open}">${ICON}</button>` +
      (open ? `<div class="theme-menu" role="menu">` +
        `<div class="theme-head" role="presentation">Theme</div>` +
        THEMES.map(([id, label, bg, ac, group], i) =>
          (group && group !== THEMES[i - 1]?.[4] ? `<div class="theme-head" role="presentation">Nexus</div>` : "") +
          `<button type="button" role="menuitemradio" aria-checked="${id === cur}" data-theme-id="${id}" class="${id === cur ? "on" : ""}">` +
          `<span class="theme-sw" style="background:linear-gradient(90deg,${bg} 50%,${ac} 50%)"></span>${label}</button>`).join("") +
        `<div class="theme-head" role="presentation">Waterfall</div>` +
        WATERFALLS.map(([id, label, stops]) =>
          `<button type="button" role="menuitemradio" aria-checked="${id === wcur}" data-wf-id="${id}" class="${id === wcur ? "on" : ""}">` +
          `<span class="theme-sw" style="background:${wfGradient(stops || themeStops())}"></span>${label}</button>`).join("") +
        `<div class="theme-head" role="presentation">Distance</div>` +
        UNITS.map(([id, label]) =>
          `<button type="button" role="menuitemradio" aria-checked="${id === ucur}" data-units-id="${id}" class="${id === ucur ? "on" : ""}">` +
          `<span class="theme-sw theme-unit">${id}</span>${label}</button>`).join("") +
        (window.rrShortcuts ? `<button type="button" role="menuitem" class="theme-keys"><span class="theme-sw theme-unit">?</span>Keyboard shortcuts</button>` : "") +
        `</div>` : "");
    el.firstElementChild.onclick = (e) => { e.stopPropagation(); el.classList.toggle("open"); render(el); };
    const keys = el.querySelector(".theme-keys");
    if (keys) keys.onclick = (e) => { e.stopPropagation(); el.classList.remove("open"); render(el); window.rrShortcuts.show(); };
    for (const b of el.querySelectorAll("[data-theme-id]")) {
      b.onclick = (e) => { e.stopPropagation(); el.classList.remove("open"); set(b.dataset.themeId); };
    }
    for (const b of el.querySelectorAll("[data-wf-id]")) {
      b.onclick = (e) => { e.stopPropagation(); el.classList.remove("open"); wfSet(b.dataset.wfId); };
    }
    for (const b of el.querySelectorAll("[data-units-id]")) {
      b.onclick = (e) => { e.stopPropagation(); el.classList.remove("open"); unitsSet(b.dataset.unitsId); };
    }
  }

  // A picker goes wherever a page puts <span class="theme-pick"></span>.
  function mount() {
    for (const el of document.querySelectorAll(".theme-pick")) render(el);
    document.addEventListener("click", (e) => {
      for (const el of document.querySelectorAll(".theme-pick.open")) {
        if (!el.contains(e.target)) { el.classList.remove("open"); render(el); }
      }
    });
    document.addEventListener("keydown", (e) => {
      if (e.key !== "Escape") return;
      for (const el of document.querySelectorAll(".theme-pick.open")) { el.classList.remove("open"); render(el); }
    });
  }

  window.addEventListener("storage", (e) => {
    if (e.key === KEY || e.key === WF_KEY) apply(get());
    if (e.key === UNITS_KEY) unitsApply();
  });
  // The station's handle on a frame's picks (and a frame's on its parent's).
  window.rrTheme = {
    current: () => ({ theme: get(), wf: wfGet(), units: unitsGet() }),
    sync(t, w, u) {
      const was = unitsGet();
      mem[KEY] = t; mem[WF_KEY] = w; if (u) mem[UNITS_KEY] = u;
      apply(get());
      if (unitsGet() !== was) unitsApply();
    },
  };
  document.documentElement.dataset.theme = get();   // before first paint
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", () => { apply(get()); mount(); });
  else { apply(get()); mount(); }

  return { THEMES, DEFAULT, get, set, rgb, wfLut, WATERFALLS, wfGet, wfSet,
           units: { get: unitsGet, set: unitsSet, of: unitsOf, dist, UNITS, KM_PER_MI } };
})();
