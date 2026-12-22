"use strict";

// How Operate arranges the radio and its mode's panes for a window
// (2026-12-12, UX build PR 5). Pure: station.js measures and applies; CSS
// keys off the one data-op-layout attribute this decides. Width alone never
// takes Operate away (it went home under 1100 px): every size has a layout.
//
//   width, height  the window (CSS px); usableWidth: the main area's inner
//                  width after its padding and gap
//   panes          pane ids in the mode's order, "radio" first when present
//   selected       the pane picked in the switcher (may be "radio"), or null
//   lastAddon      the add-on last picked, kept while Radio is picked
//
// -> {kind, visible, selected}
//   wide   >= 1500: every pane side by side (unchanged)
//   stack  1100-1499 and >= 900 high: the radio beside the panes, stacked
//   two    the radio and one add-on: usable >= 840 and >= 600 high
//   one    a single pane, the primary working pane by default
(() => {
  const TWO_MIN_USABLE = 840, TWO_MIN_HEIGHT = 600;
  function operateLayout({ width, usableWidth, height, panes, selected = null, lastAddon = null } = {}) {
    const all = Array.isArray(panes) && panes.length ? panes.slice() : ["radio"];
    const hasRadio = all.includes("radio");
    const adds = all.filter((p) => p !== "radio");
    const w = Number(width), h = Number(height), u = Number.isFinite(Number(usableWidth)) ? Number(usableWidth) : w;
    const pickAdd = (p) => (adds.includes(p) ? p : adds[0] ?? null);
    const add = selected && selected !== "radio" ? pickAdd(selected) : pickAdd(lastAddon);
    let kind;
    if (w >= 1500) kind = "wide";
    else if (w >= 1100 && h >= 900) kind = "stack";
    else if (u >= TWO_MIN_USABLE && h >= TWO_MIN_HEIGHT) kind = "two";
    else kind = "one";
    if (kind === "wide" || kind === "stack") return { kind, visible: all, selected: selected === "radio" && hasRadio ? "radio" : add ?? (hasRadio ? "radio" : null) };
    if (kind === "two") {
      // The radio pane hidden (operate-panels.js, 2026-12-22): its column goes to the second add-on.
      const visible = hasRadio ? ["radio", ...(add ? [add] : [])] : adds.slice(0, 2);
      return { kind, visible, selected: selected === "radio" && hasRadio ? "radio" : add ?? "radio" };
    }
    const sel = selected === "radio" && hasRadio ? "radio" : add ?? (hasRadio ? "radio" : null);
    return { kind: "one", visible: sel ? [sel] : [], selected: sel };
  }
  (globalThis.RRUI ??= {}).operateLayout = operateLayout;
})();
