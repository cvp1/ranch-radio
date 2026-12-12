"use strict";
// radioContext (static/ui/radio-context.js): which radio Operate and the bar
// act on (focus), which one is being viewed, and whether the preference had
// to fall back. Run by tests/ui_decisions_test.py.
const test = require("node:test");
const assert = require("node:assert/strict");
require("../../static/ui/radio-context.js");
const { radioContext } = globalThis.RRUI;

const A = { id: "A", present: true, shared: true };
const B = { id: "B", present: true };
const Boff = { id: "B", present: false };

test("the preferred radio, when present; viewing another is independent", () => {
  assert.deepEqual(radioContext({ radios: [A, B], preferredId: "B", view: "A" }),
    { focusId: "B", viewedId: "A", differs: true, fallback: false });
  assert.deepEqual(radioContext({ radios: [A, B], preferredId: "B", view: "B" }),
    { focusId: "B", viewedId: "B", differs: false, fallback: false });
});

test("no preference: the shared radio, else the first present; not a fallback", () => {
  assert.equal(radioContext({ radios: [B, A], preferredId: null, view: "home" }).focusId, "A");
  assert.equal(radioContext({ radios: [B, { id: "C", present: true }], preferredId: null }).focusId, "B");
  assert.equal(radioContext({ radios: [A, B], preferredId: null }).fallback, false);
});

test("the preferred radio gone: falls back, says so, keeps nothing else", () => {
  const c = radioContext({ radios: [A, Boff], preferredId: "B", view: "home" });
  assert.deepEqual(c, { focusId: "A", viewedId: null, differs: false, fallback: true });
});

test("zero present radios: no actionable target (never an offline one)", () => {
  assert.deepEqual(radioContext({ radios: [Boff], preferredId: "B", view: "B" }),
    { focusId: null, viewedId: "B", differs: false, fallback: true });
  assert.deepEqual(radioContext({ radios: [], preferredId: null, view: "home" }),
    { focusId: null, viewedId: null, differs: false, fallback: false });
  assert.equal(radioContext({}).focusId, null);
});

test("a view that is not a radio: viewedId null", () => {
  assert.equal(radioContext({ radios: [A, B], preferredId: "A", view: "operate" }).viewedId, null);
  assert.equal(radioContext({ radios: [A, B], preferredId: "A", view: "operate" }).differs, false);
});
