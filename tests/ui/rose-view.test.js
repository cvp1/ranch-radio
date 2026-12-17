"use strict";
// roseView (static/ui/rose-view.js): the Rose tab's sums over the station's
// rose cells, by band, mode and window. Run by tests/ui_decisions_test.py.
const test = require("node:test");
const assert = require("node:assert/strict");
require("../../static/ui/rose-view.js");
const { roseView } = globalThis.RRUI;

// cells: [band_i, mode_i, sector, month_i, ring, n, snr_sum, snr_n, km_max, far]
const SNAP = {
  qsos: 12, unplaced: 1,
  bands: ["20m", "40m"], modes: ["FT8", "SSB"], months: ["2026-01", "2026-11", "2026-12"], rings: [1000, 4000, 8000, 13000],
  cells: [
    [0, 0, 2, 2, 3, 4, -20, 4, 9000, "N9ABC"],     // 20m FT8 NE Dec, long haul: mean -5
    [0, 0, 2, 0, 3, 2, -40, 2, 12000, "N9ABD"],    // 20m FT8 NE Jan, long haul: mean -20, farther
    [1, 0, 12, 1, 2, 3, 3, 3, 4000, "N9ABE"],      // 40m FT8 W Nov, two hops: mean +1
    [0, 1, 2, 2, 1, 2, 0, 0, 2000, "N9ABF"],       // 20m SSB NE Dec, one hop: no SNR
  ],
};
const NOW = new Date(Date.UTC(2026, 11, 16));

test("all of it: counts, mean SNR, farthest and its call per sector", () => {
  const v = roseView({ snap: SNAP, now: NOW });
  assert.equal(v.total, 11);
  assert.equal(v.peak, 8);
  assert.deepEqual(v.sectors[2], { n: 8, snr: -10, snrN: 6, km: 12000, far: "N9ABD", tone: "fair" });
  assert.deepEqual(v.sectors[12], { n: 3, snr: 1, snrN: 3, km: 4000, far: "N9ABE", tone: "good" });
  assert.equal(v.sectors[0].n, 0);
  assert.equal(v.sectors[0].tone, "none");
  assert.equal(v.since, null);
});

test("a band filter narrows the rose; the band bars ignore it, most first", () => {
  const v = roseView({ snap: SNAP, band: "40m", now: NOW });
  assert.equal(v.total, 3);
  assert.deepEqual(v.bands, [{ band: "20m", n: 8 }, { band: "40m", n: 3 }]);
});

test("a mode filter: SSB only, so no SNR anywhere", () => {
  const v = roseView({ snap: SNAP, mode: "SSB", now: NOW });
  assert.equal(v.total, 2);
  assert.equal(v.sectors[2].snr, null);
  assert.deepEqual(v.bands, [{ band: "20m", n: 2 }]);
});

test("windows are calendar months, this one included", () => {
  assert.equal(roseView({ snap: SNAP, months: 1, now: NOW }).total, 6);
  assert.equal(roseView({ snap: SNAP, months: 1, now: NOW }).since, "2026-12");
  assert.equal(roseView({ snap: SNAP, months: 3, now: NOW }).total, 9);
  assert.equal(roseView({ snap: SNAP, months: 12, now: NOW }).total, 11);
  assert.equal(roseView({ snap: SNAP, months: 12, now: NOW }).since, "2026-01");
  assert.equal(roseView({ snap: SNAP, months: 3, now: new Date(Date.UTC(2027, 0, 5)) }).since, "2026-11");
});

test("SNR tones on the four steps", () => {
  const one = (sum) => roseView({ snap: { bands: ["20m"], modes: ["FT8"], months: ["2026-12"], cells: [[0, 0, 0, 0, 0, 1, sum, 1, 1, "N9ABC"]] }, now: NOW }).sectors[0].tone;
  assert.deepEqual([one(0), one(-1), one(-10), one(-11), one(-18), one(-19)], ["good", "fair", "fair", "weak", "weak", "faint"]);
});

test("an empty or missing snapshot draws nothing and does not throw", () => {
  for (const snap of [{}, undefined]) {
    const v = roseView({ snap, now: NOW });
    assert.equal(v.total, 0);
    assert.equal(v.peak, 0);
    assert.equal(v.sectors.length, 16);
    assert.deepEqual(v.bands, []);
  }
});

test("range: the sector-by-ring grid sums the same cells, its peak the busiest cell", () => {
  const v = roseView({ snap: SNAP, now: NOW });
  assert.deepEqual(v.rings, [1000, 4000, 8000, 13000]);
  assert.equal(v.grid.length, 16);
  assert.equal(v.grid[2].length, 5);
  assert.deepEqual(v.grid[2].map((g) => g.n), [0, 2, 0, 6, 0]);
  assert.deepEqual(v.grid[2][3], { n: 6, snr: -10, snrN: 6, km: 12000, far: "N9ABD", tone: "fair", cls: 2 });
  assert.equal(v.grid[12][2].n, 3);
  assert.equal(v.gridPeak, 6);
  assert.equal(v.grid.flat().reduce((t, g) => t + g.n, 0), v.total);
});

