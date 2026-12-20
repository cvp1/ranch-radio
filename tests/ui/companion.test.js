"use strict";
// static/ui/companion.js: where the focus radio's fixed CAT port and the
// station's shared port go (2026-12-19), and the Heard rose (slice 03).
const test = require("node:test");
const assert = require("node:assert/strict");
require("../../static/ui/radio-context.js");
require("../../static/ui/rose-view.js");
require("../../static/ui/companion.js");
const { companionRoute, companionRose } = globalThis.RRUI;
const radios = [
  { id: "a", name: "IC-7300", present: true, shared: true, rigctl: 4533 },
  { id: "b", name: "G90", present: true, shared: false, rigctl: 4534 },
  { id: "c", name: "Remote", present: true, remote: "Peer", rigctl: 9999 },
];
const route = (x = {}) => companionRoute({ radios, preferredId: "b", sharedPort: 4532, synced: true, ...x });
test("selection does not reroute a shared port", () => {
  assert.deepEqual(route(), { focusId: "b", fallback: false, fixed: 4534, remote: null,
    shared: 4532, targetId: "a", different: true });
  assert.equal(route({ preferredId: "a" }).different, false);
  assert.equal(route({ preferredId: "c" }).fixed, null);
  assert.equal(route({ preferredId: "c" }).remote, "Peer");
  assert.equal(route({ radios: [radios[0]] }).fallback, true);
  assert.equal(route({ radios: [] }).focusId, null);
});
test("unknown, ambiguous and disabled routes stay distinct", () => {
  assert.equal(route({ synced: false }).shared, null);
  assert.equal(route({ synced: false }).fixed, null);
  assert.equal(route({ sharedPort: 0 }).shared, 0);
  for (const sharedPort of [null, undefined, -1, 65536, "4532", 4.5]) {
    assert.equal(route({ sharedPort }).shared, null);
    assert.equal(route({ sharedPort }).targetId, null);
  }
  for (const list of [[radios[1]], [radios[0], { ...radios[1], shared: true }]]) {
    assert.equal(route({ radios: list }).targetId, null);
    assert.equal(route({ radios: list }).different, false);
  }
});
// The readings Companion prints, one per row of the plan's routing table
// (the radio names are fictional).
test("each routing outcome reads distinctly", () => {
  const { companionWords } = globalThis.RRUI;
  const two = [radios[0], radios[1]], names = { a: "IC-7300", b: "G90", c: "Remote (Peer)" };
  const say = (x, pref, synced = true) => companionWords(route({ radios: two, ...x, preferredId: pref, synced }), names, pref, synced);
  assert.deepEqual([say({}, "a").fixed, say({}, "a").shared], ["Fixed IC-7300 4533", "Shared 4532 → IC-7300 for new clients"]);
  assert.deepEqual([say({}, "b").fixed, say({}, "b").shared], ["Fixed G90 4534", "Shared 4532 → IC-7300 for new clients · Different radio"]);
  assert.equal(say({ sharedPort: 0 }, "a").shared, "Shared CAT disabled");
  assert.equal(say({ sharedPort: undefined }, "a").shared, "Shared destination unknown");
  assert.equal(say({}, "a", false).shared, "Shared destination unknown");
  assert.equal(say({}, "a", false).fixed, "Fixed port unknown");
  assert.equal(say({ radios: [radios[1], { ...radios[0], shared: false }] }, "a").shared, "Shared 4532 · Port known, destination unknown");
  const peer = companionWords(route({ preferredId: "c" }), names, "c", true);
  assert.equal(peer.fixed, "On Peer station, no local fixed port");
  const gone = companionWords(route({ radios: [radios[0], { ...radios[1], present: false }], preferredId: "b" }), names, "b", true);
  assert.equal(gone.kept, "Temporary focus IC-7300 · preferred G90 retained");
  assert.equal(gone.fixed, "Fixed IC-7300 4533");
  const none = companionWords(route({ radios: [], preferredId: "b" }), names, "b", true);
  assert.equal(none.fixed, "No radio to act on");
  assert.equal(none.focus, null);
});

// The Heard rose (slice 03). Fixture: 20 m has six reports in sector 13
// (WNW) inside the window, 40 m eighteen in sector 4 (E), 10 m none; cells
// outside the 24 hours (the day key, the older hour) must not count.
const now = new Date("2026-12-19T12:20:00Z");
const heard = { bands: ["20m", "40m"], modes: ["FT8"], rings: [1000],
  months: ["2026-12-19T12", "2026-12-18T13", "2026-12-18T12", "2026-12-17"],
  cells: [[0,0,13,0,0,4,0,0,800,"N9ABC"], [0,0,13,1,0,2,0,0,700,"N9ABD"],
    [0,0,4,2,0,20,0,0,600,"N9ABE"], [1,0,4,0,0,18,0,0,400,"N9ABF"],
    [0,0,4,3,0,90,0,0,500,"N9ABG"]] };
