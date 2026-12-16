"use strict";
// roseView (static/ui/rose-view.js): the Rose tab's sums over the station's
// rose cells, by band, mode and window. Run by tests/ui_decisions_test.py.
const test = require("node:test");
const assert = require("node:assert/strict");
require("../../static/ui/rose-view.js");
const { roseView } = globalThis.RRUI;

// cells: [band_i, mode_i, sector, month_i, n, snr_sum, snr_n, km_max, far]
const SNAP = {
  qsos: 12, unplaced: 1,
  bands: ["20m", "40m"], modes: ["FT8", "SSB"], months: ["2026-01", "2026-11", "2026-12"],
  cells: [
    [0, 0, 2, 2, 4, -20, 4, 9000, "N9ABC"],     // 20m FT8 NE Dec: mean -5
    [0, 0, 2, 0, 2, -40, 2, 12000, "N9ABD"],    // 20m FT8 NE Jan: mean -20, farther
    [1, 0, 12, 1, 3, 3, 3, 4000, "N9ABE"],      // 40m FT8 W Nov: mean +1
    [0, 1, 2, 2, 2, 0, 0, 2000, "N9ABF"],       // 20m SSB NE Dec: no SNR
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
  const one = (sum) => roseView({ snap: { bands: ["20m"], modes: ["FT8"], months: ["2026-12"], cells: [[0, 0, 0, 0, 1, sum, 1, 1, "N9ABC"]] }, now: NOW }).sectors[0].tone;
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
