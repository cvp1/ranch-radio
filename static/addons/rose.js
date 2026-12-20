"use strict";

// The Rose tab: where you're worked, by compass bearing, from the station's
// own logbook (2026-12-16).
//
//   chips     source (Worked: the logbook's QSOs; Heard: PSKReporter's reports
//             of your signal, counted by the station as they come in), view
//             (Count or Range), band (All or one), mode (All, FT8, FT4,
//             SSB...), and window (Worked: this month, 3 months, 12 months,
//             all, calendar months UTC; Heard: the last 24 hours, 7 days, this month, all)
//   Count     16 lobes from your grid: length is QSOs that way (rings at a
//             quarter, half, three quarters and all of the busiest lobe), the
//             dot's colour the mean SNR they gave you there, data modes only.
//             Hover a dot for the count, SNR and farthest station.
//   Range     the same 16 directions cut by distance rings (the index's
//             RING_EDGES: regional, one F2 hop, two hops, long haul, beyond),
//             each cell in one of five blue steps (RRUI.roseView's
//             gridBreaks: quantiles of the cells shown). A smooth fade (log,
//             then square root) left a 40 and a 400 looking alike; distinct
//             steps of one hue, checked for contrast against the dark page,
//             tell them apart (2026-12-16). Ring radii are
//             the square root of distance out to the antipode (20,000 km): a
//             map's order, without the first 1,000 km shrinking to a dot.
//             Hover a cell for its count, SNR and farthest station.
//   bands     QSOs per band under the mode and window; click one to pick it
//   farthest  the farthest station worked in each direction
//
// Server: addons/rose.py (logsync_rose.RoseIndex.view(), whole on hello and
// again on each rebuild; the heard layer, rose_heard.HeardStore.view(), as
// snap.heard, again on each PSKReporter answer that adds reports). The sums are RRUI.roseView (static/ui/rose-view.js),
// which this script loads itself (no page loads it: a broken helper breaks
// this tab alone, and tests/affected.py picks only the Rose tab's runs for it).
// Read-only. Uses common.js (esc, store).

