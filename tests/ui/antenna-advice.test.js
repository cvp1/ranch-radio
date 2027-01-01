"use strict";
// antennaAdvice (static/ui/antenna-advice.js): the rig bar's antenna chip and
// panel: hidden without a switch, unknown said as unknown, the band check
// behind the MY_ANTENNA stamp, and the model's sectors with the ones whose
// pick differs from the current antenna marked. Run by tests/ui_decisions_test.py.
const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
require("../../static/ui/antenna-advice.js");
const { antennaAdvice } = globalThis.RRUI;

// The fixture's sectors, shaped as antennas.py load_advice() sends them.
const raw = JSON.parse(fs.readFileSync(path.join(__dirname, "../fixtures/antenna-advice.json"), "utf8"));
const trim = (row) => row.map((s) => ({ from: s.from_deg, to: s.to_deg, pick: s.pick, margin_db: s.margin_db,
  gain_dbi: s.gain_dbi }));
const advice = { confidence: raw.confidence, confidence_note: raw.confidence_note, generated: raw.generated,
  antennas: raw.antennas, path_kinds: raw.path_kinds,
  bands: Object.fromEntries(Object.entries(raw.bands).map(([b, k]) => [b, { dx: trim(k.dx), regional: trim(k.regional) }])) };

const list = [{ id: "efhw", label: "80 m EFHW", bands: ["80m", "40m", "30m", "20m"] },
  { id: "fan", label: "40/20 m fan dipole", bands: ["40m", "20m"] }];
const view = (current, extra = {}) => ({ list, radios: { r1: { options: ["efhw", "fan"], current, since: current ? "2026-12-16T01:00:00Z" : null } },
  note: null, advice, advice_error: null, ...extra });

test("no antennas block, a broken one, or a radio without a switch: nothing drawn", () => {
  assert.equal(antennaAdvice({ antennas: null, radio: "r1", band: "40m" }), null);
  assert.equal(antennaAdvice({ antennas: { error: "not loaded" }, radio: "r1", band: "40m" }), null);
  assert.equal(antennaAdvice({ antennas: view("efhw"), radio: "r2", band: "40m" }), null);
  assert.equal(antennaAdvice({}), null);
});

test("unknown is said as unknown; nothing differs and the band is not ok", () => {
  const v = antennaAdvice({ antennas: view(null, { note: "antenna state unreadable" }), radio: "r1", band: "40m" });
  assert.equal(v.unknown, true);
  assert.equal(v.label, "unknown");
  assert.equal(v.bandOk, false);
  assert.equal(v.note, "antenna state unreadable");
  assert.equal(v.advice.differs, 0);
  assert.ok(v.advice.kinds.every((k) => k.sectors.every((s) => !s.differs)));
});

test("an antenna assumed from the band says auto; one set by hand, or none, doesn't", () => {
  const a = view("fan");
  Object.assign(a.radios.r1, { auto: true, follows: true });
  const v = RRUI.antennaAdvice({ antennas: a, radio: "r1", band: "20m" });
  assert.deepEqual([v.auto, v.follows], [true, true]);
  const h = RRUI.antennaAdvice({ antennas: view("fan"), radio: "r1", band: "20m" });
  assert.deepEqual([h.auto, h.follows], [false, false]);
  const n = view(null);
  n.radios.r1.auto = true;
  assert.equal(RRUI.antennaAdvice({ antennas: n, radio: "r1", band: "20m" }).auto, false);
});

test("a current antenna the list no longer has is unknown, never guessed", () => {
  const v = antennaAdvice({ antennas: view("gone"), radio: "r1", band: "40m" });
  assert.equal(v.unknown, true);
  assert.equal(v.current, null);
});