test("Heard uses the band and current plus 23 preceding UTC hour buckets", () => {
  const v = companionRose({ heard, band: "20m", now });
  assert.equal(v.total, 6);
  assert.equal(v.sectors[13].n, 6);
  assert.equal(v.sectors[4].n, 0);
  assert.equal(companionRose({ heard, band: "10m", now }).total, 0);
  assert.equal(companionRose({ heard, band: null, now }), null);
  assert.equal(companionRose({ heard: null, band: "20m", now }), null);
});
test("the Heard words: the plan's fixture, ties, and every empty state apart", () => {
  const { companionHeard, lobePoints } = globalThis.RRUI;
  const ok = { state: "ok", heard };
  const v20 = companionRose({ heard, band: "20m", now });
  const w = companionHeard({ src: ok, band: "20m", view: v20 });
  assert.deepEqual([w.title, w.peak, w.source], ["20 m · Heard you · 24 h", "WNW · 6 of 6 reports", "PSKReporter · station-wide"]);
  assert.deepEqual(w.sectors, [{ i: 13, point: "WNW", n: 6, max: true }]);
  const w40 = companionHeard({ src: ok, band: "40m", view: companionRose({ heard, band: "40m", now }) });
  assert.equal(w40.peak, "E · 18 of 18 reports");
  // A tie: both busiest sectors named.
  const tie = { ...heard, cells: [...heard.cells, [0,0,2,0,0,6,0,0,300,"N9ABH"]] };
  assert.equal(companionHeard({ src: { state: "ok", heard: tie }, band: "20m", view: companionRose({ heard: tie, band: "20m", now }) }).peak,
    "NE, WNW · 6 each of 12 reports");
  assert.equal(companionHeard({ src: ok, band: "10m", view: companionRose({ heard, band: "10m", now }) }).peak, "No reports on 10 m in 24 h");
  assert.equal(companionHeard({ src: { state: "off" }, band: "20m" }).peak, "Rose is off");
  assert.equal(companionHeard({ src: { state: "absent" }, band: "20m" }).peak, "Reports unavailable");
  assert.equal(companionHeard({ src: { state: "error", why: "import failed" }, band: "20m" }).caveat, "import failed");
  assert.equal(companionHeard({ src: { state: "loading" }, band: "20m" }).peak, "Waiting for reports");
  assert.equal(companionHeard({ src: { state: "ok", heard: null }, band: "20m" }).peak, "Waiting for reports");
  const why = companionHeard({ src: { state: "ok", heard: null, reason: "Propagation is off" }, band: "20m" });
  assert.deepEqual([why.peak, why.caveat], ["Reports unavailable", "Propagation is off"]);
  // Retained data with a reason: shown, with the reason as a caveat.
  const kept = companionHeard({ src: { state: "ok", heard, reason: "PSKReporter did not answer" }, band: "20m", view: v20 });
  assert.deepEqual([kept.state, kept.caveat], ["ok", "PSKReporter did not answer"]);
  // A stale snapshot (the station link was replaced) is not shown as current.
  assert.equal(companionHeard({ src: { state: "ok", heard, stale: true }, band: "20m", view: v20 }).peak, "Waiting for reports");
  assert.equal(companionHeard({ src: ok, band: null, view: null }).state, "no-band");
  // The lobes: north up, clockwise; the busiest reaches 88; nothing for an empty or bad count.
  assert.equal(lobePoints(0, 4, 4).split(" ")[2], "0,-88");
  assert.equal(lobePoints(4, 4, 4).split(" ")[2], "88,0");
  assert.equal(lobePoints(13, 0, 6), "");
  assert.equal(lobePoints(13, 7, 6), "");
  assert.equal(lobePoints(13, NaN, 6), "");
});
test("a malformed index is refused, never drawn", () => {
  for (const cells of [[[0,0,13,0,0,-1]], [[0,0,13,0,0,Infinity]], [[0,0,13,0,0,"6"]], ["x"], [[0,0,1.5,0,0,1]]]) {
    assert.equal(companionRose({ heard: { ...heard, cells }, band: "20m", now }), null);
  }
});
test("the window rolls with the UTC hour, with no new report", () => {
  const later = new Date("2026-12-19T13:05:00Z");          // 2026-12-18T13 is now 24 h back: out
  assert.equal(companionRose({ heard, band: "20m", now: later }).total, 4);
});
