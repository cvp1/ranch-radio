"use strict";

// A phone's bottom bar (2026-12-12, UX build PR 6a): which destinations it
// shows and what More holds. Pure: station.js renderBottom draws it.
//
// The bar had four fixed slots, Shack, Radio, Messages and Mesh, and drew an
// empty, dimmed one for a destination the station doesn't have; Operate was
// only in More. Now it is the destinations the station has, in the order
// Shack, Radio, Operate, Messages, Mesh, at most four of them and More (five
// buttons: more makes each too narrow for a thumb on a 360 px phone). Those
// that don't fit go to More, from the end. A configured service that is
// offline keeps its button, marked offline: it is still somewhere to go.
//
//   view     the route shown ("home", a radio id, "operate/cw", ...)
//   items    every nav item (station.js renderNav: first + items + end):
//            {id, label, group, badge, off, folded}
//   radioId  the focus radio's id, or null with none present
//
// -> {tabs: [{key, label, href, on, off, badge}], more: {items, badge, on}}
//   more.items: every item no visible button opens directly, in nav order
//   more.badge: the unread of what More holds that no visible button
//               already counts (a destination's items are counted once,
//               on its button; an add-on folded into Operate counts on
//               its mode there)
(() => {
  const MAX_TABS = 4;
  const num = (b) => parseInt(b, 10) || 0;
  function bottomNav({ view = "", items = [], radioId = null } = {}) {
    const list = Array.isArray(items) ? items : [];
    const byGroup = (g) => list.filter((it) => it.group === g);
    const pick = (l) => l.find((it) => it.id === view) || l.find((it) => !it.off) || l[0];
    const sum = (l) => l.reduce((n, it) => n + num(it.badge), 0);
    const cands = [{ key: "home", label: "Shack", href: "#/home", on: view === "home", off: false, badge: 0, ids: ["home"] }];
    if (radioId) {
      const radios = byGroup("radios").map((it) => it.id);
      cands.push({ key: "radio", label: "Radio", href: `#/${radioId}`, on: radios.includes(view) || view === radioId,
                   off: false, badge: 0, ids: [radioId] });
    }
    const op = list.filter((it) => it.id === "operate" || it.group === "operate");
    if (op.length) {
      const modes = op.filter((it) => it.id !== "operate");
      cands.push({ key: "operate", label: "Operate", href: "#/operate", on: view === "operate" || view.startsWith("operate/"),
                   off: false, badge: sum(modes), ids: ["operate"], group: "operate" });
    }
    for (const [key, label, g] of [["messages", "Messages", "messaging"], ["mesh", "Mesh", "mesh"]]) {
      const l = byGroup(g);
      if (!l.length) continue;
      const p = pick(l);
      cands.push({ key, label, href: `#/${p.id}`, on: l.some((it) => it.id === view),
                   off: l.every((it) => it.off), badge: sum(l), ids: [p.id], group: g });
    }
    const tabs = cands.slice(0, MAX_TABS);
    const direct = new Set(tabs.flatMap((t) => t.ids));
    const counted = new Set(tabs.map((t) => t.group).filter(Boolean));
    const moreItems = list.filter((it) => !direct.has(it.id));
    const badge = moreItems.reduce((n, it) => {
      if (counted.has(it.group)) return n;                          // on its destination's button
      if (it.folded && counted.has("operate")) return n;            // on its mode's, under Operate
      return n + num(it.badge);
    }, 0);
    return {
      tabs: tabs.map(({ key, label, href, on, off, badge: b }) => ({ key, label, href, on, off, badge: b })),
      more: { items: moreItems, badge, on: !tabs.some((t) => t.on) && view !== "" },
    };
  }
  (globalThis.RRUI ??= {}).bottomNav = bottomNav;
})();
