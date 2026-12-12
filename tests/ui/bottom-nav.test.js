"use strict";
// bottomNav (static/ui/bottom-nav.js): a phone's bottom bar, its
// destinations and what More holds. Run by tests/ui_decisions_test.py.
const test = require("node:test");
const assert = require("node:assert/strict");
require("../../static/ui/bottom-nav.js");
const { bottomNav } = globalThis.RRUI;

const SHACK = { id: "home", label: "Shack" };
const OPERATE = { id: "operate", label: "Operate" };
const A = { id: "A", label: "Radio A", group: "radios" };
const B = { id: "B", label: "Radio B", group: "radios" };
const WL = { id: "winlink", label: "Winlink", group: "messaging" };
const PK = { id: "packet", label: "Packet", group: "messaging", off: true };
const MESH = { id: "mesh", label: "Mesh", group: "mesh", badge: 1 };
const CW = { id: "cw", label: "CW", group: "tools", folded: true, badge: 2 };
const MAP = { id: "map", label: "Map", group: "tools" };
const MODS = { id: "modules", label: "Modules" };
const labels = (r) => r.tabs.map((t) => t.label);

test("all five destinations plus tools, one unread Mesh: Mesh goes to More, with its unread", () => {
  const r = bottomNav({ view: "home", items: [SHACK, OPERATE, A, B, WL, MESH, MAP, MODS], radioId: "A" });
  assert.deepEqual(labels(r), ["Shack", "Radio", "Operate", "Messages"]);
  assert.equal(r.more.badge, 1);
  assert.ok(r.more.items.some((it) => it.id === "mesh"));
  assert.deepEqual(r.more.items.map((it) => it.id), ["B", "mesh", "map", "modules"]);
});

test("no Operate: Mesh has its button, with the unread on it, and More counts none of it", () => {
  const r = bottomNav({ view: "home", items: [SHACK, A, WL, MESH, MAP], radioId: "A" });
  assert.deepEqual(labels(r), ["Shack", "Radio", "Messages", "Mesh"]);
  assert.equal(r.tabs[3].badge, 1);
  assert.equal(r.more.badge, 0);
});

test("a destination the station lacks has no button (no empty slot)", () => {
  const r = bottomNav({ view: "home", items: [SHACK, MAP], radioId: null });
  assert.deepEqual(labels(r), ["Shack"]);
  assert.ok(r.tabs.every((t) => t.href));
});

test("a configured service that is offline keeps its button, marked off", () => {
  const r = bottomNav({ view: "home", items: [SHACK, A, { ...PK }], radioId: "A" });
  const m = r.tabs.find((t) => t.label === "Messages");
  assert.deepEqual([m.href, m.off], ["#/packet", true]);
});

test("Messages opens the open messaging view, else the first that is up", () => {
  assert.equal(bottomNav({ view: "packet", items: [SHACK, WL, PK] }).tabs[1].href, "#/packet");
  assert.equal(bottomNav({ view: "home", items: [SHACK, PK, WL] }).tabs[1].href, "#/winlink");
});

test("a folded add-on's unread counts once, on its mode under Operate", () => {
  const MODE = { id: "operate/cw", label: "CW", group: "operate", badge: 2 };
  const r = bottomNav({ view: "home", items: [SHACK, { id: "operate", group: "operate" }, MODE, A, CW], radioId: "A" });
  assert.equal(r.tabs.find((t) => t.key === "operate").badge, 2);
  assert.equal(r.more.badge, 0);
});

test("which is on: a destination's view, or More for a view no button opens", () => {
  const items = [SHACK, OPERATE, A, B, WL, MESH, MAP];
  assert.equal(bottomNav({ view: "operate/cw", items, radioId: "A" }).tabs.find((t) => t.on)?.label, "Operate");
  assert.equal(bottomNav({ view: "B", items, radioId: "A" }).tabs.find((t) => t.on)?.label, "Radio");
  const r = bottomNav({ view: "map", items, radioId: "A" });
  assert.deepEqual([r.tabs.some((t) => t.on), r.more.on], [false, true]);
  assert.equal(bottomNav({ view: "home", items, radioId: "A" }).more.on, false);
});

test("never more than four buttons and More", () => {
  const r = bottomNav({ view: "home", items: [SHACK, OPERATE, A, WL, MESH], radioId: "A" });
  assert.ok(r.tabs.length <= 4);
});
