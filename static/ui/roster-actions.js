"use strict";

// Whether a Roster or Shack Now activation may inspect a station or ask JTDX
// to reply to it (2026-12-12, UX build PR 2). Pure: no DOM, no socket; the
// Roster add-on (static/addons/roster.js) gathers the inputs and sends the
// one existing Reply only when this says "reply". The server's checks
// (logsync_roster.Roster.for_reply, the read-only gate) stay authoritative;
// this only keeps the page from offering what it already knows is stale.
//
//   action   "inspect" | "reply"
//   target   what the operator activated: {key, call, conn} as rendered
//   row      the latest snapshot's row with that key, or null
//   snap     {band, mode, at (ms, when it arrived), conn (its socket
//            generation; null once that socket closed)}
//   now      ms
//   role     "open" | "operator" may reply; "pending", "readonly", anything
//            else may not
//   addonOn  the Roster add-on is switched on
//
// -> {result: "inspect" | "reply" | "expired" | "unavailable", why}
(() => {
  const REPLY_MAX_AGE_S = 60;            // logsync_roster.REPLY_MAX_AGE_S
  const CHANGED = "Decode changed. Select it again.";

  function decideRoster({ action, target, row, snap, now, role, addonOn } = {}) {
    const no = (result, why) => ({ result, why });
    if (!target || !target.call) return no("unavailable", "No station selected.");
    if (action === "inspect") return no("inspect", "");
    if (action !== "reply") return no("unavailable", "Not an action here.");
    if (role !== "open" && role !== "operator") {
      return no("unavailable", role === "readonly" ? "Read-only: unlock to operate."
        : "Checking whether this page may operate…");
    }
    if (!addonOn) return no("unavailable", "The Roster is switched off.");
    if (!snap || !target.key || snap.conn == null || snap.conn !== target.conn) return no("expired", CHANGED);
    if (!row || row.key !== target.key || row.call !== target.call) return no("expired", CHANGED);
    if (row.band !== snap.band || row.mode !== snap.mode) return no("expired", CHANGED);
    if (row.answer !== "cq" && row.answer !== "line") return no("unavailable", `Nothing fresh from ${row.call} to answer.`);
    // The row's age when the snapshot came, plus the time since: a row's age
    // is its latest line's, so this never overstates how fresh a CQ is.
    const age = Number(row.age) + Math.max(0, (Number(now) - Number(snap.at)) / 1000);
    if (!Number.isFinite(age) || typeof row.age !== "number" || age > REPLY_MAX_AGE_S) return no("expired", CHANGED);
    return no("reply", "");
  }

  const ns = (globalThis.RRUI ??= {});
  ns.decideRoster = decideRoster;
  ns.REPLY_MAX_AGE_S = REPLY_MAX_AGE_S;
})();
