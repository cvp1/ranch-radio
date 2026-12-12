"use strict";
// decideRoster (static/ui/roster-actions.js): whether a Roster or Shack Now
// activation may inspect or ask JTDX to reply. Run by tests/ui_decisions_test.py.
const test = require("node:test");
const assert = require("node:assert/strict");
require("../../static/ui/roster-actions.js");
const { decideRoster, REPLY_MAX_AGE_S } = globalThis.RRUI;

const T0 = 1_000_000;
const row = (o = {}) => ({ key: "JTDX|1|1500|CQ N9ABC EN52", call: "N9ABC", answer: "cq", band: "20m", mode: "FT8", age: 5, ...o });
const snap = (o = {}) => ({ band: "20m", mode: "FT8", at: T0, conn: 1, ...o });
const target = (o = {}) => ({ key: row().key, call: "N9ABC", conn: 1, ...o });
const go = (o = {}) => decideRoster({ action: "reply", target: target(), row: row(), snap: snap(), now: T0, role: "operator", addonOn: true, ...o });

test("inspect needs only a call, and never replies", () => {
  assert.equal(decideRoster({ action: "inspect", target: { call: "N9ABC" } }).result, "inspect");
  for (const role of ["readonly", "pending", undefined]) {
    assert.equal(decideRoster({ action: "inspect", target: { call: "N9ABC" }, role, addonOn: false }).result, "inspect");
  }
  assert.equal(decideRoster({ action: "inspect", target: {} }).result, "unavailable");
  assert.equal(decideRoster({ action: "inspect", target: null }).result, "unavailable");
});

test("a current CQ or line from an operator or open page: reply", () => {
  assert.equal(go().result, "reply");
  assert.equal(go({ role: "open" }).result, "reply");
  assert.equal(go({ row: row({ answer: "line" }) }).result, "reply");
});

test("role: read-only, pending, unknown are unavailable, with a reason", () => {
  for (const role of ["readonly", "pending", undefined, "x"]) {
    const d = go({ role });
    assert.equal(d.result, "unavailable", String(role));
    assert.ok(d.why.length > 0);
  }
  assert.match(go({ role: "readonly" }).why, /Read-only/);
});

test("the add-on off: unavailable", () => {
  assert.equal(go({ addonOn: false }).result, "unavailable");
});

test("nothing to answer (null answer on a young row): unavailable", () => {
  const d = go({ row: row({ answer: null, age: 1 }) });
  assert.equal(d.result, "unavailable");
  assert.match(d.why, /Nothing fresh from N9ABC/);
});

test("changed, missing or replaced decode: expired", () => {
  assert.equal(go({ row: null }).result, "expired");
  assert.equal(go({ row: row({ key: "other" }) }).result, "expired");              // same call, new key
  assert.equal(go({ row: row({ call: "N9ABD" }) }).result, "expired");
  assert.equal(go({ target: target({ key: "" }) }).result, "expired");
  assert.equal(go({ snap: null }).result, "expired");
  assert.equal(go({ row: row({ band: "40m" }) }).result, "expired");               // changed band
  assert.equal(go({ row: row({ mode: "FT4" }) }).result, "expired");               // changed mode
  assert.equal(go().why, "");
  assert.equal(go({ row: null }).why, "Decode changed. Select it again.");
});

test("connection generation: a reconnect before the next snapshot expires it", () => {
  assert.equal(go({ snap: snap({ conn: null }) }).result, "expired");
  assert.equal(go({ snap: snap({ conn: 2 }) }).result, "expired");
  assert.equal(go({ snap: snap({ conn: 2 }), target: target({ conn: 2 }) }).result, "reply");
});

test("age: the row's age plus time since the snapshot, 60 s at most", () => {
  assert.equal(REPLY_MAX_AGE_S, 60);
  assert.equal(go({ row: row({ age: 59 }) }).result, "reply");
  assert.equal(go({ row: row({ age: 60 }) }).result, "reply");
  assert.equal(go({ row: row({ age: 61 }) }).result, "expired");
  assert.equal(go({ row: row({ age: 50 }), now: T0 + 10_000 }).result, "reply");
  assert.equal(go({ row: row({ age: 50 }), now: T0 + 11_000 }).result, "expired");
  assert.equal(go({ row: row({ age: undefined }) }).result, "expired");             // unknown age is not fresh
  assert.equal(go({ row: row({ age: "x" }) }).result, "expired");
});

test("an unknown action is unavailable, never a reply", () => {
  assert.equal(go({ action: "row" }).result, "unavailable");
  assert.equal(go({ action: undefined }).result, "unavailable");
});

test("negative control: the decision is pure (no I/O handles in, nothing out but the verdict)", () => {
  const d = go();
  assert.deepEqual(Object.keys(d).sort(), ["result", "why"]);
});
