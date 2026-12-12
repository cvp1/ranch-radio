"use strict";

// Which radio the station acts on and which one is being looked at
// (2026-12-12, UX build PR 4). Pure: no DOM, no storage. station.js reads the
// stored preference ("rr-focus") and the radio list, and asks this.
//
//   radios       [{id, present, shared}] in the station's order
//   preferredId  the operator's choice, or null
//   view         the route's view id ("home", "operate", a radio id, ...)
//
// -> {focusId, viewedId, differs, fallback}
//   focusId   the preferred radio when present; else the one on the shared
//             port; else the first present; null with none present (an
//             offline radio is never a target to act on)
//   viewedId  view, when it names a configured radio; else null
//   differs   a radio is viewed and it is not the focus radio
//   fallback  a preference was set and could not be honoured (it is kept,
//             so the radio comes back when it does)
(() => {
  function radioContext({ radios = [], preferredId = null, view = null } = {}) {
    const list = Array.isArray(radios) ? radios : [];
    const present = list.filter((r) => r && r.present);
    let focusId = null;
    if (preferredId && present.some((r) => r.id === preferredId)) focusId = preferredId;
    else focusId = (present.find((r) => r.shared) || present[0])?.id ?? null;
    const viewedId = view && list.some((r) => r && r.id === view) ? view : null;
    return { focusId, viewedId, differs: !!(viewedId && focusId && viewedId !== focusId),
             fallback: !!preferredId && focusId !== preferredId };
  }
  (globalThis.RRUI ??= {}).radioContext = radioContext;
})();
