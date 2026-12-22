"use strict";

// Which panes Operate shows, as the operator ticked them (2026-12-22, after
// Nexus's Panels menu). Pure: station.js keeps the list (this browser's
// storage, one per mode) and applies it.
//
// A list holds the HIDDEN ids: a pane ("radio", an add-on's name) or a part of
// the radio pane ("radio.meters"). Hidden, not shown, is what is stored, so a
// pane added later appears instead of being missing.
//
// STOP TX is on no list and can't be: the rig bar's "STOP TX all HF" is
// outside every pane. The dial, STOP TX and PTT inside the radio pane have no
// id of their own either; they go only with the whole pane.
(() => {
  const PARTS = [["radio.meters", "Meters"], ["radio.scope", "Spectrum"], ["radio.bandmode", "Band and mode buttons"]];
  const list = (v) => (Array.isArray(v) ? [...new Set(v.filter((x) => typeof x === "string"))] : []);

  // The panes on: at least one always (a stored list that would hide them all
  // shows the first). An id that isn't here now (an add-on switched off) is
  // ignored, and kept in the list for when it is back.
  function shownPanes(hidden, panes) {
    const h = list(hidden), on = panes.filter((p) => !h.includes(p));
    return on.length ? on : panes.slice(0, 1);
  }
  const hiddenParts = (hidden) => PARTS.map((p) => p[0]).filter((id) => list(hidden).includes(id));
  // May this one be hidden? Not the last pane on screen.
  function canHide(hidden, id, panes) {
    if (!panes.includes(id)) return PARTS.some((p) => p[0] === id);
    const on = shownPanes(hidden, panes);
    return !(on.length === 1 && on[0] === id);
  }
  // The list after a tick; the same list back when nothing may change.
  function set(hidden, id, show, panes) {
    // From what is on screen, so a list that hid every pane doesn't keep its shown one marked hidden.
    const on = shownPanes(hidden, panes), h = list(hidden).filter((x) => !on.includes(x));
    if (show) return h.includes(id) ? h.filter((x) => x !== id) : hidden;
    if (h.includes(id) || !canHide(hidden, id, panes)) return hidden;
    return [...h, id];
  }
  // How many things the operator has hidden that are here to show.
  const count = (hidden, panes) => panes.length - shownPanes(hidden, panes).length
    + (shownPanes(hidden, panes).includes("radio") ? hiddenParts(hidden).length : 0);
  // The grid for fewer panes than the mode has: each keeps its own share.
  // areas: pane -> its grid area; tracks: area -> its width. null: the sheet's own grid holds.
  function grid(visible, all, areas, tracks, strip) {
    if (!visible.length || visible.length === all.length) return null;
    const a = visible.map((p) => areas[p]);
    return { columns: a.map((x) => `minmax(0, ${tracks[x] || "1fr"})`).join(" "),
             rows: strip ? "auto minmax(0, 1fr)" : "minmax(0, 1fr)",
             areas: (strip ? `"${a.map(() => "strip").join(" ")}" ` : "") + `"${a.join(" ")}"` };
  }
  (globalThis.RRUI ??= {}).operatePanels = { PARTS, shownPanes, hiddenParts, canHide, set, count, grid };
})();
