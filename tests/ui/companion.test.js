"use strict";
// static/ui/companion.js: where the focus radio's fixed CAT port and the
// station's shared port go (2026-12-19). The Heard rose joins in slice 03.
const test = require("node:test");
const assert = require("node:assert/strict");
require("../../static/ui/radio-context.js");
require("../../static/ui/companion.js");
const { companionRoute } = globalThis.RRUI;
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
