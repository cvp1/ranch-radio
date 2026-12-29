"use strict";

// The antenna compass (2026-12-21): the model's whole patterns (antennas.py
// compass(), GET compass/data) on a compass rose. One band at a time; each
// antenna and up to four elevations toggled; hover reads every shown trace at
// a bearing; a table lists the marked places. Pattern gain only: the
// feed-line loss is stated, not subtracted. Read-only: it changes nothing.
// ?band=20m opens on that band (the antenna panel's link passes the radio's).
//
// Distance (2026-12-21), a second chart on the same bearings, km from the
// station outward on a square-root scale (one scale per chart: gain and
// distance never share a radius). Projected: each antenna's peak takeoff angle on the band, as the
// distance its first hop off a 300 km F2 layer comes down (a dashed ring);
// each elevation chip says its own. Measured, when the station has a heard
// file (radio-reach): grid squares where each antenna was spotted by others,
// heard here, or worked, with counts and hours on air so a thin sample says so.
//
// Tests (2026-12-28), when the heard file carries a trial block: the measured
// range (a solid arc per 30° on the distance chart: one station in ten is
// farther), every antenna-against-antenna result beside what the model said,
// and both day by day. Gain: Model or Corrected (the model moved by those
// tests); the model stays the default, because the page also shows whether the
// correction predicts a new day any better than the model alone.
(() => {
  const $ = (id) => document.getElementById(id);
  const NS = "http://www.w3.org/2000/svg";
  const COLOR = { efhw: "--ant-efhw", fan: "--ant-fan", loop: "--ant-loop" };
  const DASH = ["", "7 4", "2 3", "12 3 2 3"];   // per shown elevation, in order
  const FLOOR = -20, TOP = 10, CX = 360, CY = 300, R0 = 40, R1 = 215;
  const q = new URLSearchParams(location.search);
  const token = q.get("token");
  let D = null, band = q.get("band") || "20m", elevs = ["10"], view = "compass", kind = "spotted", gainBy = "model";
  const KINDS = [["spotted", "Heard me", "Grid squares where PSKReporter stations decoded this station"],
    ["heard", "I heard", "Grid squares of stations decoded here"], ["worked", "Worked", "QSOs, by the antenna in their log record"]];
  const THIN = 30;               // fewer than this (spots, decodes or QSOs): the key says "thin"
  // First hop: where a ray leaving at e degrees comes back down off a
  // reflecting layer at HOP_H km (a mirror model of F2: no refraction, so a
  // little long at low angles; real paths of thousands of km are many hops).
  const RE = 6371, HOP_H = 300;
  const hopKm = (e) => { const r = e * Math.PI / 180; return 2 * RE * (Math.acos(RE * Math.cos(r) / (RE + HOP_H)) - r); };
  // Distance units: the station-wide km / mi pick (theme.js; a top-level const, so not on globalThis).
  const U = typeof theme !== "undefined" && theme.units ? theme.units : null;
  const unit = () => (U ? U.get() : "km");
  const KM_PER = () => (unit() === "mi" ? (U.KM_PER_MI || 1.609344) : 1);
  const fmtKm = (km) => U ? U.dist(km) : `${Math.round(km).toLocaleString()} km`;
  // A rounded distance, rounded in the unit shown ("~2,000 mi", never "~1,988 mi").
  const fmtRound = (km, step = 100) => `${(Math.round(km / KM_PER() / step) * step).toLocaleString()} ${unit()}`;
  const hopLbl = (e) => e >= 60 ? "local" : `~${fmtRound(hopKm(e))}`;
  // Each antenna's peak on this band: the sampled elevation with the most gain at any bearing.
  const peakOf = (k) => {
    let best = null;
    for (const e of D.patterns.elevations_deg) {
      const g = Math.max(...D.patterns.bands[band][k][String(e)]);
      if (!best || g > best.g) best = { e, g };
    }
    return best;
  };
  // The measured range for the picked kind (QSOs have none).
  const rangeOf = (k) => trial()?.range?.[k]?.[kind] || null;
  const heardOf = (k) => D.heard?.bands?.[band]?.[k] || null;
  const off = new Set();

  const esc = (s) => String(s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const rad = (g) => R0 + (Math.max(FLOOR, Math.min(TOP, g)) - FLOOR) / (TOP - FLOOR) * (R1 - R0);
  const xy = (b, r) => [CX + r * Math.sin(b * Math.PI / 180), CY - r * Math.cos(b * Math.PI / 180)];
  const svg = (t, a, p) => { const e = document.createElementNS(NS, t); for (const k in a) e.setAttribute(k, a[k]); if (p) p.appendChild(e); return e; };
  const shownE = () => [...elevs].sort((a, b) => a - b);
  const dashOf = (e) => DASH[shownE().indexOf(e)];
  const colorOf = (k) => `var(${COLOR[k] || "--ant-x"})`;
  const nameOf = (k) => (D.list.find((a) => a.id === k) || {}).label || D.names[k] || k;
  const gainAt = (k, e, b) => {
    const row = D.patterns.bands[band][k][e], step = D.patterns.step_deg;
    return row[Math.round((((b % 360) + 360) % 360) / step) % row.length];
  };
  const trial = () => D.heard?.trial?.bands?.[band] || null;
  const corrected = () => gainBy === "corrected" && !!trial()?.correction;
  const secOf = (b) => Math.floor((((b % 360) + 360) % 360) / 30);
  // What the gain chart shows: the model, moved by the tests when Corrected is picked.
  const shownGain = (k, e, b) => gainAt(k, e, b) + (corrected() ? trial().correction[k]?.[secOf(b)]?.correction_db || 0 : 0);
  const sign = (x) => `${x > 0 ? "+" : x < 0 ? "−" : ""}${Math.abs(x).toFixed(1)}`;
  const swatch = (k) => `<i style="background:${colorOf(k)}"></i>${esc(nameOf(k))}`;
  // Which radios' switch is on this antenna now: "on the ic7300 now".
  const onNow = (k) => Object.entries(D.radios || {}).filter(([, r]) => r.current === k).map(([id]) => id);

  function seg(id, items, pressed, click) {
    const s = $(id); s.textContent = "";
    for (const [v, html, title] of items) {
      const b = document.createElement("button");
      b.type = "button"; b.innerHTML = html; b.dataset.v = v; if (title) b.title = title;
      b.setAttribute("aria-pressed", String(pressed(v)));
      b.onclick = () => { click(v); render(); };
      s.appendChild(b);
    }
  }
  function traces() {
    const ants = Object.keys(D.patterns.bands[band]).filter((k) => !off.has(k));
    const out = [];
    for (const e of shownE()) for (const k of ants) out.push({ k, e });
    return out;
  }

  function render() {
    const bands = Object.keys(D.patterns.bands);
    if (!bands.includes(band)) band = bands.includes("20m") ? "20m" : bands[0];
    const all = Object.keys(D.patterns.bands[band]);
    seg("cp-bands", bands.map((b) => [b, esc(b)]), (v) => v === band, (v) => { band = v; });
    seg("cp-elevs", D.patterns.elevations_deg.map((e) => [String(e), `${e}°<small class="hop">${esc(hopLbl(e))}</small>`,
      e >= 60 ? "Near-vertical: local / NVIS coverage" : `A ray at ${e}° first comes down about ${fmtRound(hopKm(e))} away (one hop off a ${fmtRound(HOP_H, 1)} F2 layer)`]),
    (v) => elevs.includes(v), (v) => {
      if (elevs.includes(v)) { if (elevs.length > 1) elevs = elevs.filter((x) => x !== v); }
      else { elevs.push(v); if (elevs.length > DASH.length) elevs.shift(); }
    });
    seg("cp-ants", all.map((k) => {
      const now = onNow(k);
      return [k, `<i style="background:${colorOf(k)}"></i>${esc(nameOf(k))}${now.length ? " · on now" : ""}`,
        now.length ? `The switch is on this antenna now (${now.join(", ")})` : ""];
    }), (v) => !off.has(v), (v) => {
      if (off.has(v)) off.delete(v);
      else if (all.filter((k) => !off.has(k)).length > 1) off.add(v);
    });
    seg("cp-views", [["compass", "Charts"], ["table", "Table"]], (v) => v === view, (v) => { view = v; });
    // km / mi: the station-wide pick, so every tab follows (theme.js fires rr-units, which re-renders this page).
    $("cp-unitbox").hidden = !U;
    if (U) seg("cp-units", [["km", "km", "Metric: kilometres"], ["mi", "mi", "Imperial: miles"]], (v) => v === unit(), (v) => U.set(v));
    $("cp-kindbox").hidden = !D.heard;
    if (D.heard) seg("cp-kinds", KINDS.map(([v, l, t]) => [v, esc(l), t]), (v) => v === kind, (v) => { kind = v; });
    $("cp-gainbox").hidden = !trial()?.correction;
    seg("cp-gains", [["model", "Model", "The antenna model alone"],
      ["corrected", "Corrected", "The model moved by the antenna tests; the faint line is the model alone"]], (v) => v === gainBy, (v) => { gainBy = v; });
    $("cp-gainhead").textContent = corrected() ? "Gain by bearing (corrected by tests; faint: model alone)" : "Gain by bearing (model)";
    $("cp-dashkey").innerHTML = elevs.length > 1 ? shownE().map((e) =>
      `<span><svg width="26" height="6"><line x1="0" y1="3" x2="26" y2="3" stroke="currentColor" stroke-width="2" stroke-dasharray="${dashOf(e)}"/></svg>${e}°</span>`).join("") : "";
    $("cp-sub").textContent = `${band}, ${shownE().join("°, ")}° elevation. Pattern gain in dBi: outer ring +10, centre −20 or lower. ` +
      `Low angles (3–15°) are long-haul DX; 60–90° is local / NVIS. Up to ${DASH.length} elevations at once.`;
    $("cp-chart").style.display = view === "compass" ? "" : "none";
    $("cp-dist").style.display = view === "compass" ? "" : "none";
    $("cp-distkey").hidden = view !== "compass";
    $("cp-table").hidden = view !== "table";
    drawChart(); drawDist(); drawTable(); drawTests();
    const notes = [
      `${(D.confidence || "modeled").toUpperCase()}${D.generated ? ` (model of ${D.generated.slice(0, 10)})` : ""}: ${D.confidence_note || "not confirmed on air"}`,
      D.patterns.note || "Pattern gain; feed-line loss not subtracted.",
      ...all.map((k) => `${nameOf(k)}: ${D.patterns.feed[k] || "feed line not described"}`),
      "Bearings are short-path great circles from this station; the long path is the bearing + 180°.",
      `Distance chart (square-root scale: the near rings are spread out): the dashed rings are each antenna's first hop at its peak angle (a ${fmtRound(HOP_H, 1)} F2 layer, one hop); ` +
        "real DX is usually several hops, so a station far past the ring is normal.",
      D.heard ? `Measured ${D.heard.since ? `since ${D.heard.since.slice(0, 10)}` : ""}${D.heard.generated ? ` (updated ${D.heard.generated.slice(0, 16).replace("T", " ")} UTC)` : ""}: ${D.heard.note}`
        : `No measured layer: ${D.heard_error || "no heard file"}.`,
      ...(D.heard?.trial_error ? [`No test results: ${D.heard.trial_error}.`] : []),
      ...(D.heard?.trial?.note ? [`Range and tests: ${D.heard.trial.note}`] : []),
    ];
    $("cp-notes").innerHTML = notes.map((t) => `<li>${esc(t)}</li>`).join("");
  }

  function drawChart() {
    const s = $("cp-chart"); s.textContent = "";
    const css = getComputedStyle(document.body), v = (n) => css.getPropertyValue(n).trim();
    const grid = v("--line-hi") || v("--line"), muted = v("--muted"), text = v("--text");
    for (const g of [-20, -10, 0, 10]) {
      svg("circle", { cx: CX, cy: CY, r: rad(g), fill: "none", stroke: grid, "stroke-width": g === 0 ? 1.5 : 1 }, s);
      svg("text", { x: CX + 4, y: CY - rad(g) - 3, fill: muted, "font-size": 10 }, s).textContent = `${g > 0 ? "+" : ""}${g} dBi`;
    }
    for (let b = 0; b < 360; b += 30) { const [x, y] = xy(b, R1); svg("line", { x1: CX, y1: CY, x2: x, y2: y, stroke: grid }, s); }
    for (const [b, t] of [[0, "N"], [90, "E"], [180, "S"], [270, "W"]]) {
      const [x, y] = xy(b, R1 + 14);
      svg("text", { x, y: y + 4, "text-anchor": "middle", fill: text, "font-size": 13, "font-weight": 700 }, s).textContent = t;
    }
    const T = traces();
    const path = (g) => {
      const pts = [];
      for (let b = 0; b <= 360; b += D.patterns.step_deg) pts.push(xy(b, rad(g(b))).map((n) => n.toFixed(1)).join(","));
      return pts.join(" ");
    };
    if (corrected()) for (const t of T) {
      svg("polyline", { points: path((b) => gainAt(t.k, t.e, b)), fill: "none", stroke: v(COLOR[t.k] || "--ant-x"), "stroke-width": 1.5,
        "stroke-opacity": 0.35, "stroke-dasharray": dashOf(t.e), "data-model": t.k }, s);
    }
    for (const t of T) {
      svg("polyline", { points: path((b) => shownGain(t.k, t.e, b)), fill: "none", stroke: v(COLOR[t.k] || "--ant-x"), "stroke-width": 2,
        "stroke-linejoin": "round", "stroke-dasharray": dashOf(t.e), "data-ant": t.k, "data-elev": t.e }, s);
    }
    for (const p of D.patterns.places) {
      const b = p.bearing_deg, [x, y] = xy(b, R1 + 24), [mx, my] = xy(b, R1 + 3);
      svg("circle", { cx: mx, cy: my, r: 3, fill: muted }, s);
      const anchor = b > 0 && b < 180 ? "start" : b > 180 ? "end" : "middle";
      svg("text", { x, y: y + 4, "text-anchor": anchor, fill: muted, "font-size": 11 }, s).textContent = p.name;
    }
    const cross = svg("line", { x1: CX, y1: CY, x2: CX, y2: CY, stroke: muted, "stroke-dasharray": "3 3", visibility: "hidden" }, s);
    const dots = T.map((t) => svg("circle", { r: 4.5, fill: v(COLOR[t.k] || "--ant-x"), stroke: v("--bg"), "stroke-width": 2, visibility: "hidden" }, s));
    const hit = svg("rect", { x: 0, y: 0, width: 720, height: 600, fill: "transparent" }, s);
    const tip = $("cp-tip"), multi = elevs.length > 1;
    const move = (ev) => {
      const pt = s.createSVGPoint(); pt.x = ev.clientX; pt.y = ev.clientY;
      const p = pt.matrixTransform(s.getScreenCTM().inverse()), step = D.patterns.step_deg;
      const b = Math.round(((Math.atan2(p.x - CX, -(p.y - CY)) * 180 / Math.PI + 360) % 360) / step) * step % 360;
      const [x2, y2] = xy(b, R1);
      cross.setAttribute("x2", x2); cross.setAttribute("y2", y2); cross.setAttribute("visibility", "visible");
      T.forEach((t, i) => { const [x, y] = xy(b, rad(shownGain(t.k, t.e, b))); dots[i].setAttribute("cx", x); dots[i].setAttribute("cy", y); dots[i].setAttribute("visibility", "visible"); });
      const near = D.patterns.places.filter((pl) => Math.abs(((pl.bearing_deg - b + 540) % 360) - 180) <= 4).map((pl) => pl.name).join(", ");
      tip.innerHTML = `<b>${b}°${near ? ` · ${esc(near)}` : ""}</b>` + shownE().map((e) => {
        const ts = T.filter((t) => t.e === e), best = Math.max(...ts.map((t) => shownGain(t.k, e, b)));
        return (multi ? `<div class="eh">${e}°</div>` : "") + ts.map((t) => {
          const g = shownGain(t.k, e, b);
          return `<div class="row"><span><i style="background:${colorOf(t.k)}"></i>${esc(nameOf(t.k))}</span>` +
            `<span style="font-weight:${g === best && ts.length > 1 ? 700 : 400}">${g.toFixed(1)} dBi</span></div>`;
        }).join("");
      }).join("");
      tip.style.display = "block";
      tip.style.left = `${Math.min(ev.clientX + 14, innerWidth - 210)}px`;
      tip.style.top = `${ev.clientY + 14}px`;
    };
    hit.addEventListener("pointermove", move);
    hit.addEventListener("pointerdown", move);
    hit.addEventListener("pointerleave", () => {
      tip.style.display = "none"; cross.setAttribute("visibility", "hidden");
      dots.forEach((d) => d.setAttribute("visibility", "hidden"));
    });
  }

  function drawDist() {
    const s = $("cp-dist"); s.textContent = "";
    const css = getComputedStyle(document.body), v = (n) => css.getPropertyValue(n).trim();
    const grid = v("--line-hi") || v("--line"), muted = v("--muted"), text = v("--text");
    const all = Object.keys(D.patterns.bands[band]), shown = all.filter((k) => !off.has(k));
    // One scale per band (every antenna and kind), so a toggle never rescales the chart.
    let far = 0;
    for (const k of Object.keys(D.heard?.bands?.[band] || {})) for (const p of heardOf(k).points) far = Math.max(far, p.km);
    const maxKm = Math.min(20000, Math.max(5000, Math.ceil(far / 5000) * 5000));
    // Square-root radius: the near ground (first hops, the US) gets room beside the far DX; the rings say the scale.
    const dr = (km) => Math.sqrt(Math.min(km, maxKm) / maxKm) * R1;
    // Rings at round numbers in the unit shown.
    const RINGS = unit() === "mi" ? [250, 500, 1000, 2500, 5000, 10000] : [500, 1000, 2500, 5000, 10000, 15000, 20000];
    for (const n of RINGS) {
      const km = n * KM_PER();
      if (km > maxKm) continue;
      svg("circle", { cx: CX, cy: CY, r: dr(km), fill: "none", stroke: grid, "data-ring": n }, s);
      svg("text", { x: CX + 4, y: CY - dr(km) - 3, fill: muted, "font-size": 10 }, s).textContent = `${n.toLocaleString()} ${unit()}`;
    }
    for (let b = 0; b < 360; b += 30) { const [x, y] = xy(b, R1); svg("line", { x1: CX, y1: CY, x2: x, y2: y, stroke: grid }, s); }
    for (const [b, t] of [[0, "N"], [90, "E"], [180, "S"], [270, "W"]]) {
      const [x, y] = xy(b, R1 + 14);
      svg("text", { x, y: y + 4, "text-anchor": "middle", fill: text, "font-size": 13, "font-weight": 700 }, s).textContent = t;
    }
    // Measured dots: area grows with the count; each with a surface ring so overlaps stay readable.
    const dots = [];
    // The antenna with the most squares goes down first, so a sparse one is never buried under a busy one.
    const order = [...shown].sort((a, b) => (heardOf(b)?.points.length || 0) - (heardOf(a)?.points.length || 0));
    for (const k of order) {
      const h = heardOf(k);
      if (!h) continue;
      for (const p of h.points) {
        const n = p[kind];
        if (!n) continue;
        const [x, y] = xy(p.b, dr(p.km)), r = Math.min(8, 2.2 + Math.sqrt(n) * 0.6);
        svg("circle", { cx: x.toFixed(1), cy: y.toFixed(1), r: r.toFixed(1), fill: v(COLOR[k] || "--ant-x"), "fill-opacity": 0.75,
          stroke: v("--bg"), "stroke-width": 1, "data-ant": k, "data-grid": p.g }, s);
        dots.push({ x, y, k, p });
      }
    }
    // Projected: the first-hop ring at each shown antenna's peak angle.
    for (const k of shown) {
      const pk = peakOf(k);
      svg("circle", { cx: CX, cy: CY, r: Math.max(3, dr(hopKm(pk.e))), fill: "none", stroke: v(COLOR[k] || "--ant-x"),
        "stroke-width": 2, "stroke-dasharray": "7 4", "data-hop": k }, s);
    }
    // Measured range: per 30°, the distance one station in ten was beyond (a gap: under 8 stations there).
    const arcs = shown.flatMap((k) => (rangeOf(k)?.sectors || []).map((q3, i) => {
      if (!q3) return null;
      const r = dr(q3.far), [x1, y1] = xy(i * 30 + 1, r), [x2, y2] = xy(i * 30 + 29, r);
      return { k, d: `M${x1.toFixed(1)} ${y1.toFixed(1)}A${r.toFixed(1)} ${r.toFixed(1)} 0 0 1 ${x2.toFixed(1)} ${y2.toFixed(1)}` };
    }).filter(Boolean));
    // The surface edges first, all of them: one antenna's edge must not cut another's arc.
    for (const { d } of arcs) svg("path", { d, fill: "none", stroke: v("--bg"), "stroke-width": 6 }, s);
    for (const { k, d } of arcs) svg("path", { d, fill: "none", stroke: v(COLOR[k] || "--ant-x"), "stroke-width": 3, "stroke-linecap": "round", "data-far": k }, s);
    for (const p of D.patterns.places) {
      if (p.km == null) continue;
      const [x, y] = xy(p.bearing_deg, dr(p.km));
      svg("circle", { cx: x, cy: y, r: 3.5, fill: "none", stroke: text, "stroke-width": 1.5 }, s);
      const east = p.bearing_deg > 0 && p.bearing_deg < 180;     // label inward, off the N/E/S/W letters
      svg("text", { x: east ? x - 6 : x + 6, y: y - 6, "text-anchor": east ? "end" : "start", fill: muted, "font-size": 10.5 }, s)
        .textContent = p.name + (p.km > maxKm ? " (farther)" : "");
    }
    if (!D.heard) svg("text", { x: CX, y: 590, "text-anchor": "middle", fill: muted, "font-size": 12 }, s).textContent =
      "No measured layer on this station: the rings are the model's projection only.";
    // The key under the chart: each shown antenna's ring, and its sample with hours on air.
    const noun = { spotted: "spots", heard: "decodes", worked: "QSOs" }[kind];
    $("cp-distkey").innerHTML = shown.map((k) => {
      const pk = peakOf(k), h = heardOf(k), n = h ? h.counts[kind] : 0, sq = h ? h.squares[kind] : 0, hr = h?.hours?.[kind];
      const meas = !D.heard ? "" : n ? ` · ${n.toLocaleString()} ${noun} from ${sq} square${sq === 1 ? "" : "s"}${hr ? ` in ${hr} h on air` : ""}` +
        (n < THIN ? " <b>(thin: too few to judge)</b>" : "") : ` · no ${noun} on ${esc(band)} yet`;
      return `<div><svg width="26" height="6"><line x1="0" y1="3" x2="26" y2="3" stroke="${v(COLOR[k] || "--ant-x")}" stroke-width="2" stroke-dasharray="7 4"/></svg>` +
        `${esc(nameOf(k))}: peak ${pk.e}°, first hop ${esc(hopLbl(pk.e))}${meas}</div>`;
    }).join("") + (shown.some((k) => rangeOf(k)) ? `<p>Dashed ring: the model's first hop. Solid arc: measured; one station in ten was farther than this.</p>` : "");
    const tip = $("cp-tip");
    const hit = svg("rect", { x: 0, y: 0, width: 720, height: 600, fill: "transparent" }, s);
    const move = (ev) => {
      const pt = s.createSVGPoint(); pt.x = ev.clientX; pt.y = ev.clientY;
      const c = pt.matrixTransform(s.getScreenCTM().inverse());
      let near = null, dmin = 14 * 14;
      for (const d of dots) { const q2 = (d.x - c.x) ** 2 + (d.y - c.y) ** 2; if (q2 < dmin) { dmin = q2; near = d; } }
      if (!near) { tip.style.display = "none"; return; }
      const g = near.p.g, rows = shown.map((k) => [k, heardOf(k)?.points.find((p) => p.g === g)]).filter(([, p]) => p);
      tip.innerHTML = `<b>${esc(g)} · ${Math.round(near.p.b)}° · ${esc(fmtKm(near.p.km))}</b>` + rows.map(([k, p]) =>
        `<div class="row"><span><i style="background:${colorOf(k)}"></i>${esc(nameOf(k))}</span>` +
        `<span style="font-weight:${k === near.k ? 700 : 400}">${p[kind]} ${noun}${p.snr != null && kind !== "worked" ? `, best ${p.snr} dB` : ""}</span></div>`).join("");
      tip.style.display = "block";
      tip.style.left = `${Math.min(ev.clientX + 14, innerWidth - 230)}px`;
      tip.style.top = `${ev.clientY + 14}px`;
    };
    hit.addEventListener("pointermove", move);
    hit.addEventListener("pointerdown", move);
    hit.addEventListener("pointerleave", () => { tip.style.display = "none"; });
  }

  function drawTable() {
    const T = traces(), multi = elevs.length > 1;
    const rows = [...D.patterns.places].sort((a, b) => a.bearing_deg - b.bearing_deg).map((p) => {
      let cells = "";
      for (const e of shownE()) {
        const ts = T.filter((t) => t.e === e), g = ts.map((t) => shownGain(t.k, e, p.bearing_deg)), best = Math.max(...g);
        cells += g.map((x) => `<td class="${x === best && ts.length > 1 ? "best" : ""}">${x.toFixed(1)}</td>`).join("");
      }
      const km = p.km == null ? "–" : fmtKm(p.km);
      return `<tr><td>${esc(p.name)}</td><td>${Math.round(p.bearing_deg)}°</td><td>${esc(km)}</td>${cells}</tr>`;
    });
    $("cp-table").innerHTML = `<table class="cp-table"><thead><tr><th>Place</th><th>Bearing</th><th>Distance</th>` +
      T.map((t) => `<th>${esc(nameOf(t.k))}${multi ? ` ${t.e}°` : ""}</th>`).join("") +
      `</tr></thead><tbody>${rows.join("")}</tbody></table>` +
      `<p class="cp-notes">dBi on ${esc(band)}${corrected() ? ", corrected by tests" : ""}; bold: the best antenna shown at that elevation.</p>`;
  }

  // A small line chart by test day. series: [{name, color, pts: [{day, y, tip}]}]; one unit per chart.
  function trend(box, series, fmt, label) {
    const days = [...new Set(series.flatMap((x) => x.pts.map((p) => p.day)))].sort();
    const W = 540, H = 210, L = 62, R = 150, T = 12, B = 28;
    const css = getComputedStyle(document.body), v = (n) => css.getPropertyValue(n).trim();
    const grid = v("--line-hi") || v("--line"), muted = v("--muted"), text = v("--text");
    const s = svg("svg", { viewBox: `0 0 ${W} ${H}`, class: "cp-trend", role: "img", "aria-label": label }, box);
    const top = Math.max(...series.flatMap((x) => x.pts.map((p) => p.y))) * 1.1;
    const raw = top / 4, mag = 10 ** Math.floor(Math.log10(raw)), step = [1, 2, 5, 10].map((m) => m * mag).find((m) => m >= raw);
    const t0 = Date.parse(days[0]), span = Date.parse(days[days.length - 1]) - t0;
    const px = (d) => span ? L + (Date.parse(d) - t0) / span * (W - L - R) : (L + W - R) / 2;    // real days apart, gaps and all
    const py = (y) => H - B - y / top * (H - T - B);
    for (let y = 0; y <= top; y += step) {
      svg("line", { x1: L, y1: py(y), x2: W - R, y2: py(y), stroke: grid }, s);
      svg("text", { x: L - 6, y: py(y) + 4, "text-anchor": "end", fill: muted, "font-size": 11 }, s).textContent = fmt(y);
    }
    let last = -99;
    for (const d of days) {
      if (px(d) - last < 44) continue;
      last = px(d);
      svg("text", { x: last, y: H - 8, "text-anchor": "middle", fill: muted, "font-size": 11 }, s).textContent = d.slice(5);
    }
    const ends = [];
    for (const x of series) {
      const c = v(x.color);
      svg("polyline", { points: x.pts.map((p) => `${px(p.day).toFixed(1)},${py(p.y).toFixed(1)}`).join(" "), fill: "none", stroke: c, "stroke-width": 2, "stroke-linejoin": "round" }, s);
      for (const p of x.pts) svg("circle", { cx: px(p.day), cy: py(p.y), r: 4, fill: c, stroke: v("--bg"), "stroke-width": 2 }, s);
      const e = x.pts[x.pts.length - 1];
      ends.push({ name: x.name, c, x: px(e.day), y: py(e.y) });
    }
    // End labels, pushed apart so none overlap.
    ends.sort((a, b) => a.y - b.y);
    ends.forEach((e, i) => { e.ly = i ? Math.max(e.y, ends[i - 1].ly + 14) : e.y; });
    const over = ends.length ? Math.max(0, ends[ends.length - 1].ly - (H - B)) : 0;
    for (const e of ends) {
      svg("rect", { x: W - R + 8, y: e.ly - over - 1.5, width: 10, height: 3, rx: 1.5, fill: e.c }, s);
      svg("text", { x: W - R + 23, y: e.ly - over + 4, fill: text, "font-size": 11.5 }, s).textContent = e.name;
    }
    const cross = svg("line", { y1: T, y2: H - B, stroke: muted, "stroke-dasharray": "3 3", visibility: "hidden" }, s);
    const hit = svg("rect", { x: 0, y: 0, width: W, height: H, fill: "transparent" }, s), tip = $("cp-tip");
    const move = (ev) => {
      const pt = s.createSVGPoint(); pt.x = ev.clientX; pt.y = ev.clientY;
      const x = pt.matrixTransform(s.getScreenCTM().inverse()).x;
      const d = days.reduce((a, b) => Math.abs(px(b) - x) < Math.abs(px(a) - x) ? b : a);
      cross.setAttribute("x1", px(d)); cross.setAttribute("x2", px(d)); cross.setAttribute("visibility", "visible");
      tip.innerHTML = `<b>${esc(d)}</b>` + series.map((q4) => [q4, q4.pts.find((p) => p.day === d)]).filter(([, p]) => p).map(([q4, p]) =>
        `<div class="row"><span><i style="background:var(${q4.color})"></i>${esc(q4.name)}</span><span>${esc(p.tip)}</span></div>`).join("");
      tip.style.display = "block";
      tip.style.left = `${Math.min(ev.clientX + 14, innerWidth - 250)}px`;
      tip.style.top = `${ev.clientY + 14}px`;
    };
    hit.addEventListener("pointermove", move);
    hit.addEventListener("pointerdown", move);
    hit.addEventListener("pointerleave", () => { tip.style.display = "none"; cross.setAttribute("visibility", "hidden"); });
  }

  function drawTests() {
    const box = $("cp-tests"), t = trial();
    box.hidden = !t; box.textContent = "";
    if (!t) return;
    const all = Object.keys(D.patterns.bands[band]).filter((k) => !off.has(k));
    const block = (html, parent) => { const d = document.createElement("div"); d.innerHTML = html; parent.appendChild(d); return d; };
    const pair = () => { const d = document.createElement("div"); d.className = "cp-pair"; box.appendChild(d); return d; };
    const which = kind === "heard" ? "heard" : "spotted", said = which === "heard" ? "stations I heard" : "stations that heard me";
    const rng = (k) => t.range[k]?.[which] || null;
    block(`<h2>${esc(band)}: measured against the model</h2><p>Range counts ${said} (the Measured pick above). ` +
      `The model gives gain and a first hop, not a total range, so the fair check of the model is the antenna tests.</p>`, box);

    const top = pair();
    block(`<h3>Range</h3><table class="cp-table" id="cp-range"><thead><tr><th>Antenna</th><th>Model first hop</th><th>Typical</th>` +
      `<th>1 in 10 beyond</th><th>Farthest</th><th>Stations</th><th>Hours</th></tr></thead><tbody>` + all.map((k) => {
        const r = rng(k), hop = esc(hopLbl(peakOf(k).e));
        return `<tr><td>${swatch(k)}</td><td>${hop}</td>` + (r ? `<td>${esc(fmtKm(r.typical))}</td><td>${esc(fmtKm(r.far))}</td><td>${esc(fmtKm(r.max))}</td>` +
          `<td>${r.n.toLocaleString()}</td><td>${r.hours}</td></tr>` : `<td colspan="5"><small>too few stations yet</small></td></tr>`);
      }).join("") + `</tbody></table>`, top);
    const tests = t.tests.filter((x) => all.includes(x.a) && all.includes(x.b));
    const cell = (r) => r ? `<td title="95% range ${sign(r.lo)} to ${sign(r.hi)} dB, ${r.n} stations, ${r.days.length} day${r.days.length === 1 ? "" : "s"}">${sign(r.db)} dB${r.lo <= 0 && r.hi >= 0 ? " <small>(tie)</small>" : ""}</td><td>${sign(r.model)} dB</td><td>${r.n}</td>`
      : `<td colspan="3"><small>not enough yet</small></td>`;
    block(`<h3>Antenna tests (+ means the first is better)</h3>` + (tests.length ? `<table class="cp-table" id="cp-ab"><thead><tr><th></th>` +
      `<th>Heard me</th><th>Model</th><th>Stations</th><th>I heard</th><th>Model</th><th>Stations</th></tr></thead><tbody>` + tests.map((x) =>
      `<tr><td>${esc(nameOf(x.b))} vs ${esc(nameOf(x.a))}</td>${cell(x.spotted)}${cell(x.heard)}</tr>`).join("") + `</tbody></table>`
      : `<p>No switch-over tests on ${esc(band)} yet.</p>`), top);

    const low = pair();
    const far = all.map((k) => ({ name: nameOf(k), color: COLOR[k] || "--ant-x", pts: (rng(k)?.days || []).map((d) =>
      ({ day: d.day, y: d.far / KM_PER(), tip: `${fmtKm(d.far)}, ${d.n} stations` })) })).filter((x) => x.pts.length);
    const a = block(`<h3>Range by day: 1 station in 10 was beyond this</h3>`, low);
    if (far.length) trend(a, far, (y) => `${Math.round(y).toLocaleString()} ${unit()}`, "Measured range by day");
    else block("<p>No day with enough stations yet.</p>", a);
    const h = t.history, m = block(`<h3>How far off a new day's prediction is (lower is better)</h3>`, low);
    if (h.length) {
      trend(m, [["Model alone", "--muted", "model"], ["Corrected", "--text", "corrected"]].map(([name, color, f]) =>
        ({ name, color, pts: h.map((d) => ({ day: d.day, y: d[f], tip: `${d[f].toFixed(2)} dB` })) })), (y) => `${+y.toFixed(1)} dB`, "Prediction error by day");
      const z = h[h.length - 1];
      block(`<p id="cp-verdict">${z.corrected < z.model ? "The correction predicts better than the model alone so far"
        : "The correction does not beat the model yet; go by the model"} (${z.corrected.toFixed(2)} against ${z.model.toFixed(2)} dB).</p>`, m);
    } else block("<p>Needs two test days on this band.</p>", m);
  }

  fetch(`compass/data${token ? `?token=${encodeURIComponent(token)}` : ""}`, { cache: "no-store" })
    .then(async (r) => {
      const j = await r.json().catch(() => ({}));
      if (!r.ok) throw new Error(j.error || `HTTP ${r.status}`);
      return j;
    })
    .then((j) => {
      D = j;
      if (!elevs.every((e) => D.patterns.elevations_deg.map(String).includes(e))) elevs = [String(D.patterns.elevations_deg[0])];
      render();
      addEventListener("rr-units", () => render());
    })
    .catch((e) => {
      $("cp-sub").textContent = "";
      const err = $("cp-err"); err.hidden = false;
      err.textContent = `No compass: ${e.message}`;
    });
})();
