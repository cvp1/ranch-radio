"use strict";
// operateLayout (static/ui/operate-layout.js): how Operate arranges its panes
// for a window, at every width. Run by tests/ui_decisions_test.py.
const test = require("node:test");
const assert = require("node:assert/strict");
require("../../static/ui/operate-layout.js");
const { operateLayout } = globalThis.RRUI;

const P3 = ["radio", "roster", "map"];
const L = (width, height, o = {}) => operateLayout({ width, height, usableWidth: o.usable ?? width - 40, panes: o.panes ?? P3, selected: o.selected ?? null, lastAddon: o.lastAddon ?? null });

test("1500 and wider: every pane, side by side (as it always was)", () => {
  for (const h of [500, 820, 1000]) assert.deepEqual(L(1500, h), { kind: "wide", visible: P3, selected: "roster" });
  assert.equal(L(1600, 1000).kind, "wide");
});

test("1100-1499: tall (900+) stacks the panes beside the radio; shorter, the radio and one pane", () => {
  for (const w of [1100, 1366, 1499]) {
    assert.equal(L(w, 900).kind, "stack");
    assert.deepEqual(L(w, 900).visible, P3);
    assert.deepEqual(L(w, 899), { kind: "two", visible: ["radio", "roster"], selected: "roster" });
  }
  assert.deepEqual(L(1366, 700, { selected: "map" }).visible, ["radio", "map"]);
});

test("under 1100: two columns only with 840 usable and 600 high, else one pane", () => {
  assert.equal(L(1099, 899).kind, "two");
  assert.equal(L(1099, 1200).kind, "two");          // tall but narrow: no stack under 1100
  assert.equal(L(900, 700, { usable: 840 }).kind, "two");
  assert.equal(L(900, 700, { usable: 839 }).kind, "one");
  assert.equal(L(1024, 600).kind, "two");
  assert.equal(L(1024, 599).kind, "one");
  assert.equal(L(1366, 599).kind, "one");          // the height rule holds under 1500 at any width
  assert.equal(L(701, 900).kind, "one");            // 701 - 40 < 840
  assert.equal(L(700, 900).kind, "one");
  assert.deepEqual(L(390, 844, { selected: "map" }), { kind: "one", visible: ["map"], selected: "map" });
});

test("one pane: the primary working pane by default, Radio one tap away", () => {
  assert.deepEqual(L(390, 844), { kind: "one", visible: ["roster"], selected: "roster" });
  assert.deepEqual(L(390, 844, { selected: "radio" }), { kind: "one", visible: ["radio"], selected: "radio" });
});

test("Radio selected in two columns: the radio and the last add-on", () => {
  assert.deepEqual(L(1024, 768, { selected: "radio", lastAddon: "map" }), { kind: "two", visible: ["radio", "map"], selected: "radio" });
  assert.deepEqual(L(1024, 768, { selected: "radio" }).visible, ["radio", "roster"]);
});

test("a selection that is gone: the first surviving add-on", () => {
  assert.deepEqual(L(390, 844, { selected: "cw" }).selected, "roster");
  assert.deepEqual(L(1024, 768, { selected: "radio", lastAddon: "gone" }).visible, ["radio", "roster"]);
});

test("one add-on (the Map only): two shows both; one shows the pick", () => {
  const panes = ["radio", "map"];
  assert.deepEqual(L(1024, 768, { panes }), { kind: "two", visible: ["radio", "map"], selected: "map" });
  assert.deepEqual(L(390, 844, { panes }), { kind: "one", visible: ["map"], selected: "map" });
  assert.deepEqual(L(1600, 1000, { panes }).visible, ["radio", "map"]);
});

test("the radio pane hidden (Panels): two add-ons side by side, one at a time on a phone", () => {
  assert.deepEqual(L(1366, 700, { panes: ["roster", "map"] }).visible, ["roster", "map"]);
  assert.deepEqual(L(390, 844, { panes: ["roster", "map"], selected: "radio" }).visible, ["roster"]);
});

test("only the radio: the radio, every size", () => {
  for (const [w, h] of [[390, 844], [1024, 768], [1600, 1000]]) assert.deepEqual(L(w, h, { panes: ["radio"] }).visible, ["radio"]);
});

test("a height-only change keeps the selection", () => {
  const a = L(1366, 950, { selected: "map" }), b = L(1366, 700, { selected: "map" });
  assert.equal(a.selected, "map");
  assert.equal(b.selected, "map");
});

test("bad input: never throws, never an empty view", () => {
  assert.deepEqual(operateLayout({}).visible, ["radio"]);
  assert.equal(operateLayout({ width: NaN, height: NaN, panes: P3 }).kind, "one");
});
