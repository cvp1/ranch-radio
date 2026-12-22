"use strict";
// operatePanels (static/ui/operate-panels.js): what Operate's Panels menu may
// hide and how the rest is laid out. Run by tests/ui_decisions_test.py.
const test = require("node:test");
const assert = require("node:assert/strict");
require("../../static/ui/operate-panels.js");
const P = globalThis.RRUI.operatePanels;
const ALL = ["radio", "roster", "map"];

test("nothing stored, or nonsense: every pane", () => {
  for (const h of [undefined, null, "map", 7, {}, [], [1, null]]) assert.deepEqual(P.shownPanes(h, ALL), ALL);
});

test("a tick hides, another shows; the list is of what is hidden", () => {
  const h = P.set([], "map", false, ALL);
  assert.deepEqual(h, ["map"]);
  assert.deepEqual(P.shownPanes(h, ALL), ["radio", "roster"]);
  assert.deepEqual(P.set(h, "map", true, ALL), []);
});

test("the last pane stays, whatever the order", () => {
  for (const keep of ALL) {
    let h = [];
    for (const p of [...ALL.filter((x) => x !== keep), keep]) h = P.set(h, p, false, ALL);
    assert.deepEqual(P.shownPanes(h, ALL), [keep]);
    assert.equal(P.canHide(h, keep, ALL), false);
  }
});

test("a stored list that hides every pane shows the first; ticking from there works", () => {
  assert.deepEqual(P.shownPanes(ALL, ALL), ["radio"]);
  assert.deepEqual(P.shownPanes(P.set(ALL, "map", true, ALL), ALL), ["radio", "map"]);
});

test("an add-on that is off is ignored, and still hidden when it is back", () => {
  assert.deepEqual(P.shownPanes(["map"], ["radio", "roster"]), ["radio", "roster"]);
  assert.equal(P.count(["map"], ["radio", "roster"]), 0);
  assert.deepEqual(P.set(["map"], "roster", false, ["radio", "roster"]), ["map", "roster"]);
});

test("the radio pane's parts; no id for the dial, STOP TX, arm or PTT", () => {
  assert.deepEqual(P.PARTS.map((p) => p[0]), ["radio.meters", "radio.scope", "radio.bandmode"]);
  const h = P.set([], "radio.scope", false, ALL);
  assert.deepEqual(P.hiddenParts(h), ["radio.scope"]);
  for (const id of ["radio.txpanel", "radio.vfo", "stop", "ptt", "rig-bar"]) assert.deepEqual(P.set([], id, false, ALL), []);
  assert.equal(P.count(h, ALL), 1);
  assert.equal(P.count([...h, "radio"], ALL), 1);       // a part of a hidden pane is not counted twice
});

test("the grid: the panes left keep their shares; all of them, the sheet's own", () => {
  const areas = { radio: "radio", roster: "s1", map: "s2" }, tracks = { radio: "36fr", s1: "26fr", s2: "38fr" };
  assert.equal(P.grid(ALL, ALL, areas, tracks, true), null);
  assert.deepEqual(P.grid(["roster", "map"], ALL, areas, tracks, true),
    { columns: "minmax(0, 26fr) minmax(0, 38fr)", rows: "auto minmax(0, 1fr)", areas: '"strip strip" "s1 s2"' });
  assert.deepEqual(P.grid(["map"], ALL, areas, tracks, false), { columns: "minmax(0, 38fr)", rows: "minmax(0, 1fr)", areas: '"s2"' });
});
