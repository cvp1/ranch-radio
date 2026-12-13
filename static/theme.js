"use strict";

// The page's theme (2026-11-19). Loaded in <head>, before the body paints, so
// the page never flashes the wrong colours. The choice lives in this
// browser's localStorage ("rr.theme"); the station's radio and packet tabs are
// same-origin iframes, so one pick reaches them all (the storage event).
// The palettes themselves are themes.css; this file only names them.

const theme = (() => {
  const KEY = "rr.theme";
  const DEFAULT = "midnight";
  // [id, label, background, accent]: the swatch in the menu.
  const THEMES = [
    ["midnight", "Midnight blue", "#060a18", "#6ea8ff"],
    ["classic", "Mint (classic)", "#07090d", "#39e1c6"],
    ["amber", "Amber", "#0c0905", "#ffb547"],
    ["sandstone", "Sandstone", "#120b09", "#e8875b"],
    ["aurora", "Aurora", "#0b0816", "#b18cff"],
    ["forest", "Forest", "#070d0a", "#a6e05c"],
    ["rose", "Rose", "#110811", "#f472d0"],
    ["contrast", "High contrast", "#000000", "#ffd60a"],
    ["x6200", "X6200 (OpenX6X00)", "#08090c", "#e5a823"],
  ];
  const known = (id) => THEMES.some((t) => t[0] === id);

  function get() {
    let id = null;
    try { id = localStorage.getItem(KEY); } catch { /* storage blocked: the default */ }
    return known(id) ? id : DEFAULT;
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
    try { localStorage.setItem(KEY, id); } catch { /* still applies to this page */ }
    apply(id);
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

  function wfStops() {
    const v = getComputedStyle(document.documentElement).getPropertyValue("--wf-stops").trim();
    if (!v) return WF_DEFAULT;
    const stops = v.split(",").map((s) => s.trim().split(/\s+/).map(Number));
    const ok = stops.length >= 2 && stops.every((s) => s.length === 4 && s.every(Number.isFinite)) &&
      stops[0][0] === 0 && stops[stops.length - 1][0] === 1 && stops.every((s, i) => !i || s[0] > stops[i - 1][0]);
    return ok ? stops.map(([p, r, g, b]) => [p, [r, g, b]]) : WF_DEFAULT;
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

  const ICON ='<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 3a9 9 0 1 0 0 18c1.1 0 1.7-.8 1.7-1.7 0-.5-.2-.9-.5-1.2-.3-.3-.5-.7-.5-1.2 0-.9.8-1.7 1.7-1.7H16a5 5 0 0 0 5-5c0-3.9-4-7.2-9-7.2z"/><circle cx="7.5" cy="11" r="1.2"/><circle cx="10.5" cy="7.2" r="1.2"/><circle cx="15" cy="7.5" r="1.2"/></svg>';

  function render(el) {
    const cur = get();
    const open = el.classList.contains("open");
    el.innerHTML = `<button type="button" title="Theme" aria-label="Theme" aria-haspopup="true" aria-expanded="${open}">${ICON}</button>` +
      (open ? `<div class="theme-menu" role="menu">${THEMES.map(([id, label, bg, ac]) =>
        `<button type="button" role="menuitemradio" aria-checked="${id === cur}" data-theme-id="${id}" class="${id === cur ? "on" : ""}">` +
        `<span class="theme-sw" style="background:linear-gradient(90deg,${bg} 50%,${ac} 50%)"></span>${label}</button>`).join("")}</div>` : "");
    el.firstElementChild.onclick = (e) => { e.stopPropagation(); el.classList.toggle("open"); render(el); };
    for (const b of el.querySelectorAll("[data-theme-id]")) {
      b.onclick = (e) => { e.stopPropagation(); el.classList.remove("open"); set(b.dataset.themeId); };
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

  window.addEventListener("storage", (e) => { if (e.key === KEY) apply(get()); });
  document.documentElement.dataset.theme = get();   // before first paint
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", () => { apply(get()); mount(); });
  else { apply(get()); mount(); }

  return { THEMES, DEFAULT, get, set, rgb, wfLut };
})();
