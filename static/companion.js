"use strict";

// Companion (#/home/companion, 2026-12-19): the station in a narrow window
// beside another program (Nexus, JTDX) that runs the contact. Which radio the
// station acts on and what it is doing now, where new CAT clients land, and
// (a later slice) where the station has been heard. The station's rig bar,
// STOP TX all HF and the bell stay above it, as on every view.
//
// This file only draws. station.js owns the one instance (create()), builds
// the model from what its sockets said, and calls update(model) at most once
// a frame while the view is shown. No socket, no command, no storage here:
// the only controls are links to existing pages and Use, which calls the
// station's own setFocus through model.use (it never sends anything). The
// spectrum's canvas is mission.js's, put in scopeSlot() by station.js.
//
// Built once (mount), then filled in place with textContent: a routine update
// never replaces a focused button or a canvas. Every href is made from a radio
// id the station listed as present. A reading the page does not have now is
// an em dash, never a zero or the last value.

const companionView = (() => {
  const DASH = "—";

  function create() {
    let root = null, parts = null, last = "";

    const el = (tag, cls, text) => {
      const e = document.createElement(tag);
      if (cls) e.className = cls;
      if (text != null) e.textContent = text;
      return e;
    };
    const put = (e, text) => { if (e.textContent !== text) e.textContent = text; };
    const radioHref = (id) => `#/${encodeURIComponent(id)}`;
    const link = (e, href, title) => {
      if (href) { e.href = href; e.title = title || ""; } else { e.removeAttribute("href"); e.removeAttribute("title"); }
    };

    function mount(r) {
      if (root === r && parts) return;
      root = r;
      const $$ = (id) => r.querySelector(`#${id}`);
      // The focus radio: its name, whether it is transmitting as its own
      // socket says, band and mode, the dial, the meter and the page lock.
      const head = el("div", "cp-head cp-section");
      const name = el("a", "cp-name");
      const role = el("span", "cp-role", "Focus");
      const phase = el("span", "cp-phase");
      phase.dataset.k = "phase";
      const bm = el("span", "cp-bm");
      bm.dataset.k = "bandmode";
      head.append(name, role, phase, bm);
      const kept = el("p", "cp-kept");
      kept.hidden = true;
      const why = el("p", "cp-why");
      why.hidden = true;
      const dial = el("a", "cp-dial");
      dial.dataset.k = "dial";
      const main = el("span", "cp-main"), fine = el("span", "cp-fine"), unit = el("span", "cp-unit", "MHz");
      dial.append(main, fine, unit);
      const meter = el("div", "cp-meter");
      const mLabel = el("span", "cp-label cp-m-label"), mBar = el("span", "cp-bar"), mFill = el("i"),
        mText = el("span", "cp-m-text"), lock = el("span", "cp-lock");
      mText.dataset.k = "meter";
      lock.dataset.k = "lock";
      mBar.append(mFill);
      mBar.setAttribute("aria-hidden", "true");
      meter.append(mLabel, mBar, mText, lock);
      const stop = el("p", "cp-stop");
      stop.dataset.k = "stop";
      stop.hidden = true;
      const open = el("a", "cp-open", "Open radio controls");
      open.dataset.k = "open";
      const inst = el("div", "cp-inst cp-section");
      inst.append(dial, meter, why, stop, open);
      $$("cp-radio").replaceChildren(head, kept, inst);
      // The spectrum: mission.js's canvas for the focus radio, or why not.
      const slot = el("div", "cp-scope-slot");
      const note = el("p", "cp-scope-note");
      note.dataset.k = "scope";
      $$("cp-scope").replaceChildren(slot, note);
      // The two CAT destinations, as separate lines: the fixed port always
      // reaches its radio; the shared one is the station's choice for a NEW
      // client and does not follow focus.
      const rt = el("div", "cp-route cp-section");
      const rtLabel = el("div", "cp-label", "CAT for apps");
      const fixed = el("div", "cp-line");
      fixed.dataset.k = "fixed";
      const shared = el("div", "cp-line");
      shared.dataset.k = "shared";
      const rnote = el("p", "cp-note", "Changing focus moves no app already connected.");
      rt.append(rtLabel, fixed, shared, rnote);
      $$("cp-route").replaceChildren(rt);
      const list = el("ul", "cp-rigs-list");
      list.setAttribute("aria-label", "Other radios");
      const rigs = $$("cp-rigs");
      rigs.replaceChildren(list);
      rigs.hidden = true;
      parts = { name, role, phase, bm, kept, why, dial, main, fine, unit, meter, mLabel, mFill, mText, lock, stop, open,
        slot, note, fixed, shared, list, rigs, status: $$("cp-status") };
      last = "";
    }

    // Other radios: a link to look at one, and Use to make it the focus.
    // Looking and choosing stay separate (UX build PR 4's rule).
    function drawRigs(others, use) {
      const sig = JSON.stringify(others.map((o) => [o.id, o.name, o.present]));
      if (parts.list.dataset.sig !== sig) {
        const keep = parts.list.contains(document.activeElement) ? document.activeElement.dataset.id : null;
        parts.list.dataset.sig = sig;
        parts.list.replaceChildren(...others.map((o) => {
          const li = el("li", "cp-rig");
          li.dataset.id = o.id;
          const nm = el(o.present ? "a" : "span", "cp-rig-name", o.name);
          if (o.present) link(nm, radioHref(o.id), `Open the ${o.name}'s page (focus stays where it is)`);
          li.append(nm, el("span", "cp-rig-reading"));
          if (o.present) {
            const b = el("button", "chip chip-mini cp-use", "Use");
            b.type = "button";
            b.dataset.id = o.id;
            b.setAttribute("aria-label", `Use the ${o.name} as the focus radio`);
            b.title = `Make the ${o.name} the focus radio. Nothing is sent to any radio, and no app's port changes`;
            b.onclick = () => use(o.id);
            li.append(b);
          }
          return li;
        }));
        if (keep) parts.list.querySelector(`[data-id="${CSS.escape(keep)}"]`)?.focus({ preventScroll: true });
      }
      for (const o of others) {
        const li = parts.list.querySelector(`li[data-id="${CSS.escape(o.id)}"]`);
        if (!li) continue;
        li.classList.toggle("off", !o.present);
        li.classList.toggle("tx", o.tx);
        put(li.querySelector(".cp-rig-reading"), o.reading);
      }
    }

    function update(m) {
      if (!parts) return;
      const sig = JSON.stringify(m, (k, v) => (typeof v === "function" ? undefined : v));
      if (sig === last) return;
      last = sig;
      put(parts.status, m.status || "");
      parts.status.hidden = !m.status;
      parts.status.dataset.level = m.statusLevel || "";
      const f = m.focus, i = m.inst;
      put(parts.name, f ? f.name : "No HF radio");
      link(parts.name, f?.present ? radioHref(f.id) : null, f ? `Open the ${f.name}'s page` : "");
      parts.role.hidden = !f;
      put(parts.kept, m.words.kept);
      parts.kept.hidden = !m.words.kept;
      // Transmit state: only what this radio's current socket said.
      put(parts.phase, f ? i.phase : "");
      parts.phase.dataset.phase = !f ? "" : i.phase === "ON AIR" ? "tx" : i.phase === "RX" ? "rx" : "unknown";
      put(parts.bm, i.bandMode || "");
      put(parts.main, i.main || DASH);
      put(parts.fine, i.fine || "");
      parts.unit.hidden = !i.main;
      link(parts.dial, f?.present ? radioHref(f.id) : null, f ? `Open the ${f.name}'s page: tuning and its controls` : "");
      parts.dial.setAttribute("aria-label", i.main ? `${i.main}${i.fine} MHz, open the ${f?.name}'s page` : "No frequency");
      put(parts.mLabel, i.tx ? "Power" : "S-meter");
      parts.mFill.style.width = `${Math.max(0, Math.min(100, i.pct || 0)).toFixed(0)}%`;
      parts.meter.classList.toggle("tx", !!i.tx);
      parts.meter.classList.toggle("none", i.level == null);
      put(parts.mText, i.level == null ? DASH : i.level);
      put(parts.lock, f ? (m.locked ? "Page tuning locked" : "Page tuning unlocked") : "");
      put(parts.why, i.why || "");
      parts.why.hidden = !i.why;
      put(parts.stop, m.stop || "");
      parts.stop.hidden = !m.stop;
      parts.stop.dataset.level = m.stopLevel || "";
      link(parts.open, f?.present ? radioHref(f.id) : null, f ? `The ${f.name}'s page: tuning, its controls, and its own STOP TX and Resume` : "");
      parts.open.hidden = !f?.present;
      put(parts.note, m.scope.note);
      parts.note.hidden = !m.scope.note;
      put(parts.fixed, m.words.fixed);
      put(parts.shared, m.words.shared);
      parts.shared.classList.toggle("different", !!m.route.different);
      parts.shared.classList.toggle("unknown", m.route.shared == null || (m.route.shared > 0 && !m.route.targetId));
      parts.rigs.hidden = !m.others.length;
      drawRigs(m.others, m.use);
    }

    function hide() { last = ""; }

    return { mount, update, hide, scopeSlot: () => parts?.slot || null };
  }
  return { create };
})();