test("range: filters narrow the grid too", () => {
  const v = roseView({ snap: SNAP, band: "20m", mode: "FT8", months: 1, now: NOW });
  assert.deepEqual(v.grid[2].map((g) => g.n), [0, 0, 0, 4, 0]);
  assert.equal(v.gridPeak, 4);
});

test("range: a ring past the edges lands in the last; a snapshot without rings is one ring", () => {
  const snap = { ...SNAP, cells: [[0, 0, 0, 0, 9, 1, 0, 0, 1, "N9ABC"]] };
  assert.equal(roseView({ snap, now: NOW }).grid[0][4].n, 1);
  const v = roseView({ snap: { ...SNAP, rings: undefined }, now: NOW });
  assert.equal(v.grid[2].length, 1);
  assert.equal(v.grid[2][0].n, 8);
});

test("shading classes: quantiles of the non-empty cells, each cell in the class its count falls in", () => {
  const counts = [1, 2, 3, 5, 8, 13, 40, 120, 400, 1500];
  const snap = { bands: ["20m"], modes: ["FT8"], months: ["2026-12"], rings: [1000, 4000, 8000, 13000],
                 cells: counts.map((n, i) => [0, 0, i, 0, 1, n, 0, 0, 1, "N9ABC"]) };
  const v = roseView({ snap, now: NOW });
  assert.deepEqual(v.gridBreaks, [2, 5, 13, 120, 1500]);
  assert.deepEqual(counts.map((_, i) => v.grid[i][1].cls), [0, 0, 1, 1, 2, 2, 3, 3, 4, 4]);
  assert.equal(v.grid[0][0].cls, -1);
  assert.equal(v.grid[15][1].cls, -1);
});

test("shading classes: few distinct counts give fewer classes; none give none", () => {
  const snap = { bands: ["20m"], modes: ["FT8"], months: ["2026-12"], rings: [1000],
                 cells: [[0, 0, 0, 0, 0, 3, 0, 0, 1, "N9ABC"], [0, 0, 1, 0, 0, 3, 0, 0, 1, "N9ABD"]] };
  const v = roseView({ snap, now: NOW });
  assert.deepEqual(v.gridBreaks, [3]);
  assert.equal(v.grid[0][0].cls, 0);
  assert.deepEqual(roseView({ snap: {}, now: NOW }).gridBreaks, []);
});

// The heard layer (rose_heard) keys its recent days by day, older ones by month.
test("day windows: the last N UTC days, today included; month keys filter with day keys", () => {
  const snap = {
    bands: ["20m"], modes: ["FT8"], months: ["2026-10", "2026-12-09", "2026-12-10", "2026-12-16"], rings: [1000],
    cells: [
      [0, 0, 0, 0, 0, 1, 0, 0, 500, "N9ABC"],      // October, folded into its month
      [0, 0, 0, 1, 0, 2, 0, 0, 500, "N9ABD"],      // 9 Dec
      [0, 0, 0, 2, 0, 4, 0, 0, 500, "N9ABE"],      // 10 Dec
      [0, 0, 0, 3, 0, 8, 0, 0, 500, "N9ABF"],      // 16 Dec (today)
    ],
  };
  assert.equal(roseView({ snap, days: 1, now: NOW }).total, 8);
  assert.equal(roseView({ snap, days: 1, now: NOW }).since, "2026-12-16");
  assert.equal(roseView({ snap, days: 7, now: NOW }).total, 12);
  assert.equal(roseView({ snap, days: 7, now: NOW }).since, "2026-12-10");
  assert.equal(roseView({ snap, days: 7, now: new Date(Date.UTC(2027, 0, 3)) }).since, "2026-12-28");
  assert.equal(roseView({ snap, months: 1, now: NOW }).total, 14);
  assert.equal(roseView({ snap, months: 3, now: NOW }).total, 15);
  assert.equal(roseView({ snap, now: NOW }).total, 15);
});

test("hour windows: the last N hours, this one included; days and months left out", () => {
  const snap = {
    bands: ["20m"], modes: ["FT8"], months: ["2026-11", "2026-12-15", "2026-12-15T13", "2026-12-16T11"], rings: [1000],
    cells: [
      [0, 0, 0, 0, 0, 1, 0, 0, 500, "N9ABC"],      // November
      [0, 0, 0, 1, 0, 2, 0, 0, 500, "N9ABD"],      // 15 Dec, folded into its day
      [0, 0, 0, 2, 0, 4, 0, 0, 500, "N9ABE"],      // 15 Dec 13 UTC: 23 hours before NOW + 12 h
      [0, 0, 0, 3, 0, 8, 0, 0, 500, "N9ABF"],      // 16 Dec 11 UTC
    ],
  };
  const now = new Date(Date.UTC(2026, 11, 16, 12, 30));
  assert.equal(roseView({ snap, hours: 24, now }).since, "2026-12-15T13");
  assert.equal(roseView({ snap, hours: 24, now }).total, 12);
  assert.equal(roseView({ snap, hours: 1, now }).total, 0);
  assert.equal(roseView({ snap, days: 7, now }).total, 14);
});
