"use strict";

// The keyboard shortcuts, on one card (2026-12-22): "?" opens it, and so does
// "Keyboard shortcuts" in the Display menu (theme.js). They existed and were
// written nowhere on the page. A radio's page inside the station opens the
// station's card. While it is open no shortcut acts, Space (PTT) included:
// app.js and station.js ask rrShortcuts.open().
(() => {
  const RADIO = [["Space", "Transmit while held, when armed"], ["L", "Lock or unlock the dial"],
    ["\u2190 \u2192", "Tune one step (with Shift, ten)"], ["[ ]", "Smaller or larger tuning step"]];
  const STATION = [["0", "The Shack"], ["1 \u2013 9", "On the Shack: open that card"], ["A", "Notices"]];
  let dlg = null;
  const outer = () => { try { return window.parent !== window && window.parent.rrShortcuts || null; } catch { return null; } };

  function build() {
    dlg = document.createElement("dialog");
    dlg.className = "keys-card";
    dlg.setAttribute("aria-label", "Keyboard shortcuts");
    const add = (tag, text, to) => { const e = document.createElement(tag); e.textContent = text; to.append(e); return e; };
    add("h2", "Keyboard shortcuts", dlg);
    for (const [title, rows] of [["Radio", RADIO], ...(document.body.classList.contains("station") ? [["Station", STATION]] : [])]) {
      add("h3", title, dlg);
      const dl = document.createElement("dl");
      for (const [k, what] of rows) { add("kbd", k, add("dt", "", dl)); add("dd", what, dl); }
      dlg.append(dl);
    }
    const close = add("button", "Close", dlg);
    close.type = "button";
    close.className = "chip";
    close.onclick = () => dlg.close();
    dlg.addEventListener("click", (e) => { if (e.target === dlg) dlg.close(); });   // the backdrop
    document.body.append(dlg);
  }
  window.rrShortcuts = {
    show() {
      const o = outer();
      if (o) { o.show(); return; }
      if (!dlg) build();
      if (!dlg.open) dlg.showModal();
    },
    open: () => !!dlg?.open,
  };
  // Capture, on window: before the pages' own keys. Text entry keeps "?".
  window.addEventListener("keydown", (e) => {
    if (e.key !== "?" || e.ctrlKey || e.metaKey || e.altKey || e.repeat) return;
    if (e.target instanceof Element && e.target.closest("input, textarea, select, [contenteditable]")) return;
    if (document.body.classList.contains("wall")) return;      // only Exit and STOP TX take input there
    e.preventDefault();
    window.rrShortcuts.show();
  }, true);
})();