(() => {
  const POINTS = ["N", "NNE", "NE", "ENE", "E", "ESE", "SE", "SSE", "S", "SSW", "SW", "WSW", "W", "WNW", "NW", "NNW"];
  const WINDOWS = [[1, "Month"], [3, "3 mo"], [12, "12 mo"], [0, "All"]];
  const TONES = [["good", "≥ 0 dB"], ["fair", "0 to −10"], ["weak", "−10 to −18"], ["faint", "< −18"], ["none", "no SNR"]];
  const VIEWS = [["count", "Count"], ["range", "Range"]];
  const SOURCES = [["worked", "Worked"], ["heard", "Heard"]];
  const HEARD_WINDOWS = [["h24", "24 h"], ["d7", "7 days"], ["m1", "Month"], ["all", "All"]];
  const ANTIPODE_KM = 20000;
  const C = 130, R = 100;                          // the rose's centre and outer ring, in SVG units
  let body = null, snap = {};
  const pick = { band: store.get("rose.band", "All"), mode: store.get("rose.mode", "All"), months: Number(store.get("rose.months", 0)) || 0,
                 view: store.get("rose.view", "count") === "range" ? "range" : "count",
                 source: store.get("rose.source", "worked") === "heard" ? "heard" : "worked",
                 hwin: (({ d1: "h24" })[store.get("rose.hwin", "")] || store.get("rose.hwin", "")) };   // d1 was "Today" (a UTC day) until 2026-12-17
  if (!HEARD_WINDOWS.some(([v]) => v === pick.hwin)) pick.hwin = "all";
  const heard = () => pick.source === "heard";
  const noun = (n) => (heard() ? `spot${n === 1 ? "" : "s"}` : `QSO${n === 1 ? "" : "s"}`);

  const xy = (i, r) => {                           // sector i's direction at radius r; 0 = up (N), clockwise
    const a = (i * 22.5 - 90) * Math.PI / 180;
    return [C + r * Math.cos(a), C + r * Math.sin(a)];
  };
  const at = (deg, r) => {                         // a bearing in degrees at radius r
    const a = (deg - 90) * Math.PI / 180;
    return [C + r * Math.cos(a), C + r * Math.sin(a)];
  };
  const rOf = (kmv) => R * Math.sqrt(Math.min(kmv, ANTIPODE_KM) / ANTIPODE_KM);
  const f1 = (v) => v.toFixed(1);
  const db = (v) => (v === null ? "no SNR" : `${v > 0 ? "+" : ""}${v} dB`);
  // Distances in the page's unit (theme.js: rr.units, km or mi); km without it.
  const U = typeof theme !== "undefined" && theme.units ? theme.units : null;
  const unit = () => (U ? U.get() : "km");
  const km = (v) => (U ? U.dist(v) : `${Math.round(v).toLocaleString()} km`);
  const short = (v) => {                           // a ring edge, compact: "620", "2.5k", "8.1k"
    const x = U ? U.of(v) : v;
    return x >= 1000 ? `${(Math.round(x / 100) / 10).toLocaleString()}k` : `${Math.round(x / 10) * 10}`;
  };
  const UNIT_CHIPS = [["km", "km"], ["mi", "mi"]];
  const ready = () => !!(globalThis.RRUI && RRUI.roseView);
  let helper = "";                                 // "" | "loading" | "failed"
  function loadHelper() {
    if (ready() || helper) return;
    helper = "loading";
    const s = document.createElement("script");
    s.src = "static/ui/rose-view.js";
    s.onload = () => { helper = ""; render(); heardChanged(); };
    s.onerror = () => { helper = "failed"; render(); heardChanged(); };
    document.head.appendChild(s);
  }

  // The Heard layer for the station page's Companion (2026-12-19): this
  // tab's own merged snapshot, read-only, through a getter (a view opened
  // later reads it then) and an event when it changes. No second index, no
  // socket, no command: Companion counts it with the same RRUI.roseView.
  let on = false;                                  // a hello or a merged event since the last off
  globalThis.RRUI ??= {};
  globalThis.RRUI.readHeard = () => ({
    on, heard: on ? snap.heard ?? null : null, reason: on ? snap.heard_why || "" : "",
    call: on ? snap.heard_call || "" : "", ready: ready(), helper,
  });
  function heardChanged() { window.dispatchEvent(new Event("rr:heard-changed")); }
  loadHelper();

  function chips(list, cur, key, label) {
    return `<div class="rose-chips" role="group" aria-label="${esc(label)}"><span class="rose-k">${esc(label)}</span>` +
      list.map(([v, txt]) => `<button class="chip chip-mini${v === cur ? " on" : ""}" data-${key}="${esc(String(v))}" aria-pressed="${v === cur}">${esc(txt)}</button>`).join("") + "</div>";
  }

  function rose(v) {
    const peak = v.peak || 1;
    const rings = [0.25, 0.5, 0.75, 1].map((f) => `<circle class="rose-ring" cx="${C}" cy="${C}" r="${R * f}"/>`).join("");
    const spokes = POINTS.map((p, i) => {
      const [x, y] = xy(i, R), [lx, ly] = xy(i, R + 16);
      return `<line class="rose-spoke" x1="${C}" y1="${C}" x2="${f1(x)}" y2="${f1(y)}"/>` +
        `<text class="rose-pt${i % 4 ? "" : " card"}" x="${f1(lx)}" y="${f1(ly + 3)}">${p}</text>`;
    }).join("");
    const tips = v.sectors.map((s, i) => xy(i, s.n ? Math.max(4, R * s.n / peak) : 0));
    const poly = v.total ? `<polygon class="rose-lobe" points="${tips.map(([x, y]) => `${f1(x)},${f1(y)}`).join(" ")}"/>` : "";
    const dots = v.sectors.map((s, i) => {
      if (!s.n) return "";
      const [x, y] = tips[i];
      const tip = `${POINTS[i]}: ${s.n.toLocaleString()} ${noun(s.n)}, ${db(s.snr)}${s.snrN ? ` (${s.snrN} reports)` : ""}` +
        (s.far ? `; farthest ${s.far}, ${km(s.km)}` : "");
      return `<circle class="rose-dot ${s.tone}" cx="${f1(x)}" cy="${f1(y)}" r="3.5"><title>${esc(tip)}</title></circle>`;
    }).join("");
    return `<svg class="rose-svg" viewBox="0 0 ${2 * C} ${2 * C}" role="img" aria-label="${heard() ? "Spots" : "QSOs"} by compass bearing">` +
      `${rings}${spokes}${poly}${dots}<circle class="rose-me" cx="${C}" cy="${C}" r="4"/>` +
      `<text class="rose-peak" x="${C + 3}" y="${C - R + 8}">${peak.toLocaleString()} ${noun(peak)}</text></svg>`;
  }

  function ringLabel(rings, j) {
    const lo = j ? rings[j - 1] : 0, hi = rings[j];
    const bare = (x) => (U ? U.dist(x, { bare: true }) : x.toLocaleString());
    return hi === undefined ? `over ${km(lo)}` : `${bare(lo)}–${km(hi)}`;
  }

  function range(v) {
    const rings = v.rings, radii = [0, ...rings.map(rOf), R];
    const spokes = POINTS.map((p, i) => {
      const [x, y] = xy(i, R), [lx, ly] = xy(i, R + 16);
      return `<line class="rose-spoke" x1="${C}" y1="${C}" x2="${f1(x)}" y2="${f1(y)}"/>` +
        `<text class="rose-pt${i % 4 ? "" : " card"}" x="${f1(lx)}" y="${f1(ly + 3)}">${p}</text>`;
    }).join("");
    const cells = v.grid.map((row, i) => row.map((g, j) => {
      if (!g.n) return "";
      const a0 = i * 22.5 - 11.25, a1 = a0 + 22.5, r0 = radii[j], r1 = radii[j + 1];
      const [x0, y0] = at(a0, r1), [x1, y1] = at(a1, r1), [x2, y2] = at(a1, r0), [x3, y3] = at(a0, r0);
      const d = `M${f1(x0)},${f1(y0)} A${f1(r1)},${f1(r1)} 0 0 1 ${f1(x1)},${f1(y1)} L${f1(x2)},${f1(y2)}` +
        (r0 ? ` A${f1(r0)},${f1(r0)} 0 0 0 ${f1(x3)},${f1(y3)}` : "") + " Z";
      const tip = `${POINTS[i]}, ${ringLabel(rings, j)}: ${g.n.toLocaleString()} ${noun(g.n)}, ${db(g.snr)}` +
        (g.far ? `; farthest ${g.far}, ${km(g.km)}` : "");
      return `<path class="rose-cell q${g.cls}" d="${d}"><title>${esc(tip)}</title></path>`;
    }).join("")).join("");
    const circles = radii.slice(1).map((r) => `<circle class="rose-ring" cx="${C}" cy="${C}" r="${f1(r)}"/>`).join("");
    const labels = rings.map((k) => `<text class="rose-rk" x="${C + 2}" y="${f1(C - rOf(k) - 1.5)}">${short(k)}</text>`).join("");   // the unit is the Units chip's
    return `<svg class="rose-svg" viewBox="0 0 ${2 * C} ${2 * C}" role="img" aria-label="${heard() ? "Spots" : "QSOs"} by compass bearing and distance">` +
      `${cells}${circles}${spokes}${labels}<circle class="rose-me" cx="${C}" cy="${C}" r="3"/></svg>`;
  }

  function bars(v) {
    const max = Math.max(1, ...v.bands.map((b) => b.n)), all = v.bands.reduce((t, b) => t + b.n, 0) || 1;
    return v.bands.map((b) => `<li class="${b.band === pick.band ? "on" : ""}" data-band="${esc(b.band)}"><b>${esc(b.band)}</b>` +
      `<span>${b.n.toLocaleString()} (${f1(100 * b.n / all)}%)</span><i style="width:${f1(100 * b.n / max)}%"></i></li>`).join("");
  }

  // The Range view's legend: one swatch per shading class, its count range.
  function steps(br) {
    return br.map((hi, i) => {
      const lo = i ? br[i - 1] + 1 : 1;
      return `<span><i class="rose-q q${i}"></i>${lo === hi ? hi.toLocaleString() : `${lo.toLocaleString()}–${hi.toLocaleString()}`}</span>`;
    }).join("");
  }

  function byRing(v) {
    const n = v.rings.map((_, j) => j).concat(v.rings.length).map((j) => v.grid.reduce((t, row) => t + row[j].n, 0));
    const max = Math.max(1, ...n), all = n.reduce((t, x) => t + x, 0) || 1;
    return n.map((x, j) => `<li><b>${esc(ringLabel(v.rings, j))}</b><span>${x.toLocaleString()} (${f1(100 * x / all)}%)</span>` +
      `<i style="width:${f1(100 * x / max)}%"></i></li>`).join("");
  }

  function farthest(v) {
    return v.sectors.map((s, i) => (s.far ? `<li><b>${POINTS[i]}</b>${esc(s.far)}<span>${km(s.km)}</span></li>` : "")).join("");
  }

  // The source's index and how to say it: worked (snap) or heard (snap.heard).
  function source() {
    if (!heard()) {
      if (snap.error) return { note: snap.error };
      if (!snap.ready) return { note: "The logbook's rose index is still being built; the rose follows in a moment." };
      return { idx: snap, all: Number(snap.qsos) || 0, unplaced: Number(snap.unplaced) || 0 };
    }
    const h = snap.heard;
    if (!h) return { note: snap.heard_why || "Where you're heard isn't available on this station." };
    if (!(h.cells || []).length) {
      return { note: snap.heard_why || "No PSKReporter reports counted yet. The Propagation add-on asks every 10 minutes; " +
        "once stations report hearing you, they gather here and the rose grows from there." };
    }
    return { idx: h, all: Number(h.spots) || 0, unplaced: Number(h.unplaced) || 0, why: snap.heard_why };
  }

  function render() {
    if (!body) return;
    const bar = (extra) => `<div class="rose-bar">${chips(SOURCES, pick.source, "source", "Source")}${extra || ""}</div>`;
    const note = (t) => { body.innerHTML = `<div class="rose">${bar()}<p class="rose-note">${esc(t)}</p></div>`; wire(); };
    const src = source();
    if (src.note) return note(src.note);
    if (!ready()) return note(helper === "failed" ? "The Rose tab's drawing code didn't load; reload the page." : "Loading the rose…");
    const idx = src.idx;
    if (pick.band !== "All" && !(idx.bands || []).includes(pick.band)) pick.band = "All";
    if (pick.mode !== "All" && !(idx.modes || []).includes(pick.mode)) pick.mode = "All";
    const win = heard() ? { hours: pick.hwin === "h24" ? 24 : 0, days: pick.hwin === "d7" ? 7 : 0, months: pick.hwin === "m1" ? 1 : 0 } : { months: pick.months };
    const v = RRUI.roseView({ snap: idx, band: pick.band, mode: pick.mode, ...win });
    const bandList = [["All", "All"], ...(idx.bands || []).slice().sort((a, b) => parseFloat(b) - parseFloat(a)).map((b) => [b, b])];
    const modeList = [["All", "All"], ...v.modes.map((m) => [m, m])];
    const isRange = pick.view === "range" && (v.rings || []).length > 0;
    const scope = `${pick.band === "All" ? "all bands" : pick.band}, ${pick.mode === "All" ? "all modes" : pick.mode}, ${v.since ? `since ${v.since}` : "all time"}`;
    const what = heard() ? "spots" : "QSOs";
    const winChips = heard() ? chips(HEARD_WINDOWS, pick.hwin, "hwin", "Window") : chips(WINDOWS, pick.months, "months", "Window");
    const caption = heard()
      ? (isRange ? "Rings are distance (regional, one F2 hop, two hops, long haul, beyond); the brighter a cell, the more reports of your signal from there, in five steps that each hold about a fifth of the cells shown."
                 : "Lobe length is how many times stations that way reported hearing you; colour is the mean SNR they heard you at.")
      : (isRange ? "Rings are distance (regional, one F2 hop, two hops, long haul, beyond); the brighter a cell, the more QSOs there, in five steps that each hold about a fifth of the cells shown."
                 : "Lobe length is QSOs that way; colour is the mean SNR you were given (data modes).");
    const unplaced = src.unplaced
      ? (heard() ? `${src.unplaced.toLocaleString()} of ${src.all.toLocaleString()} reports came without a locator and aren't drawn.`
                 : `${src.unplaced.toLocaleString()} of ${src.all.toLocaleString()} in the log have no grid at one end and aren't drawn.`)
      : "";
    const first = heard() && idx.first ? ` Counting since ${new Date(idx.first * 1000).toISOString().slice(0, 10)}.` : "";
    const foot = heard()
      ? "Heard is PSKReporter's reports of your signal, counted by this station as they arrive. It shows who listened as well as where the band went: a big lobe toward Europe is partly that Europe runs more receivers."
      : "Worked is where you made contacts, which leans toward who you chose to call; Heard shows where your signal actually reached.";
    body.innerHTML = `<div class="rose">
      ${bar(`${chips(VIEWS, pick.view, "view", "View")}${chips(bandList, pick.band, "band", "Band")}${chips(modeList, pick.mode, "mode", "Mode")}${winChips}${U ? chips(UNIT_CHIPS, unit(), "unit", "Units") : ""}`)}
      ${src.why ? `<p class="rose-note">${esc(src.why)}</p>` : ""}
      <div class="rose-main">
        <figure class="rose-fig">${isRange ? range(v) : rose(v)}
          <figcaption><b>${v.total.toLocaleString()}</b> ${what} placed (${esc(scope)}).${esc(first)}
            ${caption}
            ${esc(unplaced)}
            ${isRange ? `<span class="rose-legend">${steps(v.gridBreaks)}<span>${what} a cell</span></span>`
                      : `<span class="rose-legend">${TONES.map(([t, l]) => `<span><i class="${t}"></i>${l}</span>`).join("")}</span>`}
          </figcaption>
        </figure>
        <div class="rose-side">
          <section><h4>Bands</h4><ol class="rose-bands">${bars(v) || `<li>No ${what} in this window.</li>`}</ol></section>
          ${isRange ? `<section><h4>By distance</h4><ol class="rose-bands rose-dist">${byRing(v)}</ol></section>` : ""}
          <section><h4>${heard() ? "Farthest heard each way" : "Farthest each way"}</h4><ol class="rose-far">${farthest(v)}</ol></section>
        </div>
      </div>
      <p class="rose-note">${esc(foot)}</p>
    </div>`;
    wire();
  }

  function wire() {
    body.querySelectorAll("button[data-band]").forEach((el) => { el.onclick = () => set("band", el.dataset.band); });
    body.querySelectorAll("li[data-band]").forEach((el) => { el.onclick = () => set("band", el.dataset.band === pick.band ? "All" : el.dataset.band); });
    body.querySelectorAll("[data-unit]").forEach((el) => { el.onclick = () => U && U.set(el.dataset.unit); });
    body.querySelectorAll("[data-source]").forEach((el) => { el.onclick = () => set("source", el.dataset.source); });
    body.querySelectorAll("[data-view]").forEach((el) => { el.onclick = () => set("view", el.dataset.view); });
    body.querySelectorAll("[data-mode]").forEach((el) => { el.onclick = () => set("mode", el.dataset.mode); });
    body.querySelectorAll("[data-months]").forEach((el) => { el.onclick = () => set("months", Number(el.dataset.months)); });
    body.querySelectorAll("[data-hwin]").forEach((el) => { el.onclick = () => set("hwin", el.dataset.hwin); });
  }

  function set(k, v) { pick[k] = v; store.set(`rose.${k}`, v); render(); }

  window.addEventListener("rr-units", () => render());   // the page's units changed (here or in the theme menu)

  addons.register("rose", {
    mount(b) { body = b; render(); },
    hello(s) { snap = s || {}; on = true; render(); heardChanged(); },
    // A whole snapshot (every key) on a rebuild; just the heard keys on a new PSKReporter answer.
    event(m) { snap = { ...snap, ...m }; delete snap.t; delete snap.addon; on = true; render(); heardChanged(); },
    off() { snap = {}; on = false; render(); heardChanged(); },
    tab() {
      if (!snap.ready) return { dot: "off", title: "Rose: waiting for the logbook" };
      return { dot: "ok", title: "Where you're worked, by compass bearing" };
    },
    card() {
      if (!snap.ready || !ready()) return { state: "off", lines: [] };
      const v = RRUI.roseView({ snap });
      const top = v.sectors.map((s, i) => [s.n, POINTS[i]]).sort((a, b) => b[0] - a[0])[0];
      return { state: "on", lines: [`${v.total.toLocaleString()} QSOs placed`, ...(top && top[0] ? [`most toward ${top[1]}`] : [])] };
    },
  });
})();