test("40 m on the EFHW: 12 sectors per path kind, the fan's sectors marked", () => {
  const v = antennaAdvice({ antennas: view("efhw"), radio: "r1", band: "40m" });
  assert.equal(v.advice.state, "ok");
  assert.deepEqual(v.advice.kinds.map((k) => k.kind), ["dx", "regional"]);
  assert.ok(v.advice.kinds.every((k) => k.sectors.length === 12));
  const dx = v.advice.kinds[0].sectors;
  assert.deepEqual(dx.filter((s) => s.differs).map((s) => s.from), [90, 270]);       // the fixture's fan picks
  assert.equal(dx[3].pickLabel, "40/20 m fan dipole");
  assert.equal(dx[3].margin, 2.9);
  assert.equal(dx[8].pick, "either");
  assert.equal(dx[8].differs, false);                                                 // either never differs
  assert.equal(v.advice.differs, 2 + 3);                                              // dx 2, regional 3
  assert.equal(v.bandOk, true);
  assert.equal(v.sole, null);                                                         // both list 40 m
  assert.match(v.advice.note, /not yet confirmed on air/);
  assert.equal(v.advice.kinds[0].desc, raw.path_kinds.dx);
});

test("the same band on the fan: the EFHW's sectors marked instead", () => {
  const v = antennaAdvice({ antennas: view("fan"), radio: "r1", band: "40m" });
  const dx = v.advice.kinds[0].sectors;
  assert.equal(dx[0].differs, true);
  assert.equal(dx[3].differs, false);
});

test("30 m on the fan: the fan doesn't list it; options say which antennas work", () => {
  const v = antennaAdvice({ antennas: view("fan"), radio: "r1", band: "30m" });
  assert.equal(v.bandOk, false);
  assert.equal(v.sole, "80 m EFHW");                                                  // what stamp() logs there
  assert.deepEqual(v.options.map((o) => [o.id, o.on, o.works]), [["efhw", false, true], ["fan", true, false]]);
  assert.equal(v.advice.kinds[0].sectors[0].margin, null);                            // one antenna modeled: no margin
  // The fan has no gain on 30 m: said once, and no sector claims the EFHW
  // "is modeled better" than an antenna that was never modeled there.
  assert.deepEqual(v.advice.notModeled, ["40/20 m fan dipole"]);
  assert.ok(v.advice.kinds.every((k) => k.sectors.every((s) => s.only && !s.differs)));
  assert.equal(v.advice.differs, 0);
});

test("a band with both antennas modeled: nothing not-modeled, no sector 'only'", () => {
  const v = antennaAdvice({ antennas: view("fan"), radio: "r1", band: "40m" });
  assert.deepEqual(v.advice.notModeled, []);
  assert.ok(v.advice.kinds.every((k) => k.sectors.every((s) => !s.only)));
});

test("an advice file without gain_dbi makes no not-modeled claim", () => {
  const bare = { ...advice, bands: { "30m": { dx: advice.bands["30m"].dx.map(({ gain_dbi, ...s }) => s),
    regional: advice.bands["30m"].regional.map(({ gain_dbi, ...s }) => s) } } };
  const v = antennaAdvice({ antennas: view("fan", { advice: bare }), radio: "r1", band: "30m" });
  assert.deepEqual(v.advice.notModeled, []);
  assert.equal(v.advice.kinds[0].sectors[0].only, false);
});

test("no band, a band the model lacks, or no file: the panel says why", () => {
  assert.equal(antennaAdvice({ antennas: view("efhw"), radio: "r1", band: null }).advice.state, "no-band");
  assert.equal(antennaAdvice({ antennas: view("efhw"), radio: "r1", band: "80m" }).advice.state, "band-not-modeled");
  const none = antennaAdvice({ antennas: view("efhw", { advice: null, advice_error: "the advice file is not there" }),
    radio: "r1", band: "40m" });
  assert.equal(none.advice.state, "none");
  assert.equal(none.advice.why, "the advice file is not there");
  assert.equal(none.label, "80 m EFHW");                                              // the selector still works
});
