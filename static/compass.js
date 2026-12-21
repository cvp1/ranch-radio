"use strict";

// The antenna compass (2026-12-21): the model's whole patterns (antennas.py
// compass(), GET compass/data) on a compass rose. One band at a time; each
// antenna and up to four elevations toggled; hover reads every shown trace at
// a bearing; a table lists the marked places. Pattern gain only: the
// feed-line loss is stated, not subtracted. Read-only: it changes nothing.
// ?band=20m opens on that band (the antenna panel's link passes the radio's).
(() => {
  const $ = (id) => document.getElementById(id);
  const NS = "http://www.w3.org/2000/svg";
  const COLOR = { efhw: "--ant-efhw", fan: "--ant-fan", loop: "--ant-loop" };
  const DASH = ["", "7 4", "2 3", "12 3 2 3"];   // per shown elevation, in order
  const FLOOR = -20, TOP = 10, CX = 360, CY = 300, R0 = 40, R1 = 215;
  const q = new URLSearchParams(location.search);
  const token = q.get("token");
  let D = null, band = q.get("band") || "20m", elevs = ["10"], view = "compass";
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
  // Which radios' switch is on this antenna now: "on the ic7300 now".
  const onNow = (k) => Object.entries(D.radios || {}).filter(([, r]) => r.current === k).map(([id]) => id);

  function seg(id, items, pressed, click) {
    const s = $(id); s.textContent = "";
    for (const [v, html, title] of items) {
      const b = document.createElement("button");
      b.type = "button"; b.innerHTML = html; if (title) b.title = title;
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
    seg("cp-elevs", D.patterns.elevations_deg.map((e) => [String(e), `${e}°`]), (v) => elevs.includes(v), (v) => {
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
    seg("cp-views", [["compass", "Compass"], ["table", "Table"]], (v) => v === view, (v) => { view = v; });
    $("cp-dashkey").innerHTML = elevs.length > 1 ? shownE().map((e) =>
      `<span><svg width="26" height="6"><line x1="0" y1="3" x2="26" y2="3" stroke="currentColor" stroke-width="2" stroke-dasharray="${dashOf(e)}"/></svg>${e}°</span>`).join("") : "";
    $("cp-sub").textContent = `${band}, ${shownE().join("°, ")}° elevation. Pattern gain in dBi: outer ring +10, centre −20 or lower. ` +
      `Low angles (3–15°) are long-haul DX; 60–90° is local / NVIS. Up to ${DASH.length} elevations at once.`;
    $("cp-chart").style.display = view === "compass" ? "" : "none";
    $("cp-table").hidden = view !== "table";
    drawChart(); drawTable();
    const notes = [
      `${(D.confidence || "modeled").toUpperCase()}${D.generated ? ` (model of ${D.generated.slice(0, 10)})` : ""}: ${D.confidence_note || "not confirmed on air"}`,
      D.patterns.note || "Pattern gain; feed-line loss not subtracted.",
      ...all.map((k) => `${nameOf(k)}: ${D.patterns.feed[k] || "feed line not described"}`),
      "Bearings are short-path great circles from this station; the long path is the bearing + 180°.",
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
    for (const t of T) {
      const pts = [];
      for (let b = 0; b <= 360; b += D.patterns.step_deg) pts.push(xy(b, rad(gainAt(t.k, t.e, b))).map((n) => n.toFixed(1)).join(","));
      svg("polyline", { points: pts.join(" "), fill: "none", stroke: v(COLOR[t.k] || "--ant-x"), "stroke-width": 2,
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
      T.forEach((t, i) => { const [x, y] = xy(b, rad(gainAt(t.k, t.e, b))); dots[i].setAttribute("cx", x); dots[i].setAttribute("cy", y); dots[i].setAttribute("visibility", "visible"); });
      const near = D.patterns.places.filter((pl) => Math.abs(((pl.bearing_deg - b + 540) % 360) - 180) <= 4).map((pl) => pl.name).join(", ");
      tip.innerHTML = `<b>${b}°${near ? ` · ${esc(near)}` : ""}</b>` + shownE().map((e) => {
        const ts = T.filter((t) => t.e === e), best = Math.max(...ts.map((t) => gainAt(t.k, e, b)));
        return (multi ? `<div class="eh">${e}°</div>` : "") + ts.map((t) => {
          const g = gainAt(t.k, e, b);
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

  function drawTable() {
    const T = traces(), multi = elevs.length > 1;
    const rows = [...D.patterns.places].sort((a, b) => a.bearing_deg - b.bearing_deg).map((p) => {
      let cells = "";
      for (const e of shownE()) {
        const ts = T.filter((t) => t.e === e), g = ts.map((t) => gainAt(t.k, e, p.bearing_deg)), best = Math.max(...g);
        cells += g.map((x) => `<td class="${x === best && ts.length > 1 ? "best" : ""}">${x.toFixed(1)}</td>`).join("");
      }
      const km = p.km == null ? "–" : globalThis.theme?.units?.dist ? theme.units.dist(p.km) : `${p.km.toLocaleString()} km`;
      return `<tr><td>${esc(p.name)}</td><td>${Math.round(p.bearing_deg)}°</td><td>${esc(km)}</td>${cells}</tr>`;
    });
    $("cp-table").innerHTML = `<table class="cp-table"><thead><tr><th>Place</th><th>Bearing</th><th>Distance</th>` +
      T.map((t) => `<th>${esc(nameOf(t.k))}${multi ? ` ${t.e}°` : ""}</th>`).join("") +
      `</tr></thead><tbody>${rows.join("")}</tbody></table>` +
      `<p class="cp-notes">dBi on ${esc(band)}; bold: the best antenna shown at that elevation.</p>`;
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
      addEventListener("rr-units", () => { if (view === "table") drawTable(); });
    })
    .catch((e) => {
      $("cp-sub").textContent = "";
      const err = $("cp-err"); err.hidden = false;
      err.textContent = `No compass: ${e.message}`;
    });
})();
