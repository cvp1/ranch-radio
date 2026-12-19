"use strict";

// Companion (#/home/companion, 2026-12-19): the station in a narrow window
// beside another program (Nexus, JTDX) that runs the contact. Which radio the
// station acts on, where new CAT clients land, and (later slices) its live
// readings and where it has been heard. The station's rig bar, STOP TX all HF
// and the bell stay above it, as on every view.
//
// This file only draws. station.js owns the one instance (create()), builds
// the model from what its sockets said, and calls update(model) at most once
// a frame while the view is shown. No socket, no command, no storage here:
// the only controls are links to existing pages and Use, which calls the
// station's own setFocus through model.use (it never sends anything).
//
// Built once (mount), then filled in place with textContent: a routine update
// never replaces a focused button or a canvas. Every href is made from a radio
// id the station listed as present.

const companionView = (() => {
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

    function mount(r) {
      if (root === r && parts) return;
      root = r;
      const $$ = (id) => r.querySelector(`#${id}`);
      const radio = $$("cp-radio"), route = $$("cp-route"), rigs = $$("cp-rigs");
      // The focus radio: its name (a link to its page when present) and the
      // choice the station is keeping while that radio is away.
      const head = el("div", "cp-head cp-section");
      const name = el("a", "cp-name");
      const role = el("span", "cp-role", "Focus");
      head.append(name, role);
      const kept = el("p", "cp-kept");
      kept.hidden = true;
      radio.replaceChildren(head, kept);
      // The two CAT destinations, as separate lines: the fixed port always
      // reaches its radio; the shared one is the station's choice for a NEW
      // client and does not follow focus.
      const rt = el("div", "cp-route cp-section");
      const rtLabel = el("div", "cp-label", "CAT for apps");
      const fixed = el("div", "cp-line");
      fixed.dataset.k = "fixed";
      const shared = el("div", "cp-line");
      shared.dataset.k = "shared";
      const note = el("p", "cp-note", "Changing focus moves no app already connected.");
      rt.append(rtLabel, fixed, shared, note);
      route.replaceChildren(rt);
      const list = el("ul", "cp-rigs-list");
      list.setAttribute("aria-label", "Other radios");
      rigs.replaceChildren(list);
      rigs.hidden = true;
      parts = { name, role, kept, fixed, shared, list, rigs, status: $$("cp-status") };
      last = "";
    }

    // Other radios: a link to look at one, and Use to make it the focus.
    // Looking and choosing stay separate (UX build PR 4's rule).
    function drawRigs(others, use) {
      const sig = JSON.stringify(others.map((o) => [o.id, o.name, o.present, o.reading]));
      if (parts.list.dataset.sig === sig) return;
      const keep = parts.list.contains(document.activeElement) ? document.activeElement.dataset.id : null;
      parts.list.dataset.sig = sig;
      const items = others.map((o) => {
        const li = el("li", `cp-rig${o.present ? "" : " off"}`);
        if (o.present) {
          const a = el("a", "cp-rig-name", o.name);
          a.href = radioHref(o.id);
          a.title = `Open the ${o.name}'s page (focus stays where it is)`;
          li.append(a);
        } else li.append(el("span", "cp-rig-name", o.name));
        li.append(el("span", "cp-rig-reading", o.reading));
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
      });
      parts.list.replaceChildren(...items);
      if (keep) parts.list.querySelector(`[data-id="${CSS.escape(keep)}"]`)?.focus({ preventScroll: true });
    }

    function update(m) {
      if (!parts) return;
      const sig = JSON.stringify(m, (k, v) => (typeof v === "function" ? undefined : v));
      if (sig === last) return;
      last = sig;
      put(parts.status, m.status || "");
      parts.status.hidden = !m.status;
      parts.status.dataset.level = m.statusLevel || "";
      const f = m.focus;
      put(parts.name, f ? f.name : "No HF radio");
      if (f?.present) {
        parts.name.href = radioHref(f.id);
        parts.name.title = `Open the ${f.name}'s page`;
      } else { parts.name.removeAttribute("href"); parts.name.removeAttribute("title"); }
      parts.role.hidden = !f;
      put(parts.kept, m.words.kept);
      parts.kept.hidden = !m.words.kept;
      put(parts.fixed, m.words.fixed);
      put(parts.shared, m.words.shared);
      parts.shared.classList.toggle("different", !!m.route.different);
      parts.shared.classList.toggle("unknown", m.route.shared == null || (m.route.shared > 0 && !m.route.targetId));
      parts.rigs.hidden = !m.others.length;
      drawRigs(m.others, m.use);
    }

    function hide() { last = ""; }

    return { mount, update, hide };
  }
  return { create };
})();
