"use strict";

// The Rose tab's view (2026-12-16): the logbook's QSOs by compass bearing,
// for one band, mode and window. Pure: static/addons/rose.js draws it.
//
// The station sends its rose index whole (logsync_rose.RoseIndex.view: cells
// of band, mode, sector, month, distance ring), because a read-only page may send no add-on
// commands; the page adds up the cells its filter keeps, here.
//
//   snap     {bands, modes, months, rings, cells: [[band_i, mode_i, sector,
//            month_i, ring, n, snr_sum, snr_n, km_max, far_call]], qsos, unplaced}
//            rings: the km where each ring ends; the last ring is open
//   band     a band ("20m") or "All"
//   mode     an operating mode ("FT8") or "All"
//   months   0 for all of it, else the last N calendar months (UTC), this one
//            included: 1 is this month so far
//   days     instead of months: the last N UTC days, today included
//   hours    instead of either: the last N hours, this one included. Periods
//            are compared as strings, so hour keys ("2026-12-17T15"), day keys
//            ("2026-12-17": the heard layer's, rose_heard) and month keys
//            ("2026-11") filter together: a month window keeps all three, a
//            day window days and hours, an hour window hours.
//   now      a Date (tests pass one)
//
// -> {sectors: [16 x {n, snr, snrN, km, far, tone}], total, peak, bands:
//     [{band, n}], modes: [...], since, rings, grid, gridPeak}
//   grid     [16 sectors][rings.length + 1] of {n, snr, snrN, km, far, tone}:
//            the Range view's cells, bearing by distance
//   gridPeak the busiest grid cell's count
//   gridBreaks the upper count of each shading class, ascending (at most
//            CLASSES): quantiles of the non-empty cells shown, so each class
//            holds about as many cells. Counts this skewed (1 to ~1,500) in
//            a smooth fade left a 40 and a 400 looking alike (2026-12-16).
//            Each grid cell carries cls: its class, or -1 when empty.
//   snr      the mean dB report over the sector's data-mode QSOs, or null
//   tone     "good" >= 0 dB, "fair" to -10, "weak" to -18, "faint" below,
//            "none" without an SNR (the four steps rose panels commonly use)
//   bands    QSOs per band under the mode and window (not the band filter:
//            the bars are how you pick one), most first, empty bands left out
//   since    the first period counted ("2026-10", or "2026-12-11" for a day
//            window), or null for all of it
(() => {
  const BAND_ORDER = ["2200m", "630m", "160m", "80m", "60m", "40m", "30m", "20m", "17m", "15m", "12m", "10m", "6m", "4m", "2m", "1.25m", "70cm"];
  const MODE_FIRST = ["FT8", "FT4", "SSB", "CW", "JS8", "RTTY"];
  const N_SECTORS = 16;
  const CLASSES = 5;

  // Upper bounds of up to `k` classes over the counts: quantiles, deduped, the
  // last always the largest. [] for no counts.
  function breaks(counts, k) {
    const xs = counts.filter((n) => n > 0).sort((a, b) => a - b);
    if (!xs.length) return [];
    const out = [];
    for (let i = 1; i <= k; i++) {
      const b = xs[Math.min(xs.length - 1, Math.ceil((i / k) * xs.length) - 1)];
      if (!out.length || b > out[out.length - 1]) out.push(b);
    }
    return out;
  }
  const classOf = (n, br) => (n > 0 ? br.findIndex((b) => n <= b) : -1);

  function tone(snr) {
    if (snr === null) return "none";
    if (snr >= 0) return "good";
    if (snr >= -10) return "fair";
    if (snr >= -18) return "weak";
    return "faint";
  }

  function firstMonth(now, months) {
    if (!months) return null;
    const d = new Date(Date.UTC(now.getUTCFullYear(), now.getUTCMonth() - (months - 1), 1));
    return `${d.getUTCFullYear()}-${String(d.getUTCMonth() + 1).padStart(2, "0")}`;
  }

  function firstDay(now, days) {
    if (!days) return null;
    return new Date(Date.UTC(now.getUTCFullYear(), now.getUTCMonth(), now.getUTCDate() - (days - 1))).toISOString().slice(0, 10);
  }

  function firstHour(now, hours) {
    return new Date(now.getTime() - (hours - 1) * 3600e3).toISOString().slice(0, 13);
  }

  function roseView({ snap = {}, band = "All", mode = "All", months = 0, days = 0, hours = 0, now = new Date() } = {}) {
    const bands = snap.bands || [], modes = snap.modes || [], ms = snap.months || [];
    const since = hours ? firstHour(now, hours) : days ? firstDay(now, days) : firstMonth(now, months);
    const rings = snap.rings || [];
    const blank = () => ({ n: 0, sum: 0, snrN: 0, km: 0, far: "" });
    const acc = Array.from({ length: N_SECTORS }, blank);
    const cellAcc = Array.from({ length: N_SECTORS }, () => Array.from({ length: rings.length + 1 }, blank));
    const add = (a, n, sum, sn, km, far) => {
      a.n += n; a.sum += sum; a.snrN += sn;
      if (km > a.km) { a.km = km; a.far = far; }
    };
    const perBand = {};
    for (const c of snap.cells || []) {
      const [bi, mi, s, ti, r, n, sum, sn, km, far] = c;
      if (mode !== "All" && modes[mi] !== mode) continue;
      if (since && (ms[ti] || "") < since) continue;
      perBand[bands[bi]] = (perBand[bands[bi]] || 0) + n;
      if (band !== "All" && bands[bi] !== band) continue;
      if (!acc[s]) continue;
      add(acc[s], n, sum, sn, km, far);
      const g = cellAcc[s][Math.min(Math.max(r | 0, 0), rings.length)];
      add(g, n, sum, sn, km, far);
    }
    const done = (a) => {
      const snr = a.snrN ? Math.round((a.sum / a.snrN) * 10) / 10 : null;
      return { n: a.n, snr, snrN: a.snrN, km: a.km, far: a.far, tone: tone(snr) };
    };
    const sectors = acc.map(done);
    const grid = cellAcc.map((row) => row.map(done));
    const gridBreaks = breaks(grid.flat().map((g) => g.n), CLASSES);
    for (const row of grid) for (const g of row) g.cls = classOf(g.n, gridBreaks);
    const rank = (b) => (BAND_ORDER.includes(b) ? BAND_ORDER.indexOf(b) : 99);
    const mrank = (m) => (MODE_FIRST.includes(m) ? MODE_FIRST.indexOf(m) : 99);
    return {
      sectors,
      total: sectors.reduce((t, s) => t + s.n, 0),
      peak: Math.max(0, ...sectors.map((s) => s.n)),
      bands: Object.entries(perBand).filter(([, n]) => n).map(([b, n]) => ({ band: b, n })).sort((x, y) => y.n - x.n || rank(x.band) - rank(y.band)),
      modes: [...modes].sort((x, y) => mrank(x) - mrank(y) || x.localeCompare(y)),
      since,
      rings,
      grid,
      gridPeak: Math.max(0, ...grid.flat().map((g) => g.n)),
      gridBreaks,
    };
  }

  globalThis.RRUI = Object.assign(globalThis.RRUI || {}, { roseView });
})();
