"use strict";

// The Rose tab: where you're worked, by compass bearing, from the station's
// own logbook (2026-12-16).
//
//   chips     band (All or one), mode (All, FT8, FT4, SSB...), and window
//             (this month, 3 months, 12 months, all: calendar months, UTC)
//   rose      16 lobes from your grid: length is QSOs that way (rings at a
//             quarter, half, three quarters and all of the busiest lobe), the
//             dot's colour the mean SNR they gave you there, data modes only.
//             Hover a dot for the count, SNR and farthest station.
//   bands     QSOs per band under the mode and window; click one to pick it
//   farthest  the farthest station worked in each direction
//
// Server: addons/rose.py (logsync_rose.RoseIndex.view(), whole on hello and
// again on each rebuild). The sums are RRUI.roseView (static/ui/rose-view.js),
// loaded by station.html; elsewhere the tab says it runs on the station page.
// Read-only. Uses common.js (esc, store).

(() => {
  const POINTS = ["N", "NNE", "NE", "ENE", "E", "ESE", "SE", "SSE", "S", "SSW", "SW", "WSW", "W", "WNW", "NW", "NNW"];
  const WINDOWS = [[1, "Month"], [3, "3 mo"], [12, "12 mo"], [0, "All"]];
  const TONES = [["good", "≥ 0 dB"], ["fair", "0 to −10"], ["weak", "−10 to −18"], ["faint", "< −18"], ["none", "no SNR"]];
  const C = 130, R = 100;                          // the rose's centre and outer ring, in SVG units
  let body = null, snap = {};
  const pick = { band: store.get("rose.band", "All"), mode: store.get("rose.mode", "All"), months: Number(store.get("rose.months", 0)) || 0 };

  const xy = (i, r) => {                           // sector i's direction at radius r; 0 = up (N), clockwise
    const a = (i * 22.5 - 90) * Math.PI / 180;
    return [C + r * Math.cos(a), C + r * Math.sin(a)];
  };
  const f1 = (v) => v.toFixed(1);
  const db = (v) => (v === null ? "no SNR" : `${v > 0 ? "+" : ""}${v} dB`);
  const km = (v) => `${Math.round(v).toLocaleString()} km`;
  const ready = () => !!(globalThis.RRUI && RRUI.roseView);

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
      const tip = `${POINTS[i]}: ${s.n.toLocaleString()} QSO${s.n > 1 ? "s" : ""}, ${db(s.snr)}${s.snrN ? ` (${s.snrN} reports)` : ""}` +
        (s.far ? `; farthest ${s.far}, ${km(s.km)}` : "");
      return `<circle class="rose-dot ${s.tone}" cx="${f1(x)}" cy="${f1(y)}" r="3.5"><title>${esc(tip)}</title></circle>`;
    }).join("");
    return `<svg class="rose-svg" viewBox="0 0 ${2 * C} ${2 * C}" role="img" aria-label="QSOs by compass bearing">` +
      `${rings}${spokes}${poly}${dots}<circle class="rose-me" cx="${C}" cy="${C}" r="4"/>` +
      `<text class="rose-peak" x="${C + 3}" y="${C - R + 8}">${peak.toLocaleString()} QSOs</text></svg>`;
  }

  function bars(v) {
    const max = Math.max(1, ...v.bands.map((b) => b.n)), all = v.bands.reduce((t, b) => t + b.n, 0) || 1;
    return v.bands.map((b) => `<li class="${b.band === pick.band ? "on" : ""}" data-band="${esc(b.band)}"><b>${esc(b.band)}</b>` +
      `<span>${b.n.toLocaleString()} (${f1(100 * b.n / all)}%)</span><i style="width:${f1(100 * b.n / max)}%"></i></li>`).join("");
  }

  function farthest(v) {
    return v.sectors.map((s, i) => (s.far ? `<li><b>${POINTS[i]}</b>${esc(s.far)}<span>${km(s.km)}</span></li>` : "")).join("");
  }

  function render() {
    if (!body) return;
    const note = (t) => { body.innerHTML = `<div class="rose"><p class="rose-note">${esc(t)}</p></div>`; };
    if (snap.error) return note(snap.error);
    if (!snap.ready) return note("The logbook's rose index is still being built; the rose follows in a moment.");
    if (!ready()) return note("The Rose tab runs on the station page.");
    if (pick.band !== "All" && !(snap.bands || []).includes(pick.band)) pick.band = "All";
    if (pick.mode !== "All" && !(snap.modes || []).includes(pick.mode)) pick.mode = "All";
    const v = RRUI.roseView({ snap, band: pick.band, mode: pick.mode, months: pick.months });
    const bandList = [["All", "All"], ...(snap.bands || []).slice().sort((a, b) => parseFloat(b) - parseFloat(a)).map((b) => [b, b])];
    const modeList = [["All", "All"], ...v.modes.map((m) => [m, m])];
    const scope = `${pick.band === "All" ? "all bands" : pick.band}, ${pick.mode === "All" ? "all modes" : pick.mode}, ${v.since ? `since ${v.since}` : "all time"}`;
    body.innerHTML = `<div class="rose">
      <div class="rose-bar">${chips(bandList, pick.band, "band", "Band")}${chips(modeList, pick.mode, "mode", "Mode")}${chips(WINDOWS, pick.months, "months", "Window")}</div>
      <div class="rose-main">
        <figure class="rose-fig">${rose(v)}
          <figcaption><b>${v.total.toLocaleString()}</b> QSOs placed (${esc(scope)}).
            Lobe length is QSOs that way; colour is the mean SNR you were given (data modes).
            ${snap.unplaced ? `${Number(snap.unplaced).toLocaleString()} of ${Number(snap.qsos).toLocaleString()} in the log have no grid at one end and aren't drawn.` : ""}
            <span class="rose-legend">${TONES.map(([t, l]) => `<span><i class="${t}"></i>${l}</span>`).join("")}</span>
          </figcaption>
        </figure>
        <div class="rose-side">
          <section><h4>Bands</h4><ol class="rose-bands">${bars(v) || "<li>No QSOs in this window.</li>"}</ol></section>
          <section><h4>Farthest each way</h4><ol class="rose-far">${farthest(v)}</ol></section>
        </div>
      </div>
      <p class="rose-note">Worked is where you made contacts, which leans toward who you chose to call. Where you're heard (PSKReporter) comes next.</p>
    </div>`;
    body.querySelectorAll("button[data-band]").forEach((el) => { el.onclick = () => set("band", el.dataset.band); });
    body.querySelectorAll("li[data-band]").forEach((el) => { el.onclick = () => set("band", el.dataset.band === pick.band ? "All" : el.dataset.band); });
    body.querySelectorAll("[data-mode]").forEach((el) => { el.onclick = () => set("mode", el.dataset.mode); });
    body.querySelectorAll("[data-months]").forEach((el) => { el.onclick = () => set("months", Number(el.dataset.months)); });
  }

  function set(k, v) { pick[k] = v; store.set(`rose.${k}`, v); render(); }

  addons.register("rose", {
    mount(b) { body = b; render(); },
    hello(s) { snap = s || {}; render(); },
    event(m) { snap = { ...m }; delete snap.t; delete snap.addon; render(); },
    off() { snap = {}; render(); },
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
