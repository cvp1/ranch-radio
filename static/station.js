"use strict";

// Station page: navigation between the connected HF radios (each its own
// Radio Remote page in a frame, /r/<id>/), Winlink, Mesh and Packet, plus an
// overview with every radio's ports. One WebSocket to station.py carries the
// radio list, Winlink and Mesh. Uses common.js; winlink.js and mesh.js use
// send() from here.

let ws = null, wsBackoff = 500;

function send(m) { if (ws && ws.readyState === 1) ws.send(JSON.stringify(m)); }

const station = (() => {
  let radios = [], sharedPort = 0, packet = { present: false, configured: false };
  let cfg = {}, meshOn = false, meshConnected = false, wlOn = false, wlArmed = false;
  // The station's antennas view (antennas.py view(), 2026-12-16): which antenna
  // each radio's mechanical switch is on, and the model's advice. null: none.
  let antennas = null;
  // What the current station socket's hello said about the shared rigctl
  // port (Companion, 2026-12-19). sharedPort above keeps an old value when a
  // message leaves the field out, and starts at 0, which means "no shared
  // port": neither is proof. synced: this socket's hello is in. port: the
  // value it (or a later radios message on it) gave, undefined when it said
  // nothing (an older station). Both reset when the socket opens or closes.
  const hailed = { synced: false, port: undefined };
  // Mesh is up while any of its nodes is; meshDown names the ones that are not.
  // Every node's status event used to set meshConnected, whichever node sent
  // it: with two nodes, one whose cable was out overnight (2026-11-22) said
  // "not connected" each minute its bridge retried, and the bar and Mission
  // Control showed Mesh down while the other node carried on.
  let meshDown = [];
  function meshLinks() {
    const l = mesh.radioLinks();
    meshConnected = l.up;
    meshDown = l.up ? l.down : [];
  }
  let meshUnread = 0;
  const frames = {};              // radio id -> iframe (kept while the radio is connected)
  const live = {};                // radio id -> {ws, S}: each radio's own state, read only

  const route = () => (location.hash.replace(/^#\/?/, "") || "home");
  const present = () => radios.filter((r) => r.present);
  // The packet hub's name: what the host file calls it, else the UV-PRO (the
  // only packet hub there was before network KISS TNCs).
  const packetName = () => packet.name || "UV-PRO";
  // A peer station's radio (station_peers.py) has no port here: it says whose it is.
  const portsOf = (r) => {
    if (r.remote) return `on ${r.remote}`;
    const sp = r.shared ? (sharedPort ?? 0) : 0;
    return sp > 0 ? `${sp} · ${r.rigctl}` : `${r.rigctl}`;
  };

  // ---------- navigation

  function renderNav() {
    // Grouped (nav.js): the Shack, then Radios, Messaging, Mesh, Tools, then
    // Modules. A service or add-on that is off or not connected leaves the bar
    // (it got crowded): its Shack card stays, and opening it from there
    // works. Its tab stays while it is the open view.
    const view = route();
    const items = present().map((r) => ({ id: r.id, label: r.name, group: "radios", dot: "ok", sub: portsOf(r),
      title: r.remote ? `${r.name}: a radio on the ${r.remote} station, used through it (its transmit limits and STOP TX are its own)`
        : `${r.name}: rigctl ${portsOf(r).replace(" · ", " and ")}${r.shared && (sharedPort ?? 0) > 0 ? ` (${sharedPort ?? 0} is shared: the radio connected longest)` : ""}` }));
    if (wlOn) items.push({ id: "winlink", label: "Winlink", group: "messaging", dot: wlArmed ? "tx" : "",
      title: `Winlink mail over HF (ARDOP), the ${packetName()} (packet) or telnet` });
    if (packet.configured) items.push({ id: "packet", label: "Packet", group: "messaging", dot: packet.present ? "ok" : "off",
      off: !packet.present, title: `${packetName()} packet hub: APRS and the Winlink packet link` });
    if (meshOn) items.push({ id: "mesh", label: "Mesh", short: "Meshtastic", group: "mesh",
      title: meshDown.length ? `Meshtastic: ${meshDown.join(", ")} not connected` : "Meshtastic node",
      dot: !meshConnected ? "off" : meshDown.length ? "warn" : "ok", badge: meshUnread || "", off: !meshConnected });
    // Operate (2026-11-29): one workspace per operating mode. With several,
    // a group: Auto (the front door: the mode the focus radio is in) and each
    // mode, the radio's own marked with a dot. An add-on whose home is one of
    // them (CW, the QSO log, Imaging) is folded out of its drawer: it is in
    // the workspace, and its own page is one click from there (Full page).
    const modes = opModes(), nowMode = opPick(modes), folded = opHomes(modes);
    if (modes.length > 1) {
      items.push({ id: "operate", group: "operate", lead: true, label: `Auto · ${nowMode.label}`,
        title: `Operate: follows the focus radio's mode (now ${nowMode.label}: ${nowMode.title})` });
      for (const M of modes) {
        const t = M.any ? {} : (addons.tab(M.addons[0]) || {});
        // Its add-on's badge, and the small count beside its name (sub), as that add-on's tab had them.
        items.push({ id: `operate/${M.id}`, group: "operate", label: M.label, badge: t.badge || "", sub: t.sub || "",
          dot: t.dot === "tx" || t.dot === "opp" ? t.dot : M.id === nowMode.id ? "ok" : "",
          title: `${M.title}${M.id === nowMode.id ? " (the focus radio is in this mode now)" : ""}` });
      }
    }
    for (const d of addons.list()) {
      items.push({ id: d.name, label: d.label, group: d.group, ...(addons.tab(d.name) || {}), ...(folded.has(d.name) ? { folded: true } : {}) });
    }
    // Companion (2026-12-19): the station's own view, so it is here whatever
    // add-ons there are. Its route has two parts so it never meets a radio's
    // or an add-on's name.
    items.push({ id: COMPANION, label: "Companion", group: "tools",
      title: "Companion: the focus radio and where apps' CAT goes, for a narrow window beside another program" });
    const end = modules.enabled() ? [{ id: "modules", label: "Modules", title: "Every module: what's on, what it needs, add or remove" }] : [];
    const nav = $("#st-nav");
    // Off or disconnected members leave the bar (nav.js tucks them); the Shack
    // and, when there is one, the Modules tab name them. The Shack was named
    // Mission Control until 2026-11-23; the route stays #/home.
    const first = [{ id: "home", label: "Shack", title: "Shack: what is on the air, what needs you, every radio and service (key 0)" }];
    // Operate (PR 2b): only where it can be shown (a radio and a mode's
    // add-ons on; any width since 2026-12-12, PR 5). With one mode it is a plain tab, named
    // for the mode unless it is the first one (FT8: the tab as it always was).
    if (modes.length === 1) {
      first.push({ id: "operate", label: modes[0].any ? LAYOUTS.operate.label : `${LAYOUTS.operate.label} · ${modes[0].label}`,
        title: `Operate: ${modes[0].title}` });
    }
    const tucked = navGroups.render(nav, { view, first, items, end, sub: $("#st-subnav") });
    // Set, not appended: render() skips a redraw that would change nothing, and
    // the tabs it keeps would otherwise collect one note per call.
    const off = tucked.length ? `\nOff or not connected: ${tucked.join(", ")}` : "";
    nav.firstChild.title = first[0].title + (off && `${off} (named on the Shack)`);
    const mods = nav.querySelector('a[href="#/modules"]');
    if (mods) mods.title = end[0].title + off;
    renderBottom(view, [...first, ...items, ...end]);
  }

  // A phone's bottom tab bar (UX plan PR 5b, 2026-11-19), shown at 700 px and
  // under instead of the top nav (station.css). What it holds is
  // static/ui/bottom-nav.js (2026-12-12, UX build PR 6a): the destinations
  // this station has, Shack, Radio (the focus radio), Operate, Messages, Mesh,
  // at most four and More; no empty slot for one it lacks; one that is
  // configured but offline keeps its button, marked so. More is a disclosure
  // (aria-expanded) with everything no button opens and their unread, counted
  // once. Escape closes it and gives the focus back to More. Drawn only when
  // its shape changes: a badge is updated in place, so a count arriving never
  // replaces the button under a thumb. The same items as the top nav; nothing
  // new sends.
  function setMore(open, refocus) {
    const more = $("#st-more"), btn = $("#st-bottom .st-btab-more");
    if (!more) return;
    more.hidden = !open;
    if (btn) {
      btn.setAttribute("aria-expanded", String(open));
      btn.classList.toggle("open", open);
      if (!open && refocus) btn.focus({ preventScroll: true });
    }
  }
  function badgeOn(el, n) {
    let b = el.querySelector(":scope > .st-badge");
    if (!n) { b?.remove(); return; }
    if (!b) { b = document.createElement("b"); b.className = "st-badge"; el.append(b); }
    if (b.textContent !== String(n)) b.textContent = String(n);
  }
  function renderBottom(view, all) {
    const bar = $("#st-bottom"), more = $("#st-more");
    if (!bar || !more) return;
    if (renderBottom.view !== view) { setMore(false, false); renderBottom.view = view; }   // a new route closes More
    const radio = present().length ? (present().find((r) => r.id === focusId()) || present()[0]) : null;
    const M = globalThis.RRUI?.bottomNav
      ? RRUI.bottomNav({ view, items: all, radioId: radio?.id || null })
      : { tabs: [{ key: "home", label: "Shack", href: "#/home", on: view === "home", off: false, badge: 0 }],
          more: { items: all.filter((it) => it.id !== "home"), badge: 0, on: view !== "home" } };
    // The shape (no badges): a change here redraws; a count alone does not.
    const key = JSON.stringify([M.tabs.map(({ badge, ...t }) => t), M.more.on,
      M.more.items.map((it) => [it.id, it.label, !!it.off, view === it.id])]);
    if (renderBottom.key !== key) {
      renderBottom.key = key;
      const open = !more.hidden, had = bar.contains(document.activeElement) ? document.activeElement.dataset.key : null;
      bar.replaceChildren();
      for (const t of M.tabs) {
        const a = document.createElement("a");
        a.className = "st-btab" + (t.on ? " on" : "") + (t.off ? " down" : "");
        a.href = t.href;
        a.dataset.key = t.key;
        a.textContent = t.label;
        if (t.on) a.setAttribute("aria-current", "page");
        if (t.off) { a.title = `${t.label}: offline`; a.setAttribute("aria-label", `${t.label} (offline)`); }
        // The focus can change without a nav redraw: Radio reads it on the click.
        if (t.key === "radio") a.onclick = (e) => { const id = focusId(); if (id) { e.preventDefault(); location.hash = `#/${id}`; } };
        bar.append(a);
      }
      const m = document.createElement("button");
      m.type = "button";
      m.className = "st-btab st-btab-more" + (M.more.on ? " on" : "");
      m.dataset.key = "more";
      m.textContent = "More";
      m.setAttribute("aria-controls", "st-more");
      m.setAttribute("aria-expanded", String(open));
      m.onclick = () => setMore(more.hidden, false);
      bar.append(m);
      more.replaceChildren();
      for (const it of M.more.items) {
        const a = document.createElement("a");
        a.className = "st-mi" + (view === it.id ? " on" : "") + (it.off ? " off" : "");
        a.href = `#/${it.id}`;
        a.textContent = it.label;
        a.dataset.id = it.id;
        if (view === it.id) a.setAttribute("aria-current", "page");
        a.onclick = () => setMore(false, false);
        more.append(a);
      }
      if (!M.more.items.length) {
        const p = document.createElement("p");
        p.className = "st-more-none";
        p.textContent = "Everything is on the bar.";
        more.append(p);
      }
      if (had) bar.querySelector(`[data-key="${CSS.escape(had)}"]`)?.focus({ preventScroll: true });
    }
    for (const t of M.tabs) { const a = bar.querySelector(`[data-key="${CSS.escape(t.key)}"]`); if (a) badgeOn(a, t.badge); }
    const mb = bar.querySelector(".st-btab-more");
    if (mb) {
      badgeOn(mb, M.more.badge);
      mb.setAttribute("aria-label", M.more.badge ? `More, ${M.more.badge} unread` : "More");
    }
    for (const it of M.more.items) {
      const a = more.querySelector(`[data-id="${CSS.escape(it.id)}"]`);
      if (a) badgeOn(a, parseInt(it.badge, 10) || 0);
    }
  }

  // ---------- views

  function show() {
    let r = route();
    const radio = radios.find((x) => x.id === r);
    if (radio && !radio.present) { location.hash = "#/home"; return; }
    // A layout that can't be shown now (no radio, its add-ons
    // off) sends the route home, as a radio that is gone does.
    // The wall (PR 5a) is a layout with no radio pane: always showable.
    // A mode that can't be shown (its add-on went off) falls back to Operate
    // itself, which picks one that can; no mode at all goes home.
    const op = opRoute(r);
    const plan = op ? layoutPlan(r) : r === "wall" ? wallPlan() : null;
    if (op && !plan) { location.hash = op.mode && layoutPlan("operate") ? "#/operate" : "#/home"; return; }
    // With one mode there is one Operate tab and no group: its route is #/operate.
    if (op?.mode && opModes().length === 1) { location.hash = "#/operate"; return; }
    const addon = addons.list().find((d) => d.name === r);
    if ((r === "winlink" && !wlOn) || (r === "mesh" && !meshOn) || (r === "packet" && !packet.configured)
        || (r === "modules" && !modules.enabled())) r = "home";
    if (!radio && !addon && !plan && !["home", "winlink", "mesh", "packet", "modules", COMPANION].includes(r)) r = "home";
    for (const v of document.querySelectorAll(".st-view")) v.hidden = true;
    applyLayout(plan);
    wall.show(r === "wall");
    if (r === "wall") {
      for (const [, v] of plan.views) v.hidden = false;
      document.title = `Wall · ${cfg.name || "Station"}`;
    } else if (plan) {
      for (const [, v] of plan.views) v.hidden = false;
      frame(plan.radio);
      for (const [id, f] of Object.entries(frames)) f.hidden = id !== plan.radio.id;
      operateStrip();
      if (plan.mode) applyOpLayout(plan);
      document.title = `${LAYOUTS.operate.label} · ${plan.label} · ${cfg.name || "Station"}`;
    } else if (radio) {
      $("#view-radio").hidden = false;
      frame(radio);
      for (const [id, f] of Object.entries(frames)) f.hidden = id !== radio.id;
      document.title = `${radio.name} · ${cfg.name || "Station"}`;
    } else if (r === "packet") {
      $("#view-packet").hidden = false;
      if (!$("#view-packet iframe") && packet.present) {
        $("#view-packet").innerHTML = "";
        const f = document.createElement("iframe");
        // A fresh address each time: a browser that cached the hub's page
        // (it sent no Cache-Control before 2026-10-19) must fetch it again.
        f.src = `packet/?t=${Date.now()}`;
        f.title = "UV-PRO packet hub";
        $("#view-packet").append(f);
      }
      if (!packet.present) $("#view-packet").innerHTML = `<div class="st-empty">The UV-PRO packet hub is not running.</div>`;
      document.title = `Packet · ${cfg.name || "Station"}`;
    } else if (addon) {
      $(`#view-addon-${r}`).hidden = false;
      document.title = `${addon.label} · ${cfg.name || "Station"}`;
    } else if (r === COMPANION) {
      $("#view-companion").hidden = false;
      cpView.mount($("#view-companion"));
      document.title = `Companion · ${cfg.name || "Station"}`;
    } else {
      $(`#view-${r}`).hidden = false;
      if (r === "mesh") { meshUnread = 0; }
      if (r === "modules") modules.shown();
      document.title = `${r === "home" ? "Shack" : r[0].toUpperCase() + r.slice(1)} · ${cfg.name || "Station"}`;
    }
    titleBase = document.title;           // the bell's count goes in front of it (attention, 2026-11-29)
    attn.sig = "";
    drawAttention();
    if (r !== "wall") prepareFocus();     // the wall builds no frame; leaving it builds the focus one (PR 1c)
    hostFrames();
    barInert();
    renderNav();
    renderBar();
    if (r === "home") renderCards();
    if (r !== COMPANION) { cpView.hide(); companionMountScope(null); }
    refreshWlCounts();                    // unread mail is the bell's on every view (at most once a minute)
  }

  function frame(r) {
    if (frames[r.id]) return frames[r.id];
    const f = document.createElement("iframe");
    f.src = `r/${encodeURIComponent(r.id)}/${token ? `?token=${encodeURIComponent(token)}` : ""}`;
    f.title = `${r.name}: Ranch Radio`;
    f.allow = "microphone; autoplay";
    f.hidden = route() !== r.id;          // a prepared frame (PR 1c) waits hidden
    f.addEventListener("load", () => { delete listenWant[r.id]; hostFrames(); renderBar(); });
    $("#view-radio").append(f);
    frames[r.id] = f;
    return f;
  }

  function dropGoneFrames() {
    for (const [id, f] of Object.entries(frames)) {
      if (!radios.some((r) => r.id === id && r.present)) {
        f.remove(); delete frames[id]; delete listening[id]; delete listenWant[id];
      }
    }
  }

  // ---------- layouts: several views at once (UX plan PR 2b, 2026-11-19)
  //
  // A layout route shows several views side by side without moving any of
  // them: re-parenting an iframe reloads it (moveBefore() is not assumed),
  // dropping the radio page's audio and state. show() un-hides each member's
  // .st-view and marks it data-pane; station.css places them (.st-main.lay).
  // Leaving takes both off and tells each add-on member layout({pane: false}).
  // The radio pane is the focus radio's frame, told setHost({pane: true}).
  // A member that is missing (an add-on off or broken) gives its track to
  // the others; the layout is resolved again on a resize, an add-on going on
  // or off, a radio lost and a focus change. Without a radio and one of its
  // add-ons there is no layout and its route goes home; a narrow window has
  // one (applyOpLayout, PR 5).
  //
  // One visible view is still assumed in two places whose views are not
  // members here: Mesh's unread count (show() clears it on route() ===
  // "mesh"; the mesh event counts while route() !== "mesh") and Modules'
  // visible() / shown(). Make both layout-aware before either view joins one.
  const LAYOUTS = {
    operate: { label: "Operate" },
  };
  // Operate's modes (2026-11-29): every operating mode is the same three
  // things, a radio, that mode's own panel and what tells you who is there,
  // and each used to be a tab in a different drawer (CW under Tools, the QSO
  // log under Radios), one visible at a time. A mode is the focus radio's
  // pane beside up to two add-on panes, in this order. `any`: shown when any
  // of its add-ons is on (FT8, as Operate always was); the others need their
  // first add-on, which is the mode's own panel and whose home this is
  // (opHomes). Routes: #/operate follows the radio (opPick), #/operate/<id>
  // stays on that mode. Layout only: a mode never retunes or keys anything,
  // and each pane is the add-on's own view with its own gates.
  const MODES = [
    { id: "digital", label: "FT8", addons: ["roster", "map"], any: true,
      title: "FT8 and the other JTDX modes: the radio, who JTDX hears and the map" },
    { id: "cw", label: "CW", addons: ["cw", "qso"],
      title: "CW: the radio, the decoder and keyer, and the log entry" },
    { id: "phone", label: "Phone", addons: ["qso", "map"],
      title: "Phone (SSB, AM, FM): the radio, the log entry and the map" },
    { id: "images", label: "Images", addons: ["imaging"],
      title: "SSTV and weather fax: the radio beside the pictures" },
  ];
  let laid = null;                // the layout on screen: {name, sig, radio (its id), addons}
  let opNow = "";                 // the mode the focus radio was last seen in (opFollow)

  const addonUp = (n) => addons.list().some((d) => d.name === n && d.on && !d.error)
    && !!document.getElementById(`view-addon-${n}`);

  // The modes that can be shown now, each with the panes it would have: none
  // without a present focus radio. Not the window's width (2026-12-12, UX
  // build PR 5: under 1100 px Operate went home): every size has a layout
  // (opLayout), so width alone never changes where you are.
  function opModes() {
    if (!present().some((x) => x.id === focusId())) return [];
    return MODES.map((M) => ({ ...M, panes: M.addons.filter(addonUp) }))
      .filter((M) => (M.any ? M.panes.length > 0 : M.panes[0] === M.addons[0]));
  }

  // The mode the focus radio is in now. CW is CW. A data mode is FT8, and so
  // is plain sideband sitting on the dial JTDX reports (a radio with no data
  // setting runs FT8 in USB); any other voice mode is Phone. Not known: FT8,
  // the first. Images is never guessed: SSTV is USB like any phone contact.
  function radioMode() {
    const S = live[focusId()]?.S || {}, m = String(S.mode || "");
    if (/^CW/.test(m)) return "cw";
    if (S.data || /^(RTTY|PSK|PKT|DATA|DIG)/.test(m)) return "digital";
    if (/^(USB|LSB|AM|FM)/.test(m)) {
      const dial = addons.data("roster")?.roster?.dial;
      return Number.isFinite(dial) && Math.abs(dial - (S.freq || 0)) <= 1000 ? "digital" : "phone";
    }
    return "digital";
  }
  // Of `modes`, the one #/operate shows: the radio's own, else the first.
  const opPick = (modes) => modes.find((M) => M.id === radioMode()) || modes[0] || null;
  // The add-ons whose home is a workspace that can be shown now.
  const opHomes = (modes) => new Set(modes.filter((M) => !M.any).map((M) => M.addons[0]));
  // Where an add-on's card goes: its workspace when there is one now.
  function homeOf(name) {
    const M = opModes().find((x) => !x.any && x.addons[0] === name);
    return M ? `operate/${M.id}` : name;
  }

  // {mode} for an Operate route ("operate": mode null, the radio's own;
  // "operate/cw": that one), else null.
  function opRoute(r) {
    if (r === "operate") return { mode: null };
    return r.startsWith("operate/") ? { mode: r.slice(8) } : null;
  }

  // What Operate route `r` would show now, or null when it can't be shown.
  function layoutPlan(r) {
    const op = opRoute(r);
    if (!op) return null;
    const modes = opModes();
    const M = op.mode ? modes.find((x) => x.id === op.mode) : opPick(modes);
    if (!M) return null;
    const radio = present().find((x) => x.id === focusId());
    return { name: "operate", mode: M.id, label: M.label, auto: !op.mode, radio, addons: M.panes,
      missing: M.addons.filter((n) => !M.panes.includes(n)),
      views: [["strip", $("#view-operate")], ["radio", $("#view-radio")],
        ...M.panes.map((n) => [n, document.getElementById(`view-addon-${n}`)])],
      sig: `operate|${M.id}|${radio.id}|${M.panes.join(",")}` };
  }

  // The focus radio changed mode (or the dial JTDX reports moved): the bar's
  // Auto and the dots follow, and so does #/operate itself. A mode's own
  // route stays where the operator put it.
  function opFollow() {
    opOther();
    const now = radioMode();
    if (now === opNow) return;
    opNow = now;
    renderNav();
    if (route() === "operate") relayout();
  }

  // The view picked and the radio disagree (2026-12-22: Phone open while the
  // radio ran FT8, and nothing said so): say what the radio is on, with the
  // way there. Never in Auto, which follows; not for Images, whose SSTV looks
  // like Phone; not before the radio's mode is known.
  function opOther() {
    const btn = $("#op-other"), p = opPlan;
    const modes = p && !p.auto && live[focusId()]?.S?.mode ? opModes() : [];
    const M = modes.find((x) => x.id === radioMode());
    const show = !!M && M.id !== p.mode && p.mode !== "images";
    if (!show && btn === document.activeElement) $("#op-panels").focus({ preventScroll: true });
    btn.hidden = !show;
    if (!show) return;
    const text = `Radio is on ${M.label} \u00b7 Switch view`;
    if (btn.textContent !== text) btn.textContent = text;
    btn.onclick = () => { location.hash = `#/operate/${M.id}`; };
  }

  function applyLayout(plan) {
    const main = $(".st-main"), was = laid;
    for (const v of main.querySelectorAll(":scope > .st-view[data-pane]")) { delete v.dataset.pane; delete v.dataset.slot; }
    delete main.dataset.opLayout;   // applyOpLayout sets it again for a mode (PR 5)
    $("#op-switch").hidden = true;
    $("#op-tools").hidden = true;
    opMenu(false);
    opGrid(null);
    opPlan = null;
    for (const c of [...main.classList]) if (c === "lay" || c === "has-strip" || /^(lay|no|op|panes)-/.test(c)) main.classList.remove(c);
    laid = plan ? { name: plan.name, sig: plan.sig, radio: plan.radio?.id || null, addons: plan.addons } : null;
    for (const n of was?.addons || []) if (!laid?.addons.includes(n)) addons.layout(n, { pane: false });
    if (!plan) return;
    main.classList.add("lay", `lay-${plan.name}`, ...plan.missing.map((n) => `no-${n}`));
    // A mode's panes are placed by slot (station.css: s1, s2), in its order.
    if (plan.mode) main.classList.add(`op-${plan.mode}`, `panes-${plan.addons.length}`);
    for (const [pane, v] of plan.views) v.dataset.pane = pane;
    plan.addons.forEach((n, i) => {
      const v = document.getElementById(`view-addon-${n}`);
      if (plan.mode) { v.dataset.slot = String(i + 1); fullPageLink(v, n); }
      addons.layout(n, { pane: true, ...(plan.opts || {}) });
    });
  }

  // ---------- Operate at every width (2026-12-12, UX build PR 5)
  //
  // static/ui/operate-layout.js decides, from the window and the mode's
  // panes, one data-op-layout on .st-main that station.css keys off: wide
  // (1500 px+), stack (1100-1499 and 900 px tall), two (the radio and one
  // pane) or one (a single pane). It replaces the media queries that did this
  // and the per-pane tabs in each add-on's head: one switcher, the station's,
  // above the panes, always with Radio. Applied on every queued resize, even
  // when the layout's signature is the same. A hidden pane is hidden (out of
  // the tab order and the accessibility tree), never moved: the radio's frame
  // stays the same document. Before the radio pane hides, focus inside its
  // frame moves to the switcher, which blurs the frame (its blur releases
  // PTT). The choice is kept per mode: the add-on in "operate.tab.<mode>" as
  // before, Radio for this visit. Layout only: nothing here sends anything.
  let opPlan = null;              // the Operate plan on screen
  const opSel = {}, opLast = {};  // mode -> the pane picked (may be "radio") / the add-on picked, this visit
  function opLayout(plan) {
    const main = $(".st-main"), panes = opPanes(plan);
    const kept = store.get(`operate.tab.${plan.mode}`, "") || null;
    const args = { width: innerWidth, height: innerHeight, usableWidth: main.clientWidth - 34, panes,
                   selected: opSel[plan.mode] || kept, lastAddon: opLast[plan.mode] || kept };
    const fn = globalThis.RRUI?.operateLayout;
    return fn ? fn(args) : { kind: "wide", visible: panes, selected: plan.addons[0] || "radio" };
  }
  // Beside the mode tabs; where there are none (one mode) and the window is
  // wide, in the header, so the panes don't lose a row to one button.
  function placeTools(kind) {
    const tools = $("#op-tools"), bell = $("#st-bell");
    const top = $("#st-subnav").hidden && (kind === "wide" || kind === "stack");
    const home = top ? bell.parentElement : $("#st-subnav").parentElement;
    if (tools.parentElement === home) return;
    home.insertBefore(tools, top ? bell : null);
  }

  function applyOpLayout(plan) {
    const main = $(".st-main");
    opPlan = plan;
    const L = opLayout(plan), was = main.dataset.opLayout;
    const sw = $("#op-switch"), strip = $("#op-bands"), viewOp = $("#view-operate");
    placeTools(L.kind);
    $("#op-tools").hidden = false;                // shown before anything in it takes the focus
    renderSwitch(plan, L, L.kind === "two" || L.kind === "one");
    viewOp.hidden = strip.hidden;
    main.classList.toggle("has-strip", !viewOp.hidden);
    const radioV = $("#view-radio");
    const hideRadio = !L.visible.includes("radio");
    if (hideRadio && !radioV.hidden && radioV.contains(document.activeElement)) {
      ((!sw.hidden && sw.querySelector('[data-sw="radio"]')) || $("#op-panels")).focus({ preventScroll: true });
    }
    main.dataset.opLayout = L.kind;
    radioV.hidden = hideRadio;
    for (const n of plan.addons) {
      const v = document.getElementById(`view-addon-${n}`);
      if (!v) continue;
      const vis = L.visible.includes(n), before = !v.hidden;
      v.hidden = !vis;
      if (vis && (!before || was !== L.kind)) addons.layout(n, { pane: true, ...(plan.opts || {}) });   // sized again
      const x = v.querySelector(".op-hide");
      if (x) x.hidden = !RRUI.operatePanels.canHide(opHidden(plan.mode), n, ["radio", ...plan.addons]);
    }
    opGrid(plan, L);
    renderPanels(plan);
    opOther();
    operateStrip();               // folded or not depends on the arrangement
    hostFrames();
  }

  // ---------- Panels: what Operate shows (2026-12-22, after Nexus's menu)
  //
  // A tick per pane and per part of the radio pane, an ✕ on each pane, Undo
  // and Reset; kept per mode in this browser ("operate.hidden.<mode>"). What
  // may be hidden is static/ui/operate-panels.js: never the last pane, and no
  // control that stops a transmission outside the panes (the rig bar's STOP
  // TX all HF) can be named there. Hiding the radio pane is the same act as a
  // narrow window hiding it (above): the frame stays, its blur releases PTT.
  // Layout only: nothing here sends anything.
  const opUndo = {};              // mode -> the lists before each change, this visit
  const opHidden = (mode) => store.get(`operate.hidden.${mode}`, []);
  const opPanes = (plan) => RRUI.operatePanels.shownPanes(opHidden(plan.mode), ["radio", ...plan.addons]);
  const paneLabel = (n) => (n === "radio" ? "Radio" : addons.list().find((d) => d.name === n)?.label || n);
  function opSave(mode, next, undo = true) {
    const was = opHidden(mode);
    if (JSON.stringify(was) === JSON.stringify(next)) return;
    if (undo) opUndo[mode] = [...(opUndo[mode] || []), was].slice(-20);
    store.set(`operate.hidden.${mode}`, next);
    if (opPlan) applyOpLayout(opPlan);
  }
  function opShow(id, show) {
    const p = opPlan;
    if (p) opSave(p.mode, RRUI.operatePanels.set(opHidden(p.mode), id, show, ["radio", ...p.addons]));
  }
  // An ✕ took its pane, and the focus with it: Panels is where it comes back from.
  function opHide(id) { opShow(id, false); $("#op-panels").focus({ preventScroll: true }); }

  function opGrid(plan, L) {
    const main = $(".st-main"), all = plan ? ["radio", ...plan.addons] : [];
    const areas = Object.fromEntries(all.map((p, i) => [p, i ? `s${i}` : "radio"]));
    const cs = getComputedStyle(main), tracks = {};
    for (const a of ["radio", "s1", "s2"]) tracks[a] = cs.getPropertyValue(`--${a}`).trim();
    // One pane, or two with the radio among them, on a small window: the sheet's own grid is right.
    const custom = plan && opPanes(plan).length < all.length && L.kind !== "one" && !(L.kind === "two" && L.visible.includes("radio") && L.visible.length === 2);
    const g = custom ? RRUI.operatePanels.grid(L.visible, all, areas, tracks, main.classList.contains("has-strip")) : null;
    main.classList.toggle("op-custom", !!g);
    main.style.gridTemplateColumns = g?.columns || "";
    main.style.gridTemplateRows = g?.rows || "";
    main.style.gridTemplateAreas = g?.areas || "";
  }

  function opMenu(open, refocus) {
    const m = $("#op-menu"), btn = $("#op-panels");
    if (m.hidden === !open) return;
    m.hidden = !open;
    btn.setAttribute("aria-expanded", String(open));
    if (open && opPlan) { renderPanels(opPlan); m.querySelector("input")?.focus({ preventScroll: true }); }
    if (!open && refocus) btn.focus({ preventScroll: true });
  }
  function renderPanels(plan) {
    const P = RRUI.operatePanels, all = ["radio", ...plan.addons], h = opHidden(plan.mode), on = opPanes(plan);
    const n = P.count(h, all), btn = $("#op-panels"), m = $("#op-menu");
    const text = n ? `Panels · ${n} hidden` : "Panels";
    if (btn.textContent !== text) btn.textContent = text;
    btn.classList.toggle("has", n > 0);
    if (m.hidden) return;
    // The radio pane's parts: only when its page can hide them (an older page can't).
    const parts = on.includes("radio") && api(plan.radio?.id)?.parts ? P.PARTS : [];
    const had = m.contains(document.activeElement) ? document.activeElement.dataset.k : null;
    const row = (id, label, shown, sub) => {
      const l = document.createElement("label"), i = document.createElement("input");
      l.className = sub ? "op-mi op-sub" : "op-mi";
      i.type = "checkbox";
      i.checked = shown;
      i.dataset.k = id;
      i.disabled = shown && !P.canHide(h, id, all);
      if (i.disabled) l.title = "The last pane stays";
      i.onchange = () => opShow(id, i.checked);
      l.append(i, label);
      return l;
    };
    const act = (k, label, off, fn) => {
      const b = document.createElement("button");
      b.type = "button";
      b.className = "chip chip-mini";
      b.dataset.k = k;
      b.textContent = label;
      b.disabled = off;
      b.onclick = fn;
      return b;
    };
    const head = document.createElement("div"), foot = document.createElement("div");
    head.className = "op-mh";
    head.textContent = `${plan.label} shows`;
    foot.className = "op-mf";
    const past = opUndo[plan.mode] || [];
    foot.append(act("undo", "Undo", !past.length, () => { opUndo[plan.mode] = past.slice(0, -1); opSave(plan.mode, past[past.length - 1], false); }),
      act("reset", "Reset", !h.length, () => opSave(plan.mode, [])));
    m.replaceChildren(head, ...all.flatMap((id) => [row(id, paneLabel(id), on.includes(id)),
      ...(id === "radio" ? parts.map(([k, t]) => row(k, t, !h.includes(k), true)) : [])]), foot);
    if (had) (m.querySelector(`[data-k="${CSS.escape(had)}"]:not(:disabled)`) || m.querySelector("input:not(:disabled)"))?.focus({ preventScroll: true });
  }
  function renderSwitch(plan, L, on) {
    const sw = $("#op-switch");
    const ids = opPanes(plan), label = paneLabel;
    on = on && ids.length > 1;
    sw.hidden = !on;
    if (!on) return;
    const sig = `${plan.mode}|${ids.join(",")}|${plan.radio?.id}`;
    if (sw.dataset.sig !== sig) {
      sw.dataset.sig = sig;
      sw.replaceChildren(...ids.map((id) => {
        const b = document.createElement("button");
        b.type = "button";
        b.className = "op-sw";
        b.dataset.sw = id;          // not data-pane: that marks a layout's member views
        b.textContent = label(id);
        if (id === "radio") b.setAttribute("aria-label", `Radio: the ${plan.radio?.name || "focus radio"}`);
        b.onclick = () => {
          const p = opPlan;
          if (!p) return;
          opSel[p.mode] = id;
          if (id !== "radio") {
            opLast[p.mode] = id;
            try { store.set(`operate.tab.${p.mode}`, id); } catch { /* storage off: this visit only */ }
          }
          applyOpLayout(p);
          sw.querySelector(`[data-sw="${CSS.escape(id)}"]`)?.focus({ preventScroll: true });
        };
        return b;
      }));
    }
    for (const b of sw.querySelectorAll(".op-sw")) {
      const vis = L.visible.includes(b.dataset.sw);
      b.setAttribute("aria-pressed", String(vis));
      b.title = vis ? `${label(b.dataset.sw)} is shown` : `Show ${label(b.dataset.sw)}`;
    }
  }

  // In a pane an add-on is narrower than on its own page: a link in its head
  // goes there (station.css shows it only in a layout). Made once per panel.
  function fullPageLink(v, name) {
    const head = v.querySelector(".addon-head");
    if (!head || head.querySelector(".addon-full")) return;
    const a = document.createElement("a");
    a.className = "chip chip-mini addon-full";
    a.href = `#/${encodeURIComponent(name)}`;
    a.textContent = "Full page";
    a.title = "Open this on its own page, at full width";
    // Its own place in the head (PR 6c): Switch off moved into Settings.
    const x = document.createElement("button");
    x.type = "button";
    x.className = "chip chip-mini op-hide";
    x.textContent = "✕";
    x.title = `Hide ${paneLabel(name)} here (Panels brings it back)`;
    x.setAttribute("aria-label", `Hide ${paneLabel(name)}`);
    x.onclick = () => opHide(name);
    (head.querySelector(".addon-links") || head).append(a, x);
  }

  // The wall (UX plan PR 5a, 2026-11-19): the Map, when it is on, beside the
  // wall's own view; no radio pane, ever (the radio page binds Space to PTT
  // and the arrows to tuning). wall: true turns the Map's night side on for
  // the visit without writing its layers.
  function wallPlan() {
    const map = addons.list().some((d) => d.name === "map" && d.on && !d.error) && document.getElementById("view-addon-map");
    return { name: "wall", radio: null, addons: map ? ["map"] : [], missing: map ? [] : ["map"], opts: { wall: true },
      views: [["wall", $("#view-wall")], ...(map ? [["map", map]] : [])], sig: `wall|${map ? "map" : ""}` };
  }

  // On a layout route: show() again when what it would show has changed.
  function relayout() {
    const r = route();
    if (!opRoute(r) && r !== "wall") return;
    const plan = r === "wall" ? wallPlan() : layoutPlan(r);
    if (!plan || plan.sig !== laid?.sig) show();
    else if (plan.mode) applyOpLayout(plan);     // the same panes, maybe a new arrangement (a resize)
  }

  // The one-row strip's decoding chip, wholly in view, once the row is laid
  // out (hidden, it measures zero). Kept there on every redraw
  // and resize until the operator scrolls the row: from then on where they
  // left it wins, until the band changes.
  let keepRO = null;
  function keepDecodingInView(el) {
    const row = el.querySelector(".bs-cells"), cur = el.querySelector(".bs-decoding");
    if (!row || row.clientWidth === 0) return;
    const band = cur?.dataset.band || "";
    const ours = el.dataset.autoLeft !== undefined && Number(el.dataset.autoLeft) === Math.round(row.scrollLeft);
    if (el.dataset.keptBand !== band || ours) {
      if (cur && row.scrollWidth > row.clientWidth) {
        const a = cur.getBoundingClientRect(), b = row.getBoundingClientRect();
        // To the chip's start: a phone's row snaps to cell starts (station.css),
        // so a scroll of a few px to clear the right edge snaps straight back.
        if (a.left < b.left || a.right > b.right) row.scrollLeft += a.left - b.left;
      }
      el.dataset.autoLeft = Math.round(row.scrollLeft);   // still ours until the operator scrolls
    } else delete el.dataset.autoLeft;
    el.dataset.keptBand = band;
  }

  // Operate's band strip (PR 3a's): the focus radio's bands, beside FT8
  // only (2026-11-30). It counts FT8 decodes and FT8 needs: over the CW,
  // Phone and Images panes it was about another mode, and it took the height
  // they needed. One row (bandStrip's slim form); a band's name tunes the
  // focus radio there through tuneFocus, as the Shack's strip did (PR 4c)
  // until it left the Shack. has-strip: station.css gives the strip its row
  // only then, so a view without it has no empty row and gap.
  function operateStrip() {
    if (!laid?.radio) return;     // the wall has no radio pane and its own strip
    const el = $("#op-bands"), r = laid.radio;
    if (/^operate\|digital\|/.test(laid.sig || "")) {
      // One pane wide (a phone), the chips are one row the operator swipes
      // (station.css, slice 05): keep where they left it across a redraw, and
      // bring the band being decoded into view only when that band changes.
      const was = el.querySelector(".bs-cells")?.scrollLeft || 0;
      bandStrip.render(el, { slim: true, range: live[r]?.cfg?.caps?.freq || null,
        radio: radios.find((x) => x.id === r)?.name || "", autoTune: !!live[r]?.cfg?.auto_tune,
        tune: (band) => tuneFocus({ band }) });
      const row = el.querySelector(".bs-cells");
      if (row) row.scrollLeft = was;
      keepDecodingInView(el);
      // The row narrows with the window and the chip widens as its decodes
      // fill in, neither through a redraw here: look again when either does.
      if (window.ResizeObserver) {
        keepRO ||= new ResizeObserver(() => keepDecodingInView(el));
        keepRO.disconnect();
        for (const x of [el, row, el.querySelector(".bs-decoding")]) if (x) keepRO.observe(x);
      }
      // A laptop's short screen (2026-12-22): one chip in the row above, the
      // band being decoded and who you need on it; it opens the whole strip,
      // and stays as left. A strip saying something is unknown says so on the
      // chip: folded must not read as "nothing to say".
      const chip = $("#op-bandchip"), two = $(".st-main").dataset.opLayout === "two" && !el.hidden;
      const open = !two || store.get("operate.bands.open", false) === true;
      chip.hidden = !two;
      if (two) {
        const N = bandStrip.needs(), odd = [...el.querySelectorAll(".bs-notes > span")].map((x) => x.textContent);
        chip.textContent = `${N ? `${N.band} · ${N.short}` : "Bands"}${odd.length ? " · ?" : ""}`;
        chip.title = [N?.title, ...odd, open ? "Click to fold the band strip" : "Click for every band"].filter(Boolean).join("\n");
        chip.dataset.state = N?.state || "none";
        chip.setAttribute("aria-expanded", String(open));
      }
      if (!open) el.hidden = true;
    } else { el.hidden = true; $("#op-bandchip").hidden = true; }
    const was = $(".st-main").classList.contains("has-strip");
    $("#view-operate").hidden = el.hidden;
    $(".st-main").classList.toggle("has-strip", !el.hidden);
    if (was === el.hidden && opPlan) opGrid(opPlan, opLayout(opPlan));
  }

  // ---------- Listen in the rig bar (UX plan PR 1c, 2026-11-19)
  //
  // The focus radio's page is loaded early, hidden (other radios' on first
  // view), so the bar's speaker can start its receive audio from any view.
  // The bar calls the frame's window.rrFrame (static/app.js) directly and
  // synchronously inside the click: a parent click activates a same-origin
  // frame, and a direct call keeps the AudioContext inside that gesture.
  // Receive only: rrFrame.listen sends the radio server nothing, so it never
  // keys, retunes, or takes PTT or a Winlink session (server.py compares
  // socket identity, and the frame's socket asks for neither).
  const listening = {};           // radio id -> the frame's last report (onchange)
  const listenWant = {};          // radio id -> the state last asked for, while a call is out
  const onFrame = {};             // radio id -> the onchange this page gave its rrFrame

  function api(id) {
    try {
      const a = frames[id]?.contentWindow?.rrFrame;
      return a && a.v === 1 ? a : null;
    } catch { return null; }      // not same-origin (never, behind the station): no Listen
  }
  // Loaded, with no rrFrame: a radio page from before PR 1c. No Listen for it.
  function oldPage(id) {
    const f = frames[id];
    try { return !!f && f.contentDocument?.readyState === "complete" && !api(id); } catch { return true; }
  }

  // The focus radio's frame, made early and hidden; tell every frame whether
  // it is on screen (a hidden one drops its spectrum socket and loops).
  function prepareFocus() {
    if (route() === "wall") return;           // no radio frame on the wall (PR 5a)
    const r = present().find((x) => x.id === focusId());
    if (r) frame(r);
  }
  function hostFrames() {
    const view = route(), shownView = !$("#view-radio").hidden;
    const paneId = laid?.radio || null;       // in a layout: the radio pane's frame (PR 2b)
    for (const id of Object.keys(frames)) {
      const a = api(id);
      if (!a) continue;
      if (a.onchange !== onFrame[id]) {
        onFrame[id] = (st) => { listening[id] = !!st?.listening; renderBar(); };
        a.onchange = onFrame[id];
        listening[id] = a.listening();
      }
      // shown: the radio pane actually on screen (PR 5: a one-pane Operate may hide it).
      // hide, closable: the parts and the ✕ of Panels (2026-12-22); a page that doesn't know them ignores them.
      const mine = id === paneId && opPlan;
      a.onhidepane = mine ? () => opHide("radio") : null;
      a.setHost({ shown: paneId ? id === paneId && shownView : shownView && view === id, pane: id === paneId,
        hide: mine ? RRUI.operatePanels.hiddenParts(opHidden(opPlan.mode)) : [],
        closable: !!mine && RRUI.operatePanels.canHide(opHidden(opPlan.mode), "radio", ["radio", ...opPlan.addons]) });
    }
    pushSpots();
  }

  // ---------- spots on each radio's scope (UX plan PR 4a, 2026-11-19)
  //
  // No new feed: the Roster's decodes and the Map's POTA spots, which this
  // page already gets, go to each radio page's scope as labels
  // (rrFrame.spots). From PR 4c (2026-11-19) a click on a label comes back
  // here (rrFrame.onspot, with the label's key) and tunes the focus radio
  // through tuneFocus, the one way this page retunes a radio; the frame
  // itself sends nothing for it. A decode tunes the dial it was decoded on
  // (row.dial), never the tone's RF, and sends no mode: JTDX keeps its own
  // mode and offset. A POTA spot tunes khz * 1000 with potaTune()'s mode.
  const spotSrc = { roster: [], pota: [], cw: { channels: [], activity: [] } };
  const spotTune = {};            // radio id -> Map(key -> what a click on that label tunes)
  const spotHook = {};            // radio id -> the onspot this page gave its rrFrame
  let spotSeq = 0;                // keys never repeat: a click on a label from an older push finds nothing
  const spotBand = {};            // radio id -> the band its spots were last made for
  // A POTA frequency is the whole field as a decimal in kHz, or nothing:
  // parseFloat would take "14074abc" as 14074 and "1e4" as 10000.
  const POTA_KHZ = /^\d{1,7}(?:\.\d{1,3})?$/;
  const NEED_WORDS = { dxcc: "new DXCC", dxcc_band: "new DXCC on this band", dxcc_mode: "new DXCC in this mode",
    grid: "new grid", grid_band: "new grid on this band", grid_mode: "new grid in this mode", dxcc_unconfirmed: "DXCC not confirmed", call_band_mode: "new call" };
  const bandName = (f) => { const b = bandOf(f || 0); return b ? b.label || `${b.n}m` : ""; };

  function spotsFor(id) {
    const l = live[id], band = bandName(l?.S?.freq), range = l?.cfg?.caps?.freq, out = [];
    const tune = spotTune[id] = new Map();
    const key = (t) => { const k = `s${++spotSeq}`; tune.set(k, t); return k; };
    if (!band) return out;
    for (const r of spotSrc.roster) {
      // JTDX's dial when the row arrived plus the decode's audio offset: the
      // signal's RF on USB. Only on a radio on the band the row was heard on.
      if (r?.band !== band || !Number.isFinite(r.dial) || !Number.isFinite(r.df)) continue;
      out.push({ key: key({ dial: r.dial }), f: r.dial + r.df, label: String(r.call || ""), kind: String(r.mode || "JTDX"), need: r.need || null,
        tip: [`${r.call}${r.grid ? ` ${r.grid}` : ""} · ${r.snr} dB${r.entity ? ` · ${r.entity}` : ""}`,
          NEED_WORDS[r.need] || "", r.message || ""].filter(Boolean).join("\n") });
    }
    for (const p of spotSrc.pota) {
      const khz = String(p?.khz ?? "").trim();
      if (!POTA_KHZ.test(khz)) continue;
      const f = Math.round(Number(khz) * 1000);
      if (!Number.isFinite(f) || f <= 0 || (Array.isArray(range) && (f < range[0] || f > range[1]))) continue;
      out.push({ key: key({ f, mode: p.mode }), f, label: String(p.call || ""), kind: "POTA", need: null,
        tip: [`${p.call} · POTA ${p.ref || ""}${p.name ? ` ${p.name}` : ""}`, `${p.mode || ""} ${khz} kHz`.trim()].join("\n") });
    }
    // The CW tab (2026-11-29): its decoded signals by their radio frequency
    // (labelled with who is sending, once heard), then what the scope shows
    // keyed that no decoder has; a click tunes there in CW (potaTune's "CW").
    const cw = spotSrc.cw, inRange = (f) => Number.isFinite(f) && f > 0 && (!Array.isArray(range) || (f >= range[0] && f <= range[1]));
    const decoded = [];
    for (const c of cw.channels) {
      const f = Math.round(Number(c?.rf));
      if (!inRange(f) || bandName(f) !== band) continue;
      decoded.push(f);
      const who = c.de || (c.calls || [])[0] || "CW";
      out.push({ key: key({ f, mode: "CW" }), f, label: String(who) + (c.cq ? " CQ" : ""), kind: "CW", need: null,
        tip: [`${who}${c.wpm ? ` · ${c.wpm} WPM` : ""} · ${c.snr_db} dB`, String(c.text || "").slice(-120)].filter(Boolean).join("\n") });
    }
    for (const e of cw.activity) {
      const f = Math.round(Number(e?.hz));
      if (!e?.keyed || !inRange(f) || bandName(f) !== band || decoded.some((d) => Math.abs(d - f) < 150)) continue;
      out.push({ key: key({ f, mode: "CW" }), f, label: "CW", kind: "CW", need: null,
        tip: `CW keyed here · ${e.db} over the floor · busy ${Math.round(e.busy_s)} s of the last minute` });
    }
    return out;
  }
  function pushSpots(only = null) {
    for (const id of Object.keys(frames)) {
      if (only && id !== only) continue;
      const a = api(id);
      if (!a || typeof a.spots !== "function") continue;    // a radio page from before PR 4a
      spotBand[id] = bandName(live[id]?.S?.freq);
      try {
        if (a.onspot !== spotHook[id]) a.onspot = spotHook[id] ||= (k) => spotClicked(id, k);
        a.spots(spotsFor(id));
      } catch { /* the frame's problem, not the station's */ }
    }
  }

  // POTA's mode label -> what to send (UX plan PR 4c): CW is CW; SSB is the
  // band's own sideband (common.js BANDS: LSB below 10 MHz, USB on 60 m);
  // FT8, FT4 and other digital labels are USB, with data on only where the
  // radio has a data setting for USB. A mode the radio does not list
  // (caps.modes: radio.py refuses it) or a label not mapped here (AM, FM, an
  // empty one): the frequency only.
  const POTA_DIGITAL = /^(FT8|FT4|JS8|JT65|JT9|Q65|FST4W?|MSK144|WSPR|PSK\d*|BPSK\d*|QPSK\d*|RTTY|OLIVIA|MFSK\d*|DATA|DIGI(?:TAL)?|VARA|PACKET)$/;
  function potaTune(f, label, caps) {
    const m = String(label || "").trim().toUpperCase();
    let mode = null, data = null;
    if (m === "CW") mode = "CW";
    else if (m === "SSB") mode = bandOf(f)?.m || null;
    else if (POTA_DIGITAL.test(m)) {
      mode = "USB";
      if ((caps?.data_modes || []).includes("USB")) data = true;
    }
    if (!mode || !(caps?.modes || []).includes(mode)) return { freq: f };
    return { freq: f, mode, data };
  }

  // A click on a label in radio `id`'s scope (its rrFrame.onspot). Spots act
  // on the focus radio (UX plan 5.1): a label on another radio's scope tunes
  // nothing and says so. Everything else is tuneFocus's to refuse.
  function spotClicked(id, k) {
    const t = spotTune[id]?.get(String(k)), r = present().find((x) => x.id === id);
    if (!t || !r) { toast("That spot is no longer listed: nothing sent.", "warn"); return null; }
    if (focusId() !== id) {
      toast(`Spots tune the focus radio: make the ${r.name} the focus (click it in the rig bar) first. Nothing sent.`, "warn");
      return null;
    }
    // A decode: its dial, no mode. A POTA spot: mode by potaTune, read now.
    return tuneFocus(t.dial != null ? { freq: t.dial } : potaTune(t.f, t.mode, live[id]?.cfg?.caps), id);
  }
  // A radio changed band: its spots change with it.
  function spotsRadio(id) { if (bandName(live[id]?.S?.freq) !== spotBand[id]) pushSpots(id); }
  // The Roster's and the Map's messages: a hello snapshot (it says "on" too),
  // a part, or switched on (with a snapshot) or off (its spots go).
  function spotsTake(name, d) {
    if (name === "cw" && d) {
      if (d.on === false) spotSrc.cw = { channels: [], activity: [] };
      else if (d.snapshot) { spotsTake(name, d.snapshot); return; }
      // Whole lists only: a "text" event carries just the channels it changed.
      else if ((d.event === "list" || d.event === undefined) && (Array.isArray(d.channels) || Array.isArray(d.activity))) {
        spotSrc.cw = { channels: Array.isArray(d.channels) ? d.channels : spotSrc.cw.channels,
          activity: Array.isArray(d.activity) ? d.activity : spotSrc.cw.activity };
      } else return;
      pushSpots();
      return;
    }
    if ((name !== "roster" && name !== "map") || !d) return;
    if (d.on === false) spotSrc[name === "roster" ? "roster" : "pota"] = [];
    else if (d.snapshot) { spotsTake(name, d.snapshot); return; }
    else if (name === "roster" && Array.isArray(d.roster?.rows)) spotSrc.roster = d.roster.rows;
    else if (name === "map" && "pota" in d) spotSrc.pota = Array.isArray(d.pota) ? d.pota : [];
    else return;
    pushSpots();
  }

  // Called synchronously from the click: no await before rrFrame.listen().
  function toggleListen(r) {
    const a = api(r.id);
    if (!a) { cannotListen(r); return; }
    const now = r.id in listenWant ? listenWant[r.id] : a.listening();
    const want = !now;
    listenWant[r.id] = want;
    renderBar();
    a.listen(want).then((ok) => {
      if (listenWant[r.id] !== want) return;    // a later click owns the outcome
      delete listenWant[r.id];
      listening[r.id] = ok;
      if (want && !ok) cannotListen(r);
      renderBar();
    }, () => { if (listenWant[r.id] === want) delete listenWant[r.id]; renderBar(); });
  }
  // The browser would not start audio from here (not ready yet, or it wants
  // a gesture on the radio's own page): say how, and go there.
  function cannotListen(r) {
    toast("Open the radio tab and press Listen once", "warn");
    location.hash = `#/${encodeURIComponent(r.id)}`;
  }

  // ---------- the rig bar (UX plan PR 1a, 2026-11-19; replaces the radio
  // strip of 2026-10-18, which Winlink, Mesh and Packet needed because they hid
  // whether an HF radio was transmitting). Every configured HF radio, on every
  // view, the Shack and the radios' own tabs included: name and state
  // dot, frequency, mode, band, S-meter (on the air: watts, red), ON AIR with
  // Release TX. It sends the Release TX the strip always had ({t: "set", k:
  // "tx", v: false}), STOP TX (PR 1b) and, from PR 1d (2026-11-19), a typed
  // frequency for the focus radio, through tuneFocus: the one way this page
  // retunes a radio. The radio's name opens its tab.

  // Each radio's own socket: its state, config (tx_stopped, caps), Winlink arm
  // state, STOP TX latch and notices. It sends only Release TX and the bar's
  // STOP TX (PR 1b), both messages the radio's own page sends.
  // Radios whose server went away while this page watched them (2026-11-24):
  // their TX stays "Not known" until they are back. The station drops a gone
  // radio from its list within a second, so without this the on-air line
  // said "Not known" for that second and then "Nothing on the air", which is
  // what #195 set out to stop. A radio never seen on this page isn't here.
  const dropped = new Set();

  // An add-on that follows the page's radios (api.rigs()) hears a move at
  // most once a frame: a radio's state message comes several times a second
  // (its meters), and a dial sweep sends one per step.
  let rigsQueued = false;
  function rigsMoved() {
    if (rigsQueued) return;
    rigsQueued = true;
    requestAnimationFrame(() => { rigsQueued = false; addons.rigsMoved(); });
  }

  function syncLive() {
    for (const r of present()) {
      dropped.delete(r.id);
      if (live[r.id]) continue;
      // helloWs: the socket whose hello is in (tuneFocus sends only on that
      // one). waiters: tuneFocus's answers in flight (PR 1d, 2026-11-19).
      // instrument / frameWs: Companion's view of this socket only (2026-12-19,
      // takeInstrument below); S stays the merged state other features read.
      const l = live[r.id] = { S: {}, ws: null, cfg: {}, armed: false, helloWs: null, waiters: new Set(),
                               instrument: null, frameWs: null };
      const open = () => {
        if (live[r.id] !== l) return;
        const w = new WebSocket(withToken(`r/${encodeURIComponent(r.id)}/ws`));
        w.binaryType = "arraybuffer";
        l.ws = w;
        l.instrument = null;            // a new socket proves nothing until its hello
        l.frameWs = null;
        w.onmessage = (e) => {
          // A scope frame: the Shack's mini spectrum (drawn only while shown).
          // Companion shows it only once one has come on the current socket.
          if (typeof e.data !== "string") {
            if (w === l.ws && l.frameWs !== w) { l.frameWs = w; companionChanged(); }
            mission.scopeOf(r.id).push(e.data);
            return;
          }
          const m = JSON.parse(e.data);
          takeInstrument(l, w, m);
          if (m.t === "state") { tickerState(r, l.S, m.d); Object.assign(l.S, m.d); }
          // tuneFocus's waiters see each message on their socket after the state
          // has taken it; one that claims a notice keeps it out of the toasts
          // (its own report says it).
          let claimed = false;
          for (const fn of [...l.waiters]) claimed = fn(w, m) || claimed;
          if (m.t === "hello") {
            l.helloWs = w;
            Object.assign(l.S, m.state);
            l.cfg = m.config || {};
            mission.scopeOf(r.id).setCaps(l.cfg.caps);   // the radio's level window, if it has one
            l.armed = !!m.winlink?.armed;
            stopHeard(r.id, w, l.cfg.tx_stopped || null, true);
            if (laid?.radio === r.id) operateStrip();    // its bands (caps.freq) are in now
          } else if (m.t === "state") { /* taken above */ }
          else if (m.t === "config") {
            l.cfg = m.config || l.cfg;
            mission.scopeOf(r.id).setCaps(l.cfg.caps);
            if (latch[r.id]?.ws === w) stopHeard(r.id, w, l.cfg.tx_stopped || null, false);
            renderBar();                  // and Companion: caps.scope may have changed
            return;
          }
          else if (m.t === "winlink") { if ("armed" in m) { l.armed = !!m.armed; renderBar(); } return; }
          else if (m.t === "tx_stop") { stopHeard(r.id, w, m.stopped || null, false); renderBar(); return; }
          else if (m.t === "notice") {
            // tx_stop() reports a step it could not finish as a warn notice
            // starting "STOP TX:" (server.py); the bar keeps it beside the
            // stop state (UX plan PR 1b, 2026-11-19): it is the only signal.
            if (/^STOP TX:/.test(m.msg || "") && latch[r.id]?.ws === w) {
              latch[r.id].fail = m.level === "warn" ? m.msg : "";
              renderBar();
            }
            // A refusal or warning from the radio's server. Its own page shows
            // it when that page is the open view (or Operate's radio pane,
            // PR 2b); elsewhere the station does.
            // A STOP TX raises two notices per radio that only repeat the bar's
            // stop state, so neither toasts (2026-11-19):
            // - info "STOP TX: transmitter released, Winlink stopped...";
            // - warn "Transmitter released: STOP TX pressed". tx_stop() unkeys
            //   with force=True, so server.py sends this on every press, keyed
            //   or not; it says nothing about whether the radio was on the air.
            // A step that failed ("STOP TX: <step> failed", warn) still toasts,
            // as does a release for any other reason.
            const stopInfo = (m.level !== "warn" && /^STOP TX:/.test(m.msg || ""))
              || m.msg === "Transmitter released: STOP TX pressed";
            // The wall's ticker (PR 5a) keeps warns, but not a press's own
            // "Transmitter released": it logs "STOP TX latched" itself.
            if (m.level === "warn" && !stopInfo) wall.note(`${r.name}: ${m.msg}`, "warn");
            if (route() !== r.id && laid?.radio !== r.id && !claimed && !stopInfo) toast(`${r.name}: ${m.msg}`, m.level);
            return;
          } else return;
          instruments(r.id, l.S);
          spotsRadio(r.id);
          // Its mode, not its meters: a state message comes several times a second.
          if (r.id === focusId() && (m.t === "hello" || "mode" in m.d || "data" in m.d || "freq" in m.d)) opFollow();
          // Any radio's dial, not only the focus one: an add-on may log or
          // show another (the QSO log's radio picker, 2026-12-05).
          if (m.t === "hello" || "mode" in m.d || "data" in m.d || "freq" in m.d || "connected" in m.d) rigsMoved();
          homeChanged();
          renderBar();
        };
        w.onclose = () => {
          // What this socket said about the latch ends with it: the radio is
          // unknown until the next socket's hello (UX plan PR 1b, 2026-11-19).
          if (latch[r.id]?.ws === w) { delete latch[r.id]; renderBar(); }
          if (l.helloWs === w) l.helloWs = null;
          // Companion: its readings and trace end with the socket (2026-12-19).
          if (l.ws === w) { l.instrument = null; l.frameWs = null; companionChanged(); }
          for (const fn of [...l.waiters]) fn(w, { t: "closed" });
          homeChanged();                  // its TX state is unknown now, not what it last said (2026-11-23)
          if (live[r.id] === l) setTimeout(open, 2000);
        };
      };
      open();
    }
    mission.forget(present().map((r) => r.id));
    for (const id of Object.keys(live)) {
      if (!present().some((r) => r.id === id)) {
        const l = live[id];
        delete live[id];
        dropped.add(id);
        if (l.ws) l.ws.close();
      }
    }
    renderBar();
    rigsMoved();                    // a radio came or went: the followers' lists change
  }

  // The wall's ticker (PR 5a, 2026-11-19): what changed, in this page's
  // memory only. A radio keyed or unkeyed, or moved to another band.
  function tickerState(r, was, d) {
    if (!d || !Object.keys(was).length) return;           // its first state: nothing changed yet
    if ("tx" in d && !!d.tx !== !!was.tx) wall.note(`${r.name} ${d.tx ? "on the air" : "back to receive"}`, d.tx ? "tx" : "info");
    if ("freq" in d && d.freq && was.freq && bandName(d.freq) !== bandName(was.freq)) wall.note(`${r.name} to ${bandName(d.freq) || fmtFreq(d.freq)}`);
  }

  function release(id) {
    const l = live[id];
    if (l && l.ws && l.ws.readyState === 1) l.ws.send(JSON.stringify({ t: "set", k: "tx", v: false }));
  }

  // The focus radio (UX plan 5.1): localStorage["rr-focus"] holds its id; by
  // default the radio on the shared port, else the first present one. A focus
  // whose radio is gone falls back without forgetting it, so it comes back.
  // static/ui/radio-context.js decides (2026-12-12, UX build PR 4): with no
  // radio present there is no focus (it fell back to an offline one), so
  // nothing acts on a radio that isn't there.
  const FOCUS_KEY = "rr-focus";
  let focusMem = null;            // the choice when storage is off: kept for this tab
  function focusPref() {
    try { return localStorage.getItem(FOCUS_KEY) ?? focusMem; } catch { return focusMem; }
  }
  function focusId() {
    const want = focusPref();
    const ctx = globalThis.RRUI?.radioContext;
    if (ctx) return ctx({ radios, preferredId: want, view: route() }).focusId;
    const p = present();         // the decision script missing: the same rule, inline
    if (want && p.some((r) => r.id === want)) return want;
    return (p.find((r) => r.shared) || p[0])?.id || null;
  }
  function setFocus(id) {
    focusMem = id;
    try { localStorage.setItem(FOCUS_KEY, id); } catch { /* storage off: this tab only (focusMem) */ }
    focusChanged();
  }
  // Every focus change, here or from another tab (the storage event), takes
  // this one path; it never writes storage and never sends a command.
  function focusChanged() {
    barSig = "";
    entryFor = null;              // an open entry was for the old focus: the rebuild drops it
    prepareFocus();
    renderBar();
    homeChanged();                // the band strip follows the focus radio's bands (PR 3a)
    opNow = "";                   // another radio, maybe another mode
    opFollow();
    rigsMoved();                  // the QSO log follows the focus radio (2026-12-05)
    relayout();                   // Operate's radio pane is the focus radio's frame (PR 2b)
    drawCompanion();              // now, not next frame: no other radio's trace for one frame
  }

  // ---------- tuneFocus: the one way the station page retunes a radio
  // (UX plan PR 1d, 2026-11-19). In this PR only the bar's typed frequency
  // calls it; band cells, openings and spots will (PR 4c).
  //
  // Everything that could make a retune wrong is read again at the moment of
  // sending, never from what the page showed when the entry opened: the lock
  // (the radio pages' key, "ic7300.locked"; a storage event reaches the other
  // documents, not the writer, so it is read from storage here), which radio
  // has focus, its socket and hello, and whether it is transmitting, tuning
  // or has a Winlink session armed. Any of those, and nothing is sent. The
  // radio server keeps its own refusals (transmitting, PTT held, tuner, and
  // S1's armed lane); this only refuses earlier. Only the radio page's own
  // messages go out: set freq, then set mode if it differs.
  //
  // A band change can bring an ATU tune on a station with auto-tune: that is
  // a carrier, said in every band-changing control's title (bandChangeNote).
  const TUNE_ANSWER_MS = 5000;
  const TUNE_SLOP_HZ = 50;        // a radio may round the dial (10 Hz steps)
  const tuneLocked = () => store.get("locked", true) !== false;   // unreadable: locked

  // Why tuning the focus radio must not happen now, or "". expect: the radio
  // id the action was aimed at (the focus when the entry opened).
  function tuneBlocked(expect) {
    if (tuneLocked()) return "locked";
    const id = focusId(), r = present().find((x) => x.id === id), l = live[id];
    if (expect && id !== expect) return "The focus radio changed: nothing sent.";
    if (!r || !l) return "No radio has focus: nothing sent.";
    if (!l.ws || l.ws.readyState !== 1 || l.helloWs !== l.ws) return `${r.name}: not connected yet: nothing sent.`;
    const S = l.S;
    if (S.connected === false) return `${r.name}: the radio ${S.radio_off ? "is switched off" : "isn't answering"}: nothing sent.`;
    if (S.tx) return `${r.name} is transmitting: not retuned.`;
    if (S.tuner === 2) return `${r.name} is tuning its ATU: not retuned.`;
    if (l.armed) return `${r.name}: a Winlink session is armed and owns the dial: not retuned.`;
    return "";
  }

  // The radio's answer to one set on socket `w`: {ok, why}. Accepted when its
  // state reaches `want`; refused on a confirmed state (server.py _confirm
  // sends the real value after a refusal) or a warn notice to this socket
  // (a refusal, or "Rejected: ..."); unknown after TUNE_ANSWER_MS or if the
  // socket closes.
  function answer(l, w, key, want) {
    return new Promise((done) => {
      let note = "";
      const hit = (v) => key === "freq" ? Math.abs(Number(v) - want) <= TUNE_SLOP_HZ : v === want;
      const end = (res) => { l.waiters.delete(fn); clearTimeout(t); done(res); };
      const fn = (sock, m) => {
        if (sock !== w) return false;
        if (m.t === "closed") { end({ ok: false, why: "the connection dropped before the radio answered" }); return false; }
        if (m.t === "notice" && m.level === "warn") {
          note = m.msg || "";
          if (/^Rejected/.test(note)) end({ ok: false, why: note });
          return true;
        }
        if (m.t === "state" && m.d && key in m.d) {
          if (hit(m.d[key])) end({ ok: true });
          else if (m.confirmed) end({ ok: false, why: note || `the radio kept ${key} unchanged` });
        }
        return false;
      };
      const t = setTimeout(() => end({ ok: false, why: note || "no answer from the radio" }), TUNE_ANSWER_MS);
      l.waiters.add(fn);
    });
  }

  function setOn(w, k, v) {
    w.send(JSON.stringify({ t: "set", k, v }));
  }

  // tuneFocus({freq, mode, band}, expect): retune the focus radio. freq in
  // Hz; band ("40", ...) picks from the shared band stack when no freq is
  // given; mode only when it differs; data (true/false) last, only when it
  // differs (PR 4c). Resolves {ok, why, freq, mode, data}: what happened,
  // also said in a toast when it is not plain success.
  async function tuneFocus({ freq = null, mode = null, band = null, data = null } = {}, expect = null) {
    const why = tuneBlocked(expect);
    if (why === "locked") { nudgeBarLock(); return { ok: false, why }; }
    if (why) { toast(why, "warn"); return { ok: false, why }; }
    const id = focusId(), r = present().find((x) => x.id === id), l = live[id], w = l.ws;
    if (freq == null && band) {
      const mem = bandStackTarget(String(band), { freq: l.S.freq, mode: l.S.mode });
      if (!mem) { toast(`No ${band} m band here`, "warn"); return { ok: false, why: "no such band" }; }
      freq = mem.f;
      mode = mode || mem.m;
    }
    const out = { ok: true, why: "", freq: false, mode: false, data: false };
    if (freq != null) {
      freq = Math.round(Number(freq));
      const range = l.cfg?.caps?.freq;
      if (!Number.isFinite(freq) || freq <= 0 || (Array.isArray(range) && (freq < range[0] || freq > range[1]))) {
        toast(`${r.name} can't tune ${Number.isFinite(freq) ? fmtFreq(freq) : "that"}`, "warn");
        return { ...out, ok: false, why: "out of range" };
      }
      if (Math.abs(freq - (l.S.freq || 0)) > 0) {
        setOn(w, "freq", freq);
        const a = await answer(l, w, "freq", freq);
        if (!a.ok) {
          toast(`${r.name}: not retuned (${a.why})`, "warn");
          return { ...out, ok: false, why: a.why };
        }
        out.freq = true;
      }
    }
    if (mode && mode !== l.S.mode) {
      // Read it all again: the freq step took time, and the radio may have
      // keyed, armed or lost focus meanwhile.
      const again = tuneBlocked(id);
      const a = again ? { ok: false, why: again === "locked" ? "tuning was locked" : again }
        : (setOn(w, "mode", mode), await answer(l, w, "mode", mode));
      if (!a.ok) {
        toast(`${r.name}: ${out.freq ? `on ${fmtFreq(l.S.freq)}, but ` : ""}mode stayed ${l.S.mode || "?"} (${a.why})`, "warn");
        return { ...out, ok: false, why: a.why };
      }
      out.mode = true;
    }
    // data (PR 4c, 2026-11-19: a POTA spot in a digital mode): the last step,
    // read again like mode, and only on a radio that has a data setting
    // (caps.data_modes: radio.py settable() takes "data" only then).
    if (data != null && l.cfg?.caps?.data_modes?.length && !!data !== !!l.S.data) {
      const again = tuneBlocked(id);
      const a = again ? { ok: false, why: again === "locked" ? "tuning was locked" : again }
        : (setOn(w, "data", !!data), await answer(l, w, "data", !!data));
      if (!a.ok) {
        toast(`${r.name}: ${out.freq || out.mode ? `on ${fmtFreq(l.S.freq)} ${l.S.mode || ""}, but ` : ""}data stayed ${l.S.data ? "on" : "off"} (${a.why})`, "warn");
        return { ...out, ok: false, why: a.why };
      }
      out.data = true;
    }
    return out;
  }

  // Locked: flash the bar's padlock (the radio page's nudge, here), once a
  // toast every few seconds.
  let nudgeT = -Infinity;         // not 0: performance.now() starts at 0 with each page
  function nudgeBarLock() {
    const b = document.querySelector("#rig-bar .rb-lock");
    if (b) { b.classList.remove("flash"); void b.offsetWidth; b.classList.add("flash"); }
    const now = performance.now();
    if (now - nudgeT > 3000) { nudgeT = now; toast("Tuning is locked · unlock the padlock to change it"); }
  }

  function setTuneLocked(v) {
    try { store.set("locked", !!v); } catch { /* storage off: it reads as locked */ }
    lockChanged();
  }
  // The lock changed (here, or in a radio page: a storage event): an open
  // entry closes, so nothing typed under one lock commits under another.
  function lockChanged() {
    if (entryFor && tuneLocked()) closeEntry();
    renderBar();
  }
  window.addEventListener("storage", (e) => {
    if (e.key === null || e.key === "ic7300.locked") lockChanged();
    if (e.key === null || e.key === FOCUS_KEY) focusChanged();      // the same refresh as a click here (2026-12-12)
  });

  // The bar's frequency entry. entryFor: the radio id it was opened for.
  let entryFor = null;
  function closeEntry() {
    entryFor = null;
    const d = document.querySelector("#rig-bar .rb-rig.focus");
    if (!d) return;
    const form = d.querySelector(".rb-entry"), f = d.querySelector(".rb-f");
    if (form) form.hidden = true;
    if (f) f.hidden = false;
  }
  function bindEntry(d, r) {
    const f = d.querySelector(".rb-f"), form = d.querySelector(".rb-entry"), input = d.querySelector(".rb-in");
    d.querySelector(".rb-lock").onclick = () => setTuneLocked(!tuneLocked());
    f.onclick = () => {
      if (tuneLocked()) { nudgeBarLock(); return; }
      const S = live[r.id]?.S || {};
      if (!S.freq) return;
      entryFor = r.id;
      f.hidden = true; form.hidden = false;
      input.value = (S.freq / 1e6).toFixed(6).replace(/0+$/, "").replace(/\.$/, "");
      input.focus(); input.select();
    };
    form.addEventListener("submit", (e) => {
      e.preventDefault();
      const want = entryFor, txt = input.value;
      closeEntry();
      if (!want) return;
      const hz = parseFreq(txt);
      if (hz) tuneFocus({ freq: hz }, want);
      else if (txt.trim()) toast("Couldn't read that frequency", "warn");
    });
    input.addEventListener("blur", () => { if (entryFor === r.id) closeEntry(); });
    input.addEventListener("keydown", (e) => { if (e.key === "Escape") closeEntry(); });
  }

  // Redraws are batched to one per frame (an S-meter moves several times a
  // second) and fill the existing elements in place: a rebuild under the
  // pointer would eat a Release TX click.
  let barSig = "", barQueued = false;
  function renderBar() {
    attentionChanged();           // a radio gone, back, stopped, not answering: the bell's too
    if (barQueued) return;
    barQueued = true;
    requestAnimationFrame(() => { barQueued = false; drawBar(); drawCompanion(); });
  }

  function drawBar() {
    const el = $("#rig-bar");
    const aux = auxRigs();
    el.hidden = !radios.length && !aux.length;
    if (el.hidden) return;
    const fid = focusId();
    const sig = radios.map((r) => `${r.id}:${r.present ? 1 : 0}`).join(",") + `|${fid}|` + aux.map((a) => a.name).join(",");
    if (sig !== barSig) {
      barSig = sig;
      entryFor = null;            // a rebuild drops an open entry (PR 1d)
      el.innerHTML = "";
      for (const r of radios) el.append(rigEl(r, r.id === fid));
      for (const a of aux) el.append(auxEl(a));
      if (radios.length) el.append(stopEl());
    }
    for (const r of radios) {
      const d = [...el.children].find((c) => c.dataset.id === r.id);
      if (d) fillRig(d, r);
    }
    for (const a of aux) {
      const d = [...el.children].find((c) => c.dataset.addon === a.name);
      if (d) fillAux(d, a);
    }
    fillStop(el.querySelector(".rb-stop"));
    barInert();
  }

  // On the wall (PR 5a) the bar's STOP TX is its only control that takes
  // input: each radio (its tab link, Listen, the frequency entry, the lock,
  // Release TX, focus) and Cancel are inert. Set at once in show() and again
  // after each redraw, which may rebuild them.
  function barInert() {
    const el = $("#rig-bar"), w = route() === "wall";
    for (const c of el.children) c.inert = w && !c.classList.contains("rb-stop");
    const c = el.querySelector(".rb-stop-cancel");
    if (c) c.inert = w;
  }

  // Radio add-ons in the bar (the UV-50PRO, 2026-11-28): radios with no CAT
  // and no server of their own, so never the focus radio, never tuned from
  // here and not in STOP TX all HF (the packet hub has its own Off). The chip
  // shows the channel, frequency, band, RX/TX and RSSI, and opens the tab.
  function auxRigs() {
    return addons.list().filter((d) => d.group === "radios")
      .map((d) => ({ name: d.name, label: d.label, rig: addons.rig(d.name) })).filter((a) => a.rig);
  }

  function auxEl(a) {
    const d = document.createElement("div");
    d.className = "rb-rig rb-aux";
    d.dataset.addon = a.name;
    d.innerHTML = `<a class="rb-name" href="#/${encodeURIComponent(a.name)}" title="Open the ${esc(a.label)}'s tab">` +
      `<i class="st-dot"></i><b>${esc(a.label)}</b></a>` +
      `<span class="rb-ch"></span><span class="rb-f"></span><span class="rb-mode"></span><span class="rb-band"></span>` +
      `<span class="rb-meter" aria-hidden="true"><i></i></span><span class="rb-lvl"></span>` +
      `<span class="rb-air" hidden>ON AIR</span>`;
    return d;
  }

  function fillAux(d, a) {
    const g = a.rig, off = g.state === "off", tx = g.state === "tx";
    const put = (sel, text) => { const e = d.querySelector(sel); if (e.textContent !== text) e.textContent = text; };
    d.classList.toggle("tx", tx);
    d.classList.toggle("off", off);
    d.querySelector(".st-dot").className = `st-dot ${tx ? "tx" : off ? "off" : "ok"}`;
    const band = g.hz ? bandOf(g.hz) : null;
    put(".rb-ch", g.chan || "");
    put(".rb-f", g.hz ? fmtFreq(g.hz) : off ? "offline" : "…");
    put(".rb-mode", g.mode || "");
    put(".rb-band", band ? (band.label || `${band.n} m`) : "");
    d.querySelector(".rb-meter").hidden = g.pct == null;
    d.querySelector(".rb-meter i").style.width = `${clamp(g.pct || 0, 0, 100).toFixed(0)}%`;
    put(".rb-lvl", g.lvl || "");
    d.querySelector(".rb-air").hidden = !tx;
    const t = `${a.label}: ${g.title || ""}. Shown here only: tune it on its tab; STOP TX all HF does not reach it.`;
    if (d.title !== t) d.title = t;
  }

  function rigEl(r, focus) {
    const d = document.createElement("div");
    d.className = `rb-rig${focus ? " focus" : ""}`;
    d.dataset.id = r.id;
    const href = `#/${encodeURIComponent(r.id)}`;
    const name = `<i class="st-dot"></i><b>${esc(r.name)}</b>`;
    // Opening a radio and making it the focus are separate (2026-12-12, UX
    // build PR 4): the name opens its page and changes nothing; "Use for
    // Operate" makes it the focus; the focus radio says so in words.
    // The name and its Use button are one piece, so a full bar never clips one from the other.
    d.innerHTML = `<span class="rb-head">` + (r.present ? `<a class="rb-name" href="${href}" title="Open the ${esc(r.name)}'s page">${name}</a>`
        : `<span class="rb-name">${name}</span>`) +
      (focus && r.present ? `<span class="rb-focus" title="Operate, the bar's frequency and spots act on the ${esc(r.name)}">Focus</span>` : "") +
      (!focus && r.present ? `<button type="button" class="rb-use" aria-label="Use the ${esc(r.name)} for Operate" title="Make the ${esc(r.name)} the focus radio: Operate, the bar and spots act on it">Use</button>` : "") +
      `</span>` +
      (focus && r.present ? `<button type="button" class="rb-listen" aria-pressed="false" hidden>` +
        `<svg viewBox="0 0 16 16" aria-hidden="true"><path d="M2 6h3l4-3v10l-4-3H2z"/>` +
        `<path class="rb-waves" d="M11 5.5a3.5 3.5 0 0 1 0 5M12.8 3.5a6 6 0 0 1 0 9"/></svg></button>` : "") +
      // PR 1d: the focus radio's frequency is a button that opens a typed
      // entry (unlocked), beside the lock both pages share.
      (focus && r.present ? `<button type="button" class="rb-f"></button>` +
        `<form class="rb-entry" hidden><input class="rb-in" inputmode="decimal" autocomplete="off" ` +
        `spellcheck="false" placeholder="14.074 or 7074" aria-label="Frequency for the ${esc(r.name)}"></form>` +
        `<button type="button" class="rb-lock" role="switch" aria-checked="true">` +
        `<svg viewBox="0 0 16 16" aria-hidden="true"><rect x="3" y="7" width="10" height="7" rx="1.5"/>` +
        `<path class="rb-shackle" d="M5.5 7V5a2.5 2.5 0 0 1 5 0v2"/></svg></button>`
        : `<span class="rb-f"></span>`) +
      `<span class="rb-mode"></span><span class="rb-band"></span>` +
      // The antenna the switch is on (2026-12-16): the focus radio's, when it has a switch.
      (focus && r.present ? `<button type="button" class="rb-ant" aria-haspopup="dialog" aria-expanded="false" hidden></button>` : "") +
      `<span class="rb-meter" aria-hidden="true"><i></i></span><span class="rb-lvl"></span>` +
      `<a class="rb-tag" hidden></a><span class="rb-air" hidden>ON AIR</span>` +
      `<button type="button" class="rb-release" hidden title="Unkey the ${esc(r.name)} (anyone may unkey)">Release TX</button>`;
    d.querySelector(".rb-release").onclick = () => release(r.id);
    const ant = d.querySelector(".rb-ant");
    if (ant) ant.onclick = () => antOpen(antPop.open ? null : r.id);
    const ls = d.querySelector(".rb-listen");
    if (ls) ls.onclick = () => toggleListen(r);
    if (focus && r.present) bindEntry(d, r);
    const use = d.querySelector(".rb-use");
    if (use) use.onclick = () => setFocus(r.id);
    return d;
  }

  function fillRig(d, r) {
    const l = live[r.id], S = (r.present && l?.S) || {};
    const off = !r.present, dead = r.present && S.connected === false;
    const tx = r.present && !dead && !!S.tx;
    const put = (sel, text) => { const e = d.querySelector(sel); if (e.textContent !== text) e.textContent = text; };
    d.classList.toggle("tx", tx);
    d.classList.toggle("off", off || dead);
    d.querySelector(".st-dot").className = `st-dot ${tx ? "tx" : off || dead ? "off" : "ok"}`;
    put(".rb-f", off ? "offline" : dead ? (S.radio_off ? "off" : "no answer") : S.freq ? fmtFreq(S.freq) : "…");
    const f = d.querySelector(".rb-f");
    const lk = d.querySelector(".rb-lock");
    const note = bandChangeNote(!!l?.cfg?.auto_tune);
    f.title = off ? `${r.name}: not connected` : dead ? `${r.name}: ${S.radio_off ? "the radio is switched off" : "its server is up, the radio isn't answering"}`
      : f.tagName !== "BUTTON" ? ""
      : tuneLocked() ? `Tuning is locked: unlock (the padlock) to type a frequency for the ${r.name}. ${note}`
      : `Type a frequency for the ${r.name}. ${note}`;
    if (lk) {
      const v = tuneLocked();
      lk.setAttribute("aria-checked", String(v));
      lk.classList.toggle("on", v);
      const t = v ? "Tuning locked here and on every radio page: click to unlock"
        : "Tuning unlocked: click to lock it here and on every radio page";
      if (lk.title !== t) { lk.title = t; lk.setAttribute("aria-label", t); }
      const inp = d.querySelector(".rb-in");
      inp.title = `A frequency for the ${r.name} in MHz, kHz or Hz. ${note}`;
    }
    const up = r.present && !dead && S.freq;
    const band = up ? bandOf(S.freq) : null;
    put(".rb-mode", up && S.mode ? `${S.mode}${S.data ? "-D" : ""}` : "");
    put(".rb-band", band ? (band.label || `${band.n} m`) : "");
    let pct = 0, lvl = "";
    if (up && tx) {
      pct = poPct(S.po || 0);
      lvl = `${Math.round((pct / 100) * (l?.cfg?.caps?.max_watts || 100))} W`;
    } else if (up) {
      pct = ((S.smeter || 0) / 241) * 100;
      lvl = sUnits(S.smeter || 0).text;
    }
    d.querySelector(".rb-meter i").style.width = `${clamp(pct, 0, 100).toFixed(0)}%`;
    put(".rb-lvl", lvl);
    const ab = d.querySelector(".rb-ant");
    if (ab) fillAnt(ab, r);
    // Lane state: STOP TX latched (on this socket; PR 1b), or a Winlink session
    // armed here. The tag opens the radio's tab, where Resume and its confirm are.
    const tag = d.querySelector(".rb-tag");
    const st = stopWord(r);
    d.dataset.stop = st.k;
    const t = st.k === "keyed" ? "STILL KEYED" : st.k === "stopped" ? "STOPPED" : r.present && l?.armed ? "WINLINK" : "";
    put(".rb-tag", t);
    tag.hidden = !t;
    tag.classList.toggle("stop", st.k === "stopped" || st.k === "keyed");
    if (r.present) tag.href = `#/${encodeURIComponent(r.id)}`; else tag.removeAttribute("href");
    tag.title = st.k === "keyed" ? "STOP TX is latched but the radio still reports transmitting: check the radio"
      : st.k === "stopped" ? "STOP TX is latched on this radio: nothing keys it until it is resumed on its page (open it)"
      : t ? "A Winlink session has this radio's transmitter" : "";
    d.querySelector(".rb-air").hidden = !tx;
    d.querySelector(".rb-release").hidden = !tx;
    // Listen (PR 1c): the focus radio, when its server has audio and its page
    // is not one from before rrFrame. Pressed while a start is out, too.
    const ls = d.querySelector(".rb-listen");
    if (ls) {
      ls.hidden = !(r.present && l?.cfg?.audio && !oldPage(r.id));
      const want = r.id in listenWant ? listenWant[r.id] : !!listening[r.id];
      const p = String(want);
      if (ls.getAttribute("aria-pressed") !== p) ls.setAttribute("aria-pressed", p);
      ls.classList.toggle("busy", r.id in listenWant);
      ls.classList.toggle("on", !!listening[r.id]);
      const t = listening[r.id] ? `Stop listening to the ${r.name}` : `Listen to the ${r.name} (receive audio; volume on its page)`;
      if (ls.title !== t) { ls.title = t; ls.setAttribute("aria-label", t); }
    }
  }

  // ---------- The antenna switch (antennas.py, 2026-12-16)
  //
  // The HF antennas are switched by a mechanical coax switch the computer
  // can't read: the operator says which one is connected, per radio, here.
  // The chip in the focus radio's entry says what the station believes
  // (UNKNOWN loudly when it doesn't know; "auto" when it assumed the band's
  // usual antenna, the host file's by_band); its panel
  // sets it (antenna_set, operator-only: a read-only page is refused by the
  // station) and shows the model's pick by compass sector for the radio's
  // band, marking the sectors where the other antenna is modeled better.
  // The decisions are RRUI.antennaAdvice's (static/ui/antenna-advice.js).
  const antPop = { open: false, radio: null, sig: "" };

  // A replacement socket is not authoritative until its own hello.
  function stationOffline() {
    return !ws || ws.readyState !== 1 || !hailed.synced;
  }

  function antView(r) {
    if (!r || !globalThis.RRUI?.antennaAdvice) return null;
    const S = (r.present && live[r.id]?.S) || {};
    const b = r.present && S.connected !== false && S.freq ? bandOf(S.freq) : null;
    return RRUI.antennaAdvice({ antennas, radio: r.id, band: b ? `${b.n}m` : null });
  }

  // What a QSO is logged with on a band the recorded antenna doesn't list.
  const offBandLog = (v) => v.sole ? `QSOs here are logged on the ${v.sole}, the only one that is` : "QSOs here get no MY_ANTENNA";

  function fillAnt(btn, r) {
    const v = antView(r);
    btn.hidden = !v;
    if (!v) { if (antPop.open && antPop.radio === r.id) antOpen(null); return; }
    const cached = stationOffline();
    const text = cached ? "ANT · cached" : v.unknown ? "ANT ?" : `Ant ${v.label}${v.auto ? " · auto" : ""}`;
    if (btn.textContent !== text) btn.textContent = text;
    btn.classList.toggle("unknown", v.unknown);
    btn.classList.toggle("offband", !v.unknown && !!v.band && !v.bandOk);
    btn.classList.toggle("differs", !v.unknown && v.advice.differs > 0);
    const t = cached ? "Last recorded switch and model cached · station offline"
      : v.unknown ? `The ${r.name}'s antenna is unknown: say which one the switch is on (QSOs get no MY_ANTENNA until then)`
      : !v.bandOk && v.band ? `The ${r.name} is on the ${v.label}, which isn't listed for ${v.band}: ${offBandLog(v)}`
      : v.auto ? `Assumed from the band${v.since ? ` at ${v.since.slice(11, 16)} UTC` : ""}: the ${r.name}'s usual antenna here is the ${v.label}. Click if the switch is on another`
      : `The ${r.name} is on the ${v.label}${v.since ? ` (since ${v.since.slice(11, 16)} UTC)` : ""}: click to change it or see the model's advice`;
    if (btn.title !== t) btn.title = t;
    btn.setAttribute("aria-expanded", String(antPop.open && antPop.radio === r.id));
    if (antPop.open && antPop.radio === r.id) antDraw();
  }

  function antOpen(radioId) {
    const pop = $("#st-ant-pop");
    antPop.open = !!radioId;
    antPop.radio = radioId || null;
    antPop.sig = "";
    pop.hidden = !antPop.open;
    const btn = document.querySelector("#rig-bar .rb-rig.focus .rb-ant");
    if (btn) btn.setAttribute("aria-expanded", String(antPop.open));
    if (!antPop.open) return;
    antDraw();
    const r = (btn || $("#rig-bar")).getBoundingClientRect(), w = Math.min(440, innerWidth - 16);
    pop.style.width = `${w}px`;
    pop.style.left = `${Math.max(8, Math.min(r.left, innerWidth - w - 8))}px`;
  }

  function antDraw() {
    const pop = $("#st-ant-pop");
    const r = radios.find((x) => x.id === antPop.radio);
    const v = antView(r);
    if (!v) { antOpen(null); return; }
    const cached = stationOffline();
    const sig = JSON.stringify([cached, v]);
    if (sig === antPop.sig) return;           // redrawn only when what it shows changed
    antPop.sig = sig;
    const el = (tag, cls, text) => {
      const e = document.createElement(tag);
      if (cls) e.className = cls;
      if (text != null) e.textContent = text;
      return e;
    };
    pop.textContent = "";
    const head = el("div", "sb-head");
    head.append(el("span", "", `Antenna · ${r.name}`));
    const close = el("button", "chip chip-mini", "Close");
    close.type = "button";
    close.onclick = () => antOpen(null);
    head.append(close);
    pop.append(head);
    if (cached) pop.append(el("div", "ap-warn", "Switch and model cached · station offline"));
    pop.append(el("div", `ap-now${v.unknown ? " unknown" : ""}`, v.unknown
      ? "UNKNOWN: say which antenna the switch is on. Until then no QSO is stamped."
      : `${v.auto ? "Assumed: the" : "On the"} ${v.label}${v.since ? ` since ${v.since.slice(0, 16).replace("T", " ")} UTC` : ""}`));
    if (v.follows) pop.append(el("div", "hint", v.auto
      ? "Picked from the band; the switch can't be read. Is it on another? Say so here: that lasts until the next band change."
      : "A band change picks that band's usual antenna again."));
    if (v.note) pop.append(el("div", "ap-warn", v.note));
    const opts = el("div", "ap-opts");
    opts.setAttribute("role", "group");
    opts.setAttribute("aria-label", "The antenna the switch is on");
    for (const o of v.options) {
      const b = el("button", `chip${o.on ? " on" : ""}`, o.label);
      b.type = "button";
      b.setAttribute("aria-pressed", String(o.on));
      b.disabled = cached;
      b.title = cached ? "Station offline" : o.on ? (v.auto ? "Assumed from the band" : "The switch is here now")
        : `I switched the ${r.name} to the ${o.label}${v.band && !o.works ? ` (not listed for ${v.band})` : ""}`;
      b.onclick = () => {
        if (o.on) return;
        if (stationOffline()) { toast("Not connected to the station: nothing changed.", "warn"); return; }
        ws.send(JSON.stringify({ t: "antenna_set", radio: r.id, antenna: o.id }));
      };
      opts.append(b);
    }
    pop.append(opts);
    if (!v.unknown && v.band && !v.bandOk) {
      pop.append(el("div", "ap-warn", `The ${v.label} isn't listed for ${v.band}: ${offBandLog(v)}.`));
    }
    // The antenna compass (2026-12-21): the model's whole patterns, a page
    // of its own (GET compass/data), opened on this radio's band.
    if (antennas?.compass) {
      const q = new URLSearchParams();
      if (v.band) q.set("band", v.band);
      if (token) q.set("token", token);
      const link = el("a", "chip chip-mini ap-compass", "Open the antenna compass");
      link.href = `compass${q.toString() ? `?${q}` : ""}`;
      link.target = "_blank";
      link.rel = "noopener";
      link.title = "Every antenna's modeled pattern on a compass rose, by band and elevation";
      pop.append(link);
    }
    const a = v.advice;
    pop.append(el("div", "sb-head", `Model's pick${v.band ? ` · ${v.band}` : ""}`));
    if (a.note || a.confidence) {
      pop.append(el("div", "ap-conf", `${(a.confidence || "modeled").toUpperCase()}: ${a.note || "not yet confirmed on air"}`));
    }
    if (a.state !== "ok") {
      pop.append(el("div", "sb-clear", a.why || "No advice."));
      return;
    }
    if (a.notModeled.length) {
      pop.append(el("div", "ap-warn", `Not modeled on ${v.band}: the ${a.notModeled.join(", the ")}. ` +
        `Picks marked "only" are the one antenna modeled, not a comparison.`));
    }
    for (const k of a.kinds) {
      const row = el("div", "ap-kind");
      row.append(el("div", "ap-kind-name", `${k.kind === "dx" ? "DX" : "Regional"}${k.desc ? ` · ${k.desc}` : ""}`));
      const grid = el("div", "ap-secs");
      for (const s of k.sectors) {
        const c = el("div", `ap-sec${s.differs ? " differs" : ""}${s.pick === "either" ? " either" : ""}`);
        c.append(el("small", "", `${s.from}°`));
        c.append(el("b", "", s.pick === "either" ? "≈" : s.pick.slice(0, 4).toUpperCase()));
        c.append(el("small", "", s.only ? "only" : s.margin == null ? "–" : s.margin.toFixed(1)));
        c.title = `${s.from}–${s.to}°: ${s.pick === "either" ? "either antenna (within the margin)"
          : `the ${s.pickLabel}`}${s.only ? " (the only antenna modeled here)" : s.margin == null ? "" : ` by ${s.margin.toFixed(1)} dB`}${s.differs ? " (not the one on now)" : ""}`;
        grid.append(c);
      }
      row.append(grid);
      pop.append(row);
    }
    const legend = el("div", "ap-legend", `Bearing from here, 30° sectors; dB is the pick's margin. ` +
      `Outlined: the other antenna is modeled better there.${a.generated ? ` Model of ${a.generated.slice(0, 10)}.` : ""}`);
    pop.append(legend);
  }

  // ---------- Companion (#/home/companion, 2026-12-19)
  //
  // A narrow window beside the program running the contact: which radio the
  // station acts on, and where CAT goes. The focus radio's own port and the
  // shared port are two destinations: the shared one takes a NEW client to
  // the radio the station put there (station.py primary(): the one connected
  // longest), and the focus never moves it. Nothing here sends: Use is
  // setFocus, the bar's own; every reading comes from the sockets this page
  // already has. static/ui/companion.js decides, static/companion.js draws.
  const COMPANION = "home/companion";
  const cpView = companionView.create();

  // Companion's own reading of a radio socket (2026-12-19). l.S is merged
  // across sockets and kept for other features; this is only what the
  // current socket said since its hello, so a field from an earlier socket
  // never stands as proof (a tx: true from a socket that closed, say).
  function takeInstrument(l, w, m) {
    if (w !== l.ws) return;
    if (m.t === "hello") l.instrument = { ...(m.state || {}) };
    else if (m.t === "state" && l.helloWs === w && l.instrument) Object.assign(l.instrument, m.d);
  }
  function instrumentState(l) {
    const s = l?.ws?.readyState === 1 && l.helloWs === l.ws ? l.instrument : null;
    if (!s || s.connected === false) return { phase: "TX unknown", data: null, off: !!s?.radio_off,
      why: s?.radio_off ? "The radio is switched off" : s ? "The radio isn't answering its server" : "" };
    return { phase: s.tx === true ? "ON AIR" : s.tx === false ? "RX" : "TX unknown", data: s, why: "" };
  }
  // The focus radio's readings for the view, each with its unit; absent: none.
  function companionInst(f) {
    const l = f?.present ? live[f.id] : null;
    const st = f?.present ? instrumentState(l) : { phase: "TX unknown", data: null, why: "" };
    const d = st.data;
    if (!d || !d.freq) return { phase: st.phase, why: st.why || (f?.present && !d ? "Waiting for the radio" : "") };
    const s = fmtFreq(d.freq), cut = s.lastIndexOf(".");
    const band = bandOf(d.freq);
    const tx = st.phase === "ON AIR";
    let pct = 0, level = null;
    if (tx && Number.isFinite(d.po)) {
      pct = poPct(d.po);
      level = `${Math.round((pct / 100) * (l?.cfg?.caps?.max_watts || 100))} W`;
    } else if (!tx && Number.isFinite(d.smeter)) {
      pct = (d.smeter / 241) * 100;
      level = sUnits(d.smeter).text;
    }
    return { phase: st.phase, why: st.why, tx, main: s.slice(0, cut), fine: s.slice(cut), pct, level, band: band ? `${band.n}m` : null,
      bandMode: [band ? band.label || `${band.n} m` : "", d.mode ? `${d.mode}${d.data ? "-D" : ""}` : ""].filter(Boolean).join(" · ") };
  }
  // The spectrum: shown only from a frame on the current socket, newer than
  // MiniScope.live's 5 s; clock() re-checks each second, so a feed that stops
  // is said even when no frame comes to say it.
  function companionScope(f) {
    const l = f?.present ? live[f.id] : null, s = f ? mission.scopes[f.id] : null;
    const cur = !!l && l.ws?.readyState === 1 && l.helloWs === l.ws;
    if (!f || !f.present) return { id: null, note: "" };
    if (cur && l.frameWs === l.ws && s?.at && s.live) return { id: f.id, note: "" };
    if (cur && l.frameWs === l.ws) return { id: null, note: "Spectrum stopped" };
    if (cur && l.cfg?.caps?.scope === false) return { id: null, note: "No RF spectrum" };
    return { id: null, note: "Waiting for RF spectrum" };
  }
  // mission.js's canvas into Companion's slot, or out of it: another radio's
  // canvas is taken out (its owner keeps it), never destroyed.
  function companionMountScope(id) {
    const slot = cpView.scopeSlot();
    if (!slot) return;
    const s = id ? mission.scopes[id] : null, want = s?.el || null;
    for (const c of [...slot.children]) if (c !== want) c.remove();
    if (want && want.parentNode !== slot) { slot.append(want); s.dirty = true; }
    slot.hidden = !want;
  }

  // Where the station was heard (slice 03): the Rose add-on's own Heard
  // snapshot (RRUI.readHeard, static/addons/rose.js), counted with its own
  // RRUI.roseView for the focus radio's band, every mode, this UTC hour and
  // the 23 before. Only a snapshot installed on the current station socket
  // counts: after a reconnect the old one waits for the new hello's.
  let heardTrust = false;
  const heardMemo = { heard: null, band: null, hour: "", view: null };
  function heardSource() {
    const d = addons.list().find((x) => x.name === "rose");
    if (!d) return { state: "absent" };
    if (d.error) return { state: "error", why: d.error };
    if (!d.on) return { state: "off" };
    const h = globalThis.RRUI?.readHeard?.();
    if (!h) return { state: "loading" };
    if (h.helper === "failed") return { state: "error", why: "The rose's drawing code didn't load" };
    if (!h.ready) return { state: "loading" };
    return { state: "ok", heard: h.heard, reason: h.reason, stale: !heardTrust || !hailed.synced };
  }
  function companionReports(band) {
    const src = heardSource();
    const fn = globalThis.RRUI;
    if (!fn?.companionHeard) return { heard: { state: "unavailable", title: "Heard you · 24 h", peak: "Reports unavailable",
      source: "PSKReporter · station-wide", caveat: "", sectors: [] }, href: null };
    let view = null;
    if (src.state === "ok" && src.heard && band && !src.stale) {
      const hour = new Date().toISOString().slice(0, 13);
      if (heardMemo.heard !== src.heard || heardMemo.band !== band || heardMemo.hour !== hour) {
        Object.assign(heardMemo, { heard: src.heard, band, hour, view: fn.companionRose({ heard: src.heard, band, now: new Date() }) });
      }
      view = heardMemo.view;
    }
    const d = addons.list().find((x) => x.name === "rose");
    return { heard: fn.companionHeard({ src, band, view }), href: d?.on && !d.error && document.getElementById("view-addon-rose") ? "#/rose" : null };
  }
  // The switch the operator last recorded for the focus radio, and apart
  // from it the model's estimate: antennas.py's view through
  // RRUI.antennaAdvice, as the rig bar's chip has it. null: no switch here.
  function companionAntenna(f) {
    if (!f?.present) return null;
    const r = radios.find((x) => x.id === f.id);
    const v = antView(r);
    if (!v) return null;
    const at = v.since ? Date.parse(v.since) / 1000 : NaN;
    const now = v.unknown ? "Switch unknown" : `${v.label}${Number.isFinite(at) ? ` · ${ago(at)}` : ""}`;
    const warn = !v.unknown && v.band && !v.bandOk ? `Not listed for ${v.band}: ${offBandLog(v)}` : "";
    const a = v.advice, rows = [];
    if (a.state === "ok") {
      for (const k of a.kinds) {
        for (const s of k.sectors) {
          const alts = v.options.filter((o) => o.id !== s.pick && s.pick !== "either").map((o) => o.label);
          rows.push(`${k.kind === "dx" ? "DX" : "Regional"} ${s.from}–${s.to}°: ` +
            (s.pick === "either" ? "either antenna, within the margin" : `${s.pickLabel}${s.only ? " (the only one modeled)" : s.margin == null ? "" : ` by ${s.margin.toFixed(1)} dB`}`) +
            (alts.length && !s.only ? ` · also ${alts.join(", ")}` : ""));
        }
      }
    } else rows.push(a.why || "No estimate");
    return { now, unknown: v.unknown, warn, conf: (a.confidence || "").toUpperCase(),
      note: a.note || (a.state === "ok" ? "Modeled, not measured on the air" : ""), rows };
  }

  // The direction summary for the Shack and the Wall (slice 06): Companion's
  // own Heard model (companionReports) as one line, so no second count
  // exists. null where there is nothing to say: no Rose module here, Rose
  // switched off, or no focus radio.
  function directionSummary() {
    const src = heardSource();
    if (src.state === "absent" || src.state === "off") return null;
    const r = present().find((x) => x.id === focusId());
    if (!r) return null;
    const inst = companionInst({ id: r.id, name: r.name, present: true });
    const rep = companionReports(inst.band || null);
    const h = rep.heard;
    return { state: h.state, text: `${h.title}: ${h.peak}`, source: h.source, href: rep.href };
  }
  function drawDirection() {
    const el = $("#mc-dir");
    if (!el) return;
    let d = null;
    try { d = directionSummary(); } catch (e) { console.warn("Shack: direction", e); }
    el.hidden = !d;
    if (!d) return;
    const t = `${d.text} · ${d.source}`;
    const tx = el.querySelector(".mc-dir-text");
    if (tx.textContent !== t) tx.textContent = t;
    el.dataset.state = d.state;
    el.querySelector(".mc-dir-rose").hidden = !d.href;
  }

  function companionModel() {
    const fn = globalThis.RRUI?.companionRoute;
    const pref = focusPref();
    const rt = fn ? fn({ radios, preferredId: pref, sharedPort: hailed.port, synced: hailed.synced })
      : { focusId: focusId(), fallback: false, fixed: null, remote: null, shared: null, targetId: null, different: false };
    const names = Object.fromEntries(radios.map((r) => [r.id, r.name]));
    const words = globalThis.RRUI?.companionWords
      ? RRUI.companionWords(rt, names, pref, hailed.synced)
      : { focus: names[rt.focusId] || null, fixed: "Fixed port unknown", shared: "Shared destination unknown", kept: "" };
    const f = radios.find((r) => r.id === rt.focusId) || null;
    const linkDown = stationOffline();
    const status = linkDown ? "No link to the station: CAT routes and reports are not current"
      : !present().length ? "No HF radio connected" : "";
    const others = radios.filter((r) => r.id !== rt.focusId).map((r) => {
      const st = r.present ? instrumentState(live[r.id]) : { phase: "", data: null };
      const S = st.data || {};
      return { id: r.id, name: r.name, present: !!r.present, tx: st.phase === "ON AIR",
        reading: !r.present ? "offline" : st.phase === "ON AIR" ? `ON AIR · ${fmtFreq(S.freq)}` : st.why ? (st.off ? "off" : "no answer")
          : S.freq ? fmtFreq(S.freq) : "" };
    });
    // The focus radio's STOP TX state, from the bar's own reading of it.
    const sw = f ? stopWord(f) : { k: "none" };
    const stop = { keyed: "STOP TX latched but still keyed: check the radio", stopped: "STOP TX latched · Resume is on its page",
      pending: `STOP TX ${sw.text}`, expired: "STOP TX not delivered (expired)", restarted: "No longer stopped (its server restarted)" }[sw.k] || "";
    const fv = f ? { id: f.id, name: f.name, present: !!f.present } : null;
    const inst = companionInst(fv);
    let reports;
    try { reports = companionReports(inst.band || null); } catch (e) {
      console.warn("Companion: reports", e);
      reports = { heard: { state: "unavailable", title: "Heard you · 24 h", peak: "Reports unavailable", source: "PSKReporter · station-wide",
        caveat: "", sectors: [] }, href: null };
    }
    let antenna = null;
    try {
      antenna = companionAntenna(fv);
      if (antenna) antenna.cached = linkDown;
    } catch (e) { console.warn("Companion: antenna", e); }
    return { route: rt, words, status, statusLevel: linkDown ? "alarm" : status ? "warn" : "",
      focus: fv, inst, scope: companionScope(fv), locked: tuneLocked(),
      stop, stopLevel: sw.k === "keyed" || sw.k === "expired" ? "alarm" : stop ? "warn" : "", others, use: setFocus,
      heard: reports.heard, roseHref: reports.href, antenna, openAnt: () => { if (fv?.present) antOpen(fv.id); } };
  }

  // Once a frame, with the rig bar (renderBar), and only while it is shown;
  // the canvas is re-claimed every time (the Shack's redraw moves it).
  function drawCompanion() {
    if (route() !== COMPANION) return;
    const m = companionModel();
    companionMountScope(m.scope.id);
    cpView.update(m);
  }
  // A change only Companion shows (a first frame, a socket closing, the
  // clock): one draw in the next frame, none while it is hidden.
  let cpQueued = false;
  function companionChanged() {
    if (cpQueued || route() !== COMPANION) return;
    cpQueued = true;
    requestAnimationFrame(() => { cpQueued = false; drawCompanion(); });
  }

  // ---------- STOP TX for every HF radio (UX plan PR 1b, 2026-11-19)
  //
  // One button sends the radio page's own {t: "tx_stop"} on each radio's
  // socket (the station proxies it; server.py handles it as from that page).
  // Targets are the configured HF radios only, present or not; the packet
  // hub's Off means something else (plan D1). Sending proves nothing: the
  // station accepts the socket before the radio does, so a radio counts as
  // stopped only when its *current* socket said so (a hello, config or
  // tx_stop with a non-null tx_stopped). A closed socket makes it unknown.
  //
  // A press is also an intent per radio, kept in localStorage so a reload or
  // a radio that was down still gets it (plan D2): on each fresh hello a live
  // intent re-sends until the radio confirms. It ends on that confirmation,
  // on a Resume, on Cancel here, or after STOP_INTENT_TTL_S; an expired one
  // shows as not delivered and never re-sends, so an old press cannot undo
  // a later deliberate Resume. A radio whose latch vanishes (its server
  // restarted: the latch is process memory) is reported, never re-stopped.
  const STOP_INTENT_KEY = "rr-stop-intent";
  const STOP_INTENT_TTL_S = 600;
  const latch = {};               // radio id -> {ws, stopped, sent, fail}: what its current socket said
  const wasStopped = {};          // radio id -> true: this page has seen it latched
  const unstopped = {};           // radio id -> "resumed" | "restarted": was stopped, is not now
  let stopMem = {};               // the intents when localStorage is off
  let stopTimer = 0;

  // A test hook may shorten the TTL (never lengthen it): rr-stop-ttl-s.
  function stopTtlMs() {
    let t = NaN;
    try { t = Number(localStorage.getItem("rr-stop-ttl-s")); } catch { /* storage off */ }
    return (t > 0 && t < STOP_INTENT_TTL_S ? t : STOP_INTENT_TTL_S) * 1000;
  }
  function intents() {
    try {
      const v = JSON.parse(localStorage.getItem(STOP_INTENT_KEY) || "{}");
      return v && typeof v === "object" ? v : {};
    } catch { return { ...stopMem }; }
  }
  function saveIntents(v) {
    stopMem = v;
    try {
      if (Object.keys(v).length) localStorage.setItem(STOP_INTENT_KEY, JSON.stringify(v));
      else localStorage.removeItem(STOP_INTENT_KEY);
    } catch { /* storage off: this page only */ }
  }
  const intentLive = (it) => !!it && Date.now() - it.at < stopTtlMs();
  function endIntent(id) {
    const v = intents();
    if (id in v) { delete v[id]; saveIntents(v); }
  }

  // Send this radio a live intent's STOP TX if its current socket has said
  // it is not latched.
  function deliverStop(id) {
    const k = latch[id];
    if (intentLive(intents()[id]) && k && !k.stopped) sendStop(id);
  }
  // One radio's STOP TX on its current socket, once that socket's hello is in.
  // A throw here must not keep the message from the radios after it.
  function sendStop(id) {
    const k = latch[id];
    if (!k || live[id]?.ws !== k.ws || k.ws.readyState !== 1) return;
    try {
      k.ws.send(JSON.stringify({ t: "tx_stop" }));
      k.sent = true;
    } catch { /* this socket is going; its next hello re-sends a live intent */ }
  }

  // What socket `w` says about radio `id`'s latch. fresh: its hello (a new
  // socket, so a new chance to deliver a live intent). Nothing a socket says
  // before its hello counts.
  function stopHeard(id, w, stopped, fresh) {
    const prev = latch[id];
    if (!fresh && prev?.ws !== w) return;
    latch[id] = { ws: w, stopped, sent: !fresh && !!prev.sent, fail: (!fresh && prev.fail) || "" };
    const rn = radios.find((x) => x.id === id)?.name || id;
    if (stopped && !wasStopped[id]) wall.note(`${rn}: STOP TX latched`, "warn");
    else if (!stopped && wasStopped[id]) wall.note(`${rn}: no longer stopped${fresh ? " (its server restarted)" : " (resumed)"}`, "warn");
    if (stopped) {
      wasStopped[id] = true;
      delete unstopped[id];
      endIntent(id);                               // confirmed: the intent is done
    } else if (wasStopped[id]) {
      // Stopped before and not now: a Resume on this socket, or a hello from a
      // radio server that restarted. Reported; never re-stopped by the page.
      wasStopped[id] = false;
      unstopped[id] = fresh ? "restarted" : "resumed";
      if (!fresh) endIntent(id);                   // a Resume ends any intent
      else deliverStop(id);                        // only a press made since then re-sends
    } else if (fresh) deliverStop(id);
    renderBar();
  }

  function stopAll() {
    const now = Date.now(), v = intents();
    for (const r of radios) { v[r.id] = { at: now }; delete unstopped[r.id]; }
    saveIntents(v);
    // Every reachable radio gets it, latched or not: a second STOP TX unkeys
    // again (server.py tx_stop "again"). The rest get it on their next hello.
    for (const r of radios) sendStop(r.id);
    renderBar();
  }

  function cancelStop() {
    saveIntents({});
    for (const id of Object.keys(unstopped)) delete unstopped[id];
    renderBar();
  }

  // One radio's stop state: {k, text}. k: keyed | stopped | expired |
  // pending | offline | unknown | resumed | restarted | none.
  function stopWord(r) {
    const it = intents()[r.id], k = latch[r.id], S = live[r.id]?.S || {};
    const known = r.present && k && live[r.id]?.ws === k.ws;
    if (known && k.stopped) {
      return S.tx ? { k: "keyed", text: "LATCHED BUT STILL KEYED: check the radio" } : { k: "stopped", text: "stopped" };
    }
    const where = !r.present ? "offline" : !known ? "unknown" : "";
    if (it && !intentLive(it)) return { k: "expired", text: "not delivered (expired)" };
    if (it) return { k: "pending", text: `not reached${where ? ` (${where})` : k?.sent ? " yet" : ""}` };
    if (where) return { k: where, text: where };
    if (unstopped[r.id] === "restarted") return { k: "restarted", text: "no longer stopped (its server restarted)" };
    if (unstopped[r.id] === "resumed") return { k: "resumed", text: "resumed" };
    return { k: "none", text: "not stopped" };
  }

  function stopEl() {
    const d = document.createElement("div");
    d.className = "rb-stop";
    d.innerHTML = `<span class="rb-stop-state" role="status" aria-live="polite" hidden></span>` +
      `<button type="button" class="rb-stop-cancel" hidden>Cancel</button>` +
      `<button type="button" class="rb-stop-btn" title="STOP TX on every HF radio: unkey, stop and disarm Winlink, ` +
      `and refuse every new transmission until each is resumed on its own page. Not the packet hub.">` +
      `STOP TX <small>all HF</small></button>`;
    d.querySelector(".rb-stop-btn").onclick = stopAll;
    d.querySelector(".rb-stop-cancel").onclick = cancelStop;
    return d;
  }

  function fillStop(d) {
    if (!d) return;
    const v = intents(), ws = radios.map((r) => ({ r, ...stopWord(r) }));
    const latched = ws.filter((x) => x.k === "stopped" || x.k === "keyed");
    const keyed = ws.filter((x) => x.k === "keyed");
    const anyIntent = radios.some((r) => v[r.id]);
    const restarted = ws.some((x) => x.k === "restarted");
    // A radio seen latched whose socket is gone stays in view as unknown.
    const lost = ws.some((x) => wasStopped[x.r.id] && (x.k === "unknown" || x.k === "offline"));
    let state = "", text = "";
    if (keyed.length) {
      state = "keyed";
      text = keyed.map((x) => `${x.r.name}: LATCHED BUT STILL KEYED: check the radio`).join(" · ");
      const rest = ws.filter((x) => x.k !== "keyed" && x.k !== "stopped");
      if (rest.length) text += " · " + rest.map((x) => `${x.r.name} ${x.text}`).join(" · ");
    } else if (ws.length && latched.length === ws.length) {
      state = "all";
      text = "TX STOPPED";
    } else if (latched.length || anyIntent || restarted || lost) {
      state = latched.length ? "partial" : "none";
      text = (latched.length || !anyIntent ? "" : "STOP TX reached no radio: ") +
        ws.filter((x) => latched.length || x.k !== "none").map((x) => `${x.r.name} ${x.text}`).join(" · ");
    }
    const fails = ws.filter((x) => latch[x.r.id]?.fail && (x.k === "stopped" || x.k === "keyed"))
      .map((x) => `${x.r.name}: ${latch[x.r.id].fail}`);
    if (fails.length) text += (text ? " · " : "") + fails.join(" · ");
    const el = d.querySelector(".rb-stop-state");
    if (el.textContent !== text) el.textContent = text;
    el.hidden = !text;
    el.dataset.state = state;
    el.title = state === "all" ? "Every HF radio reports STOP TX latched. Resume each on its own page." : text;
    d.classList.toggle("bad", state === "keyed" || !!fails.length || ws.some((x) => x.k === "expired" || x.k === "restarted"));
    d.classList.toggle("all", state === "all");
    // Cancel ends pending intents; with only expired ones (or a lost latch
    // to acknowledge) it dismisses them.
    const c = d.querySelector(".rb-stop-cancel");
    const pending = ws.some((x) => x.k === "pending");
    c.hidden = !(anyIntent || restarted);
    c.textContent = pending ? "Cancel" : "Dismiss";
    c.title = pending ? "Stop re-sending STOP TX to the radios not reached yet (nothing is resumed)"
      : "Clear the notes on STOP TX here (nothing is sent)";
    // Re-draw when the next live intent expires.
    clearTimeout(stopTimer);
    const ttl = stopTtlMs();
    const next = Math.min(...radios.map((r) => v[r.id]).filter(intentLive).map((it) => it.at + ttl - Date.now()));
    if (Number.isFinite(next)) stopTimer = setTimeout(renderBar, Math.max(0, next) + 50);
  }

  // ---------- the Shack (the home view)
  //
  // One look: what is on the air (with Release TX), what needs you (unread
  // mail and messages, an outbox waiting, a listen window asking if you're
  // there, something offline), then every radio and service live, in the tab
  // bar's groups. A card opens its tab; keys 1-9 open the cards in order, 0
  // comes back here.

  const home = () => route() === "home";
  const keyed = [];               // hrefs of the cards in order: keys 1-9
  let wlCounts = null, wlCountsAt = 0, wlCountsBusy = false;
  let homeQueued = false, homeLast = 0;

  // Redraw the Shack at most ~3 times a second (an S-meter moves often).
  function homeChanged() {
    if (!home() || homeQueued) return;
    homeQueued = true;
    setTimeout(() => { homeQueued = false; homeLast = Date.now(); renderCards(); },
      Math.max(0, 330 - (Date.now() - homeLast)));
  }

  async function refreshWlCounts(force) {
    if (!wlOn || wlCountsBusy || (!force && Date.now() - wlCountsAt < 60_000)) return;
    wlCountsBusy = true;
    try { wlCounts = await winlink.counts(); } finally { wlCountsBusy = false; wlCountsAt = Date.now(); }
    homeChanged();
    attentionChanged();
  }

  const ago = (t) => {
    const s = Math.max(0, Date.now() / 1000 - t);
    return s < 90 ? "just now" : s < 5400 ? `${Math.round(s / 60)} min ago` : `${Math.round(s / 3600)} h ago`;
  };
  const OPEN_RE = /^\s*Open( the radio)?\s*→\s*$/;

  // A radio's state into its instruments: the trace's level (S-meter, or
  // power on the air) and the scope's tuned-frequency marker.
  function instruments(id, S) {
    const tr = mission.traceOf(id), sc = mission.scopeOf(id);
    tr.tx = sc.tx = !!S.tx;
    tr.cur = S.tx ? clamp(poPct(S.po || 0) / 100, 0, 1) : clamp((S.smeter || 0) / 241, 0, 1);
    if (sc.freq !== S.freq) { sc.freq = S.freq || 0; sc.dirty = true; }
  }

  // A tag that says nothing the card's look doesn't (2026-11-23): its state
  // word (on, off, ok, idle, quiet, linked, syncing) or a zero count ("0
  // joined"). Seven pills in capitals on one screen made every card shout;
  // a tag now appears only when it is news: ON AIR, held, a count.
  const quietTag = (t) => !t || /^(on|off|ok|idle|quiet|linked|syncing)$/i.test(t) || /^0\b/.test(t);

  // {title, full (the long title, on hover), icon, wide, state ok|off|tx|warn, tag, big, sub, meter: {pct, text, tx, scale},
  //  scope: radio id, lines: [html], href}
  function card(c) {
    const el = document.createElement("div");
    el.className = `st-card mc-card ${c.state}${c.wide ? " mc-wide" : ""}`;
    if (c.href) {
      el.dataset.href = c.href;
      el.tabIndex = 0;
      el.setAttribute("role", "link");
      keyed.push(c.href);
      if (keyed.length <= 9) el.dataset.key = keyed.length;
      el.title = `Open ${c.full || c.title}${el.dataset.key ? ` (key ${el.dataset.key})` : ""}`;
    }
    const dot = { ok: "ok", tx: "tx", warn: "warn" }[c.state] || "off";
    const tag = quietTag(c.tag) ? "" : c.tag;
    el.innerHTML = `<div class="st-card-head">${mission.icon(c.icon)}<i class="st-dot ${dot}"></i><b${c.full ? ` title="${esc(c.full)}"` : ""}>${esc(c.title)}</b>` +
      (tag ? `<span class="mc-tag ${c.state}">${esc(tag)}</span>` : "") +
      (el.dataset.key ? `<kbd class="mc-key">${el.dataset.key}</kbd>` : "") + `</div>` +
      (c.big ? `<div class="mc-big">${c.big}${c.sub ? ` <small>${c.sub}</small>` : ""}</div>` : "") +
      (c.scope ? `<div class="mc-scope-slot" data-scope="${esc(c.scope)}"></div>` : "") +
      (c.meter ? `<div class="mc-meter${c.meter.tx ? " tx" : ""}"><i style="width:${clamp(c.meter.pct, 0, 100).toFixed(0)}%"></i>` +
        `<span>${esc(c.meter.text)}</span>${c.meter.scale ? `<div class="mc-scale">${c.meter.scale.map(([p, t]) =>
          `<em style="left:${p}%">${t}</em>`).join("")}</div>` : ""}</div>` : "") +
      (c.scope ? `<div class="mc-trace-slot" data-trace="${esc(c.scope)}" title="The last two minutes: signal, red where it transmitted"></div>` : "") +
      (c.lines || []).filter((l) => l && !OPEN_RE.test(l)).map((l) => `<div class="st-card-line">${l}</div>`).join("");
    return el;
  }

  // VARA HF's label follows its backend (plan winlink-mercury 2.7): a host
  // with Mercury set up names both; one without (no vara_backend) as before.
  const varaLabel = (r) => (r.vara_backend === "mercury" ? "Mercury HF"
    : r.vara_backend === "xara" ? "VARA HF (xara)" : "VARA HF");

  function radioCard(r) {
    const S = live[r.id]?.S || {};
    const ports = r.remote ? `on the <code>${esc(r.remote)}</code> station`
      : `rigctl <code>${r.rigctl}</code>${r.shared && (sharedPort ?? 0) > 0 ? ` and the shared <code>${sharedPort ?? 0}</code>` : ""}`;
    const lane = r.winlink ? `Winlink over ${(r.modems || ["ardop"]).map((m) => (m === "varahf" ? varaLabel(r) : "ARDOP")).join(" and ")}` : "";
    // Its ports and lane on one line (UX plan PR 3b, 2026-11-19): two lines
    // under the trace were the card's dead space, and the Shack has to
    // fit one screen.
    const line = [ports, lane].filter(Boolean).join(" · ");
    if (!S.freq) return { title: r.name, icon: "radio", wide: true, state: "ok", big: "…", lines: [line], href: `#/${r.id}` };
    // Its server is up and the radio isn't answering it (2026-11-29): what
    // the server last had is not what the radio is doing, and an app on
    // rigctl can still move that dial and key it. The card drew it as live,
    // a frequency and a full S-meter, while the rig bar said "no answer".
    // No frequency in the big digits, no meter, no scope: said, with the
    // last dial as what it is.
    if (S.connected === false) {
      return { title: r.name, icon: "radio", wide: true, state: S.radio_off ? "off" : "warn", tag: S.radio_off ? "off" : "no answer",
        lines: [`${S.radio_off ? "The radio is switched off" : "The radio isn't answering its server"} <span class="mc-dim">· last dial ${esc(fmtFreq(S.freq))}</span>`, line], href: `#/${r.id}` };
    }
    const band = bandOf(S.freq);
    const tx = !!S.tx;
    const watts = Math.round((poPct(S.po || 0) / 100) * (S.max_watts || 100));
    const su = sUnits(S.smeter || 0);
    return { title: r.name, icon: "radio", wide: true, scope: r.id, state: tx ? "tx" : "ok", tag: tx ? "ON AIR" : "",
      big: `<span class="mc-f">${fmtFreq(S.freq)}</span>`,
      sub: esc(`${S.mode || ""}${S.data ? "-D" : ""}${band ? ` · ${band.label || `${band.n} m`}` : ""}`),
      meter: tx ? { pct: poPct(S.po || 0), text: `${watts} W`, tx: true }
        : { pct: ((S.smeter || 0) / 241) * 100, text: su.text, scale: S_SCALE },
      lines: [line], href: `#/${r.id}` };
  }

  // S-meter ticks (raw 0..241: S9 = 120, +60 dB = 241).
  const S_SCALE = [[(40 / 241) * 100, "3"], [(80 / 241) * 100, "6"], [(120 / 241) * 100, "9"],
    [(160 / 241) * 100, "+20"], [(201 / 241) * 100, "+40"]];

  function winlinkCard() {
    const w = winlink.summary();
    const n = wlCounts;
    const mail = n ? `Inbox ${n.inbox}${n.unread ? ` · <span class="mc-hot">${n.unread} unread</span>` : ""} · Outbox ${n.outbox}` : "";
    const state = wlArmed ? "tx" : w.off || w.blocked || w.ask ? "warn" : "ok";
    return { title: "Winlink", icon: "mail", state, tag: wlArmed ? "SESSION" : w.listening ? "LISTENING" : w.off ? "off" : "",
      big: "", lines: [esc(w.text || "Idle"), mail], href: "#/winlink" };
  }

  function meshCard() {
    const m = mesh.summary();
    if (!meshConnected) return { title: "Mesh", icon: "mesh", state: "off", tag: "not connected", lines: ["Meshtastic node not connected"], href: "#/mesh" };
    const down = meshDown.length ? `${meshDown.join(", ")} not connected` : "";
    return { title: "Mesh", icon: "mesh", state: down ? "warn" : "ok", tag: down || (meshUnread ? `${meshUnread} new` : ""),
      big: `${m.day} <small>heard today · ${m.live} in 15 min</small>`,
      lines: [m.last ? `<span class="mc-who">${esc(m.last.who)}</span> ${esc(m.last.text.slice(0, 60))}` +
        ` <span class="mc-dim">${esc(ago(m.last.t))}</span>` : "No messages yet", ...(down ? [esc(down)] : [])], href: "#/mesh" };
  }

  // What is transmitting now: HF radios (with Release TX), a Winlink
  // session, an add-on on the air (the UV-PRO).
  function renderAir() {
    const el = $("#mc-air");
    el.innerHTML = "";
    const on = [], unknown = [], silent = [];
    for (const r of present()) {
      const l = live[r.id], S = l?.S;
      // A radio's TX is known only from its current socket's hello on
      // (2026-11-23, bug bash): before it, or after that socket closed, it
      // was read from an empty or stale state and drawn as "Nothing on the air".
      if (!l?.helloWs) { unknown.push(r.name); continue; }
      // Nor from a radio that isn't answering its server (2026-11-29): the
      // server's tx is what an app last asked for, not what the radio did.
      if (S?.radio_off) continue;         // it refuses everything: switched off, so not on the air (2026-12-23)
      if (S?.connected === false) { silent.push(r.name); continue; }
      if (S?.tx) on.push({ r, text: `${r.name} · ${fmtFreq(S.freq)} ${S.mode || ""}${S.data ? "-D" : ""}`, href: `#/${r.id}` });
    }
    for (const r of radios) if (!r.present && dropped.has(r.id)) unknown.push(r.name);
    if (wlOn && wlArmed) on.push({ text: `Winlink · ${winlink.summary().text}`, href: "#/winlink" });
    for (const d of addons.list()) {
      const c = addons.card(d.name);
      if (c?.state === "tx") on.push({ text: `${d.label} transmitting`, href: `#/${d.name}` });
    }
    el.classList.toggle("tx", on.length > 0);
    const unk = (unknown.length
      ? `<div class="mc-air-row"><i class="st-dot warn"></i><span><b>Not known</b> for ${esc(unknown.join(", "))}` +
        `<span class="mc-dim"> · no connection to ${unknown.length === 1 ? "its" : "their"} server</span></span></div>` : "") +
      (silent.length
        ? `<div class="mc-air-row"><i class="st-dot warn"></i><span><b>Not known</b> for ${esc(silent.join(", "))}` +
          `<span class="mc-dim"> · ${silent.length === 1 ? "the radio isn't" : "the radios aren't"} answering</span></span></div>` : "");
    if (!on.length && unk) { el.innerHTML = unk; return; }
    if (!on.length) {
      const w = wlOn ? winlink.summary() : null;
      // What the station knows is its own radios (2026-12-12, UX build PR 3):
      // "Nothing on the air" read as a claim about the band. With no radio
      // here at all, say that, not that none is transmitting.
      const none = !present().length;
      el.innerHTML = `<div class="mc-air-row"><i class="st-dot ${none ? "off" : "ok"}"></i><span><b>${none ? "No HF radios connected" : "No HF radios transmitting"}</b>` +
        (w && (w.listening || w.inbound) ? `<span class="mc-dim"> · Winlink: ${esc(w.text)}</span>` : "") + `</span></div>`;
      return;
    }
    for (const o of on) {
      const row = document.createElement("div");
      row.className = "mc-air-row";
      row.innerHTML = `<i class="st-dot tx"></i><a href="${o.href}"><b>ON AIR</b> ${esc(o.text)}</a>`;
      if (o.r) {
        const b = document.createElement("button");
        b.textContent = "Release TX";
        b.title = `Unkey the ${o.r.name} (anyone may unkey)`;
        b.onclick = () => release(o.r.id);
        row.append(b);
      }
      el.append(row);
    }
    if (unk) el.insertAdjacentHTML("beforeend", unk);
  }

  // ---------- what needs you (attention, 2026-11-29)
  //
  // One list, for the Shack's chips and for the bell in the top bar, which is
  // on every view: before, an unread message or a radio that had gone away
  // was said on the Shack only, and anywhere else a notice was a toast that
  // left after four seconds. Each item: {level, text, href, key}. alarm: act
  // now (the page has no link to the station; STOP TX latched and the radio
  // still keyed; a STOP TX that never arrived). warn: something is not as
  // you left it. hot: a message for you. "": waiting on you, no hurry.
  // key names the thing, not its count: 3 unread becoming 4 is the same item.
  //
  // Things that are simply switched off or were never connected are not
  // here: the Shack's Offline chip names them. A radio in this list went
  // away while this page watched it.
  let linkEver = false, linkLostAt = 0, linkTimer = 0;
  const LINK_GRACE_MS = 2500;     // a reconnect inside this is not worth an alarm

  function attentionItems() {
    const out = [];
    const add = (level, text, href, key) => out.push({ level, text, href: href || "", key });
    if (linkEver && linkLostAt && Date.now() - linkLostAt >= LINK_GRACE_MS) {
      add("alarm", "No link to the station: what this page shows is not current", "", "link");
    }
    for (const r of radios) {
      const st = stopWord(r), S = live[r.id]?.S || {}, tab = r.present ? `#/${encodeURIComponent(r.id)}` : "";
      if (st.k === "keyed") add("alarm", `${r.name}: STOP TX is latched but it still reports transmitting`, tab, `keyed:${r.id}`);
      else if (st.k === "expired") add("alarm", `${r.name}: STOP TX was not delivered`, tab, `stop-lost:${r.id}`);
      else if (st.k === "stopped") add("warn", `${r.name}: TX stopped (resume it on its page)`, tab, `stopped:${r.id}`);
      else if (st.k === "restarted") add("warn", `${r.name}: no longer stopped (its server restarted)`, tab, `unstopped:${r.id}`);
      if (!r.present && dropped.has(r.id)) add("warn", `${r.name} went offline`, "", `gone:${r.id}`);
      else if (r.present && S.connected === false && !S.radio_off) add("warn", `${r.name}: its server is up, the radio isn't answering`, tab, `dead:${r.id}`);
    }
    if (wlOn) {
      const w = winlink.summary();
      if (w.ask) add("warn", "Winlink: still there? Confirm to keep listening", "#/winlink", "wl-ask");
      if (w.off) add("warn", "Winlink is switched off", "#/winlink", "wl-off");
      else if (w.blocked) add("warn", "Winlink can't start Pat", "#/winlink", "wl-blocked");
      if (wlCounts?.unread) add("hot", `${wlCounts.unread} unread Winlink message${wlCounts.unread === 1 ? "" : "s"}`, "#/winlink", "wl-unread");
      if (wlCounts?.outbox) add("", `${wlCounts.outbox} in the Winlink outbox`, "#/winlink", "wl-outbox");
    }
    if (meshUnread) add("hot", `${meshUnread} new on Mesh`, "#/mesh", "mesh-unread");
    if (meshOn && meshConnected) for (const label of meshDown) add("warn", `Mesh: ${label} is not connected`, "#/mesh", `mesh-down:${label}`);
    for (const d of addons.list()) {
      // needs, never the badge: a badge may count signals or clients (addons.js tab()).
      const n = Number((addons.tab(d.name) || {}).needs) || 0;
      if (n > 0) add("hot", `${n} new on ${d.label}`, `#/${d.name}`, `addon:${d.name}`);
    }
    return out;
  }

  // The bell: its count, its colour (the worst level in the list), and the
  // panel under it. Drawn only when what it would show changed; asked for
  // from every place the list can change, at most four times a second.
  const ATTN_RANK = { alarm: 3, warn: 2, hot: 1, "": 0 };
  const DESKTOP_KEY = "rr-alerts-desktop";
  const attn = { sig: "", queued: false, last: 0, keys: null, open: false, seenAt: Date.now() };
  let titleBase = document.title;

  function attentionChanged() {
    if (attn.queued) return;
    attn.queued = true;
    setTimeout(() => { attn.queued = false; attn.last = Date.now(); drawAttention(); },
      Math.max(0, 250 - (Date.now() - attn.last)));
  }

  function drawAttention() {
    const bell = $("#st-bell");
    if (!bell) return;
    const items = attentionItems();
    const top = items.reduce((m, it) => (ATTN_RANK[it.level] > ATTN_RANK[m] ? it.level : m), "");
    // Warnings shown since the panel was last open: a dot on the bell.
    const unseen = toast.log.filter((n) => n.level === "warn" && n.at > attn.seenAt).length;
    // Something new in the list (not on the first look, which is the page
    // opening): the bell rings once, and the desktop is told if asked to be.
    const keys = new Set(items.map((it) => it.key));
    const fresh = attn.keys ? items.filter((it) => !attn.keys.has(it.key) && it.level) : [];
    attn.keys = keys;
    if (fresh.length) { ring(bell); desktopAlert(fresh); }
    const sig = JSON.stringify([items, unseen, toast.log.length, attn.open, desktopOn()]);
    if (sig === attn.sig) return;
    attn.sig = sig;
    const n = bell.querySelector(".st-bell-n");
    n.textContent = items.length ? String(items.length) : "";
    n.hidden = !items.length;
    bell.dataset.level = items.length ? top || "info" : unseen ? "note" : "";
    bell.classList.toggle("dot", !items.length && unseen > 0);
    const say = !items.length ? "Nothing needs you" : `${items.length} need${items.length === 1 ? "s" : ""} you: ${items.map((it) => it.text).join("; ")}`;
    bell.title = say + (unseen ? `. ${unseen} warning${unseen === 1 ? "" : "s"} shown since you last looked.` : "") + " (key a)";
    bell.setAttribute("aria-label", bell.title);
    // In front of the title, so the tab says it while another one is in front.
    const t = (items.length ? `(${items.length}) ` : "") + titleBase;
    if (document.title !== t) document.title = t;
    if (attn.open) drawBellPanel(items);
  }

  function ring(bell) {
    bell.classList.remove("ring");
    void bell.offsetWidth;        // restart the animation
    bell.classList.add("ring");
  }

  // Desktop notifications: off until asked for here, and only while this page
  // is not the one in front. They carry this page's own words (a count, a
  // radio's name), never text from the air.
  function desktopOn() {
    try { return localStorage.getItem(DESKTOP_KEY) === "1" && typeof Notification === "function" && Notification.permission === "granted"; } catch { return false; }
  }
  function desktopAlert(fresh) {
    if (!desktopOn() || !document.hidden) return;
    try {
      const nt = new Notification(`${cfg.name || "Station"} · Ranch Radio`, { body: fresh.map((it) => it.text).join("\n"), tag: "rr-attention" });
      nt.onclick = () => { window.focus(); nt.close(); };
    } catch { /* the browser's say: the bell still has it */ }
  }
  async function toggleDesktop() {
    if (desktopOn()) { try { localStorage.removeItem(DESKTOP_KEY); } catch { /* storage off */ } attn.sig = ""; drawAttention(); return; }
    if (typeof Notification !== "function") { toast("This browser has no desktop notifications", "warn"); return; }
    let p = Notification.permission;
    if (p !== "granted") { try { p = await Notification.requestPermission(); } catch { p = "denied"; } }
    if (p !== "granted") { toast("Desktop notifications are blocked for this page in the browser's settings", "warn"); return; }
    try { localStorage.setItem(DESKTOP_KEY, "1"); } catch { /* storage off: this page only, and it reads as off */ }
    attn.sig = "";
    drawAttention();
  }

  function drawBellPanel(items) {
    const pop = $("#st-bell-pop");
    pop.innerHTML = "";
    const h = (text) => { const e = document.createElement("div"); e.className = "sb-head"; e.textContent = text; return e; };
    const head = h("Needs you");
    const dt = document.createElement("button");
    dt.type = "button";
    dt.className = "chip chip-mini sb-desktop" + (desktopOn() ? " on" : "");
    dt.textContent = desktopOn() ? "Desktop alerts on" : "Desktop alerts off";
    dt.title = "Tell the desktop when something new needs you while this page is not in front. This page's own words only, never text from the air.";
    dt.setAttribute("aria-pressed", String(desktopOn()));
    dt.onclick = toggleDesktop;
    head.append(dt);
    pop.append(head);
    if (!items.length) {
      const e = document.createElement("div");
      e.className = "sb-clear";
      e.textContent = "Nothing needs you";
      pop.append(e);
    }
    for (const it of items) {
      const a = document.createElement(it.href ? "a" : "div");
      a.className = `sb-item ${it.level || "info"}`;
      if (it.href) { a.href = it.href; a.onclick = () => bellOpen(false); }
      a.textContent = it.text;
      pop.append(a);
    }
    const nh = h("Notices");
    if (toast.log.length) {
      const c = document.createElement("button");
      c.type = "button";
      c.className = "chip chip-mini";
      c.textContent = "Clear";
      c.title = "Empty this list (nothing else changes)";
      c.onclick = () => { toast.log.length = 0; attn.sig = ""; drawAttention(); };
      nh.append(c);
    }
    pop.append(nh);
    if (!toast.log.length) {
      const e = document.createElement("div");
      e.className = "sb-clear";
      e.textContent = "None since this page opened";
      pop.append(e);
    }
    for (const nt of toast.log.slice().reverse()) {
      const row = document.createElement("div");
      row.className = `sb-note ${nt.level === "warn" ? "warn" : ""}`;
      const t = document.createElement("time");
      t.textContent = new Date(nt.at).toISOString().slice(11, 19);
      t.title = "UTC";
      const m = document.createElement("span");
      m.textContent = nt.msg;       // a notice may quote the air: text, never markup
      row.append(t, m);
      pop.append(row);
    }
  }

  function bellOpen(open) {
    const bell = $("#st-bell"), pop = $("#st-bell-pop");
    attn.open = !!open;
    pop.hidden = !attn.open;
    bell.setAttribute("aria-expanded", String(attn.open));
    if (attn.open) {
      const r = bell.getBoundingClientRect(), w = Math.min(420, innerWidth - 16);
      pop.style.width = `${w}px`;
      pop.style.left = `${Math.max(8, Math.min(r.right - w, innerWidth - w - 8))}px`;
      pop.style.top = `${r.bottom + 6}px`;
    } else attn.seenAt = Date.now();   // read: the dot goes
    attn.sig = "";
    drawAttention();
  }

  // The Shack's chips: the same list, then the Offline chip.
  function renderNeeds(offline) {
    const el = $("#mc-needs");
    // Not the link (the bell's and the Connected pill's), and not what this
    // view already says beside it: a radio or a mesh node that went away is
    // in the on-air row and the Offline chip.
    const needs = attentionItems().filter((it) => !/^(link$|gone:|mesh-down:)/.test(it.key));
    el.innerHTML = needs.length || offline.length ? "" : `<span class="mc-clear">Nothing needs you</span>`;
    for (const it of needs) {
      const a = document.createElement(it.href ? "a" : "span");
      a.className = `mc-need ${it.level === "alarm" ? "alarm" : it.level}`;
      if (it.href) a.href = it.href;
      a.textContent = it.text;
      el.append(a);
    }
    // Offline: one chip, each name its own link to the tab that deals with it
    // (2026-11-23, bug bash: the whole chip went to the first item's place,
    // which for a radio is this view). A radio with no tab of its own is text.
    if (offline.length) {
      const chip = document.createElement("span");
      chip.className = "mc-need off";
      chip.append("Offline: ");
      offline.forEach(([name, href], i) => {
        if (i) chip.append(", ");
        if (href && href !== "#/home") {
          const a = document.createElement("a");
          a.href = href;
          a.textContent = name;
          chip.append(a);
        } else chip.append(name);
      });
      el.append(chip);
    }
  }

  // Now and Log (UX plan PR 3b, 2026-11-19), from the Roster add-on's data()
  // (static/addons/roster.js): Now is up to five fresh decodes with strong
  // needs, the band strip's filter (needCounts there), and a click on one
  // opens its call card, whose Reply is the Roster's own (window.roster
  // .action): the same message the Roster's Reply button sends, its outcome
  // the same notice. No other command, and nothing is sent without a press
  // of that Reply. Log is the needs index's totals
  // (logsync_needs summary(), which the roster carries), read-only, opening
  // the Logbook tab. Unknown is said, never drawn as none or zero.
  let nowHtml = "", logHtml = "";
  function renderNow() {
    const el = $("#mc-now");
    const list = addons.list(), rd = list.find((d) => d.name === "roster");
    el.hidden = !rd;
    if (!rd) return;
    const d = addons.data("roster"), R = d?.roster, c = d?.need_counts;
    const why = rd.error ? `the Roster is not loaded (${rd.error})` : !rd.on ? "the Roster is switched off"
      : !d ? "waiting for the Roster" : d.error ? d.error : !R ? "waiting for JTDX"
      : !c ? "DXCC and grid needs unknown (the needs index is not ready)"
      // Named for what it counts (2026-11-23, was "strong needs"); with no
      // band from JTDX yet, no "on ?".
      : !c.now.length ? `nothing needed for DXCC or grids${c.band ? ` on ${c.band} ${c.mode || ""}`.trimEnd() : ""} in the last two minutes` : "";
    const html = why ? `<span class="mc-now-empty">Now: ${esc(why)}</span>`
      : `<span class="mc-now-name" tabindex="-1">Now</span>` + c.now.map((r) => `<button type="button" class="mc-now-item${r.to_me ? " me" : ""}" data-cc-opener data-key="${esc(r.key)}" data-call="${esc(r.call)}"` +
          ` data-need="${esc(r.need)}" title="Details for ${esc(r.call)}" aria-label="Details for ${esc(r.call)}, ${esc(r.label)}"><b>${esc(r.call)}</b> <span>${esc(r.label)}</span>` +
          `<small>${esc(r.entity || "")}${r.entity ? " · " : ""}${esc(String(r.snr))} dB</small></button>`).join("");
    // Redrawn only when it changes: the Shack redraws ~3 times a
    // second, and a button replaced between press and release loses its click.
    const box = el.querySelector(".mc-now-list");
    if (html !== nowHtml) { box.innerHTML = html; nowHtml = html; }
    // A chip opens that station's call card (2026-12-12, UX build PR 2: it
    // was a Reply); the card carries the Roster's own Reply action, decided
    // by the Roster now and again when pressed. Nothing is sent from the chip.
    box.onclick = (e) => {
      const b = e.target.closest(".mc-now-item");
      if (!b || !window.callcard) return;
      const r = c?.now?.find((x) => x.key === b.dataset.key);
      const action = window.roster?.action?.(b.dataset.key, b.dataset.call)
        || { label: `Reply to ${b.dataset.call} in JTDX`, enabled: false, why: "Reply is unavailable on this page.", run() {} };
      callcard.open(b.dataset.call, b, { grid: r?.grid, band: r?.band, mode: r?.mode, fallback: $("#mc-now .mc-now-name") }, action);
    };
    const n = R?.needs, log = $("#mc-log"), book = list.some((x) => x.name === "logbook");
    const lh = n ? `<span class="mc-now-name">Log</span><span><b data-k="qsos">${Number(n.qsos).toLocaleString()}</b> QSOs</span>` +
        `<span>DXCC <b data-k="dxcc">${n.dxcc_worked}/${n.dxcc_confirmed}</b></span>` +
        `<span>grids <b data-k="grids">${n.grids_worked}/${n.grids_confirmed}</b></span>`
      : `<span class="mc-now-name">Log</span><span class="mc-dim">totals unknown</span>`;
    if (lh !== logHtml) { log.innerHTML = lh; logHtml = lh; }
    log.dataset.state = n ? "ok" : "wait";
    log.title = (n ? "Worked/confirmed, from the logbook sync's needs index" : "The needs index is not ready, or the Roster has no data")
      + (book ? ". Opens the Logbook." : "");
    if (book) log.setAttribute("href", "#/logbook"); else log.removeAttribute("href");
  }

  function renderCards() {
    drawDirection();              // the Shack's direction line (slice 06)
    const el = $("#st-cards");
    keyed.length = 0;
    // Cards in the bar's groups (nav.js): radios, messaging, mesh, tools.
    const lanes = navGroups.GROUPS.map((g) => ({ ...g, cards: [] }));
    const put = (group, c) => lanes[navGroups.rank(group)].cards.push(c);
    const offline = [];
    // Off or not connected: named once, in the needs row's Offline chip, not
    // also drawn as a dimmed card (2026-11-23). A greyed card per absent
    // radio or module was the same fact twice, and took a card's room.
    for (const r of radios) {
      if (r.present) put("radios", radioCard(r));
      else offline.push([r.name, "#/home"]);
    }
    // A peer station that is away and has no radio listed (it never answered
    // since this station started): its radios can't be named, so the station
    // is (2026-11-24). One that listed radios already shows them above.
    for (const p of peerStations) {
      if (!p.up && !radios.some((r) => r.remote === p.name)) offline.push([`${p.name} station`, "#/home"]);
    }
    if (wlOn) put("messaging", winlinkCard());
    // A short name on the card; the host file's full title on hover (2026-11-19).
    const packetTitle = packet.title || `Packet (${packetName()})`;
    if (packet.configured && packet.present) {
      put("messaging", { title: `Packet · ${packetName()}`, full: packetTitle, icon: "packet", state: "ok",
        lines: ["APRS and the Winlink packet link"], href: "#/packet" });
    } else if (packet.configured) offline.push([packetName(), "#/home"]);
    if (meshOn) {
      if (meshConnected) put("mesh", meshCard());
      else offline.push(["Mesh", "#/mesh"]);
      for (const label of meshDown) offline.push([`Mesh · ${label}`, "#/mesh"]);
    }
    for (const d of addons.list()) {
      const c = addons.card(d.name);
      if (!c) continue;
      const known = ["ok", "off", "tx"].includes(c.state);
      const t = addons.tab(d.name);
      // Switched off or not connected: the Offline chip. A module that failed
      // to load keeps its card, which says why (2026-11-23, bug bash: #193
      // folded it into the chip and the reason was lost).
      if (c.state === "off" && t?.off && !d.error) { offline.push([d.label, `#/${d.name}`]); continue; }
      // A radio add-on (the UV-50PRO, 2026-11-28) may draw the HF radios'
      // card: big (frequency), sub and a meter.
      put(d.group, { title: d.label, icon: mission.KIND[d.name] || (d.group === "radios" ? "handheld" : "dot"), state: known ? c.state : "ok",
        tag: known ? (c.tag || (c.state === "off" ? "off" : "")) : c.state,
        big: c.big, sub: c.sub, meter: c.meter, lines: c.lines, href: `#/${homeOf(d.name)}` });
    }
    el.innerHTML = "";
    for (const g of lanes) {
      if (!g.cards.length) continue;
      const lane = document.createElement("section");
      lane.className = `mc-lane mc-lane-${g.id}`;
      // Lanes flow in rows (UX plan PR 3b, 2026-11-19): Messaging and Mesh
      // share one, each as wide as its cards ask (station.css --cards).
      lane.style.setProperty("--cards", g.cards.reduce((n, c) => n + (c.wide ? 2 : 1), 0));
      lane.innerHTML = `<h2 class="mc-lane-name">${esc(g.label)}</h2>`;
      const grid = document.createElement("div");
      grid.className = "st-cards";
      grid.append(...g.cards.map(card));
      lane.append(grid);
      el.append(lane);
    }
    mission.mount(el);
    wall.mount();                 // the wall's spectrum back in its slot (PR 5a)
    // No band strip here from 2026-11-30 (UX plan PR 3a put it under the
    // clock row): it is FT8's, and is beside FT8 (operateStrip). What the
    // bands are doing is still one line on the Propagation card.
    // The view is redrawn often: every pulse starts at the same point of one
    // 3.2 s clock (its periods divide it), so a redraw never restarts one.
    $("#view-home").style.setProperty("--sync", `-${Date.now() % 3200}ms`);
    renderAir();
    renderNeeds(offline);
    renderNow();
    const p = present();
    const sp = sharedPort ?? 0;
    $("#st-help").innerHTML = !p.length
      ? `No HF radio is connected. Plug one in: its page and rigctl port appear here by themselves.`
      : (sp > 0
          ? `Apps that don't care which radio: rigctl <code>${sp}</code> (now the ${esc(p.find((r) => r.shared)?.name || "?")}).`
          // Each radio's own port is on its card (2026-11-23): no line for it here.
          : "");
  }

  // A card opens its tab: a click (not on a link inside it), Enter, or its key.
  function openCard(e) {
    const c = e.target.closest?.(".mc-card[data-href]");
    if (!c || e.target.closest("a, button")) return;
    if (e.type === "keydown" && e.key !== "Enter") return;
    location.hash = c.dataset.href;
  }

  function hotkey(e) {
    if (e.ctrlKey || e.metaKey || e.altKey || e.repeat || window.rrShortcuts?.open()) return;
    if (route() === "wall") return;          // only Exit and STOP TX take input there (PR 5a)
    const t = e.target;
    if (t && (t.isContentEditable || /^(INPUT|TEXTAREA|SELECT)$/.test(t.tagName))) return;
    if (e.key === "0") { location.hash = "#/home"; e.preventDefault(); return; }
    if (e.key === "a") { bellOpen(!attn.open); e.preventDefault(); return; }
    if (!/^[1-9]$/.test(e.key) || !home()) return;
    const href = keyed[Number(e.key) - 1];
    if (href) { location.hash = href; e.preventDefault(); }
  }

  // Space = PTT on the radio on screen (2026-12-14). The radio page binds
  // Space to PTT, but in a frame it hears keys only while it has the focus;
  // a click anywhere on this page took Space away. So Space held here keys
  // the visible radio pane (its own route, or Operate's radio pane) through
  // rrFrame.ptt, which keys only when that page's PTT button is enabled.
  // Release goes to the frame that keyed, on keyup, blur, a hidden tab or a
  // route change. Text entry keeps Space, and so does a control the keyboard
  // put the focus on (Space activates it); a control a click left focused
  // does not, the rule app.js uses for the same reason.
  const CTRL = "button, a[href], summary, [role=switch], [role=tab]";
  let pointerCtrl = null, pttApi = null;
  function pttTarget() {
    if (route() === "wall" || $("#view-radio").hidden) return null;
    const id = laid ? laid.radio : route();
    return id && frames[id] && !frames[id].hidden ? api(id) : null;
  }
  function spaceUp() {
    const a = pttApi;
    pttApi = null;
    if (a) { try { a.ptt(false); } catch { /* the frame went away with its PTT */ } }
  }
  function spaceKey(e) {
    if (e.code !== "Space") return;
    if (e.type === "keyup") { if (pttApi) { e.preventDefault(); spaceUp(); } return; }
    if (e.ctrlKey || e.metaKey || e.altKey || window.rrShortcuts?.open()) return;
    const t = e.target;
    if (t instanceof Element) {
      if (t.closest("input, textarea, select, [contenteditable]")) return;
      const c = t.closest(CTRL);
      if (c && c !== pointerCtrl) return;
    }
    const a = pttTarget();
    if (!a || typeof a.ptt !== "function") return;   // no radio on screen, or a page from before this
    e.preventDefault();
    if (e.repeat || pttApi) return;
    pttApi = a;
    try { a.ptt(true); } catch { pttApi = null; }
  }

  function viaOptions() {
    // One via per HF modem a radio's lane has (station.json "modems"): the id
    // carries the modem after a colon, so a radio with both is two options.
    const list = [];
    for (const r of present().filter((r) => r.winlink)) {
      list.push({ id: r.id, name: r.name, kind: "ardop", label: `HF · ${r.name} (ARDOP)` });
      if ((r.modems || []).includes("varahf")) {
        list.push({ id: `${r.id}:varahf`, name: r.name, kind: "varahf", label: `HF · ${r.name} (${varaLabel(r)})`,
                    ...(r.vara_backend ? { backend: r.vara_backend } : {}) });
      }
    }
    const packetLabel = packetName();
    if (packet.present) list.push({ id: "packet", name: packetLabel, kind: "packet", label: `VHF · ${packetLabel} (packet)` });
    list.push({ id: "telnet", name: "internet", kind: "telnet", label: "Telnet (internet, no radio)" });
    winlink.setVias(list);
  }

  // ---------- link

  let landed = false;             // the first radios message has picked the opening view

  // Other stations this one uses (station_peers.py): name, up, error, radios.
  let peerStations = [];
  function applyRadios(m) {
    const before = landed ? new Set(present().map((r) => r.id)) : null;
    radios = m.radios || [];
    peerStations = m.peers || [];
    if (before) {
      for (const r of radios) {
        if (r.present && !before.has(r.id)) wall.note(`${r.name} connected`);
        else if (!r.present && before.has(r.id)) wall.note(`${r.name} offline`, "warn");
      }
    }
    sharedPort = (m.shared_port !== undefined && m.shared_port !== null) ? m.shared_port : sharedPort;
    packet = m.packet || packet;
    dropGoneFrames();
    syncLive();
    prepareFocus();
    viaOptions();
    renderCards();
    // A station of one radio opens on that radio (a Mac with one rig: the page
    // is the radio's, as it always was); every other station opens on the Shack.
    if (!landed && !location.hash && present().length === 1) location.hash = `#/${present()[0].id}`;
    landed = true;
    show();
  }

  // The station's callsign and grid beside its name (station.py identity():
  // derived from the logbook sync, Winlink or PSKReporter; 2026-11-19).
  function showIdentity(c) {
    $("#st-call").textContent = [c.call, c.grid].filter(Boolean).join(" · ");
  }

  function setConn(ok) {
    const c = $("#conn");
    c.className = `pill ${ok ? "pill-ok" : "pill-wait"}`;
    c.querySelector("b").textContent = c.title = ok ? "Connected" : "Reconnecting";   // title: a phone shows only the dot
    // The bell's alarm when the link stays down: what is on screen is stale then.
    clearTimeout(linkTimer);
    if (ok) { linkEver = true; linkLostAt = 0; }
    else if (linkEver && !linkLostAt) linkLostAt = Date.now();
    if (!ok && linkEver) linkTimer = setTimeout(attentionChanged, LINK_GRACE_MS + 50);
    attentionChanged();
  }

  function connect() {
    ws = new WebSocket(withToken("ws"));
    // The socket's life, for what a snapshot from it may still offer (the
    // Roster's Reply: static/addons/roster.js) and for who this page is
    // (static/auth.js asks again after a reconnect). 2026-12-12.
    ws.onopen = () => { wsBackoff = 500; hailed.synced = false; hailed.port = undefined; heardTrust = false; setConn(true); dispatchEvent(new Event("rr:station-open")); };
    ws.onmessage = (e) => {
      const m = JSON.parse(e.data);
      if (m.t === "hello") {
        hailed.synced = true;
        hailed.port = "shared_port" in m ? m.shared_port : undefined;
        cfg = m.config || {};
        $("#st-name").textContent = cfg.name || "Station";
        showIdentity(cfg);
        wlOn = !!cfg.winlink;
        meshOn = !!cfg.mesh;
        wlArmed = !!m.winlink?.armed;
        winlink.hello(m.winlink, cfg);
        mesh.hello(m.mesh, cfg);
        meshLinks();
        addons.hello(cfg.addons, m.addons);
        for (const n of ["roster", "map", "cw"]) spotsTake(n, m.addons?.[n]);
        modules.hello(cfg);
        antennas = m.antennas || null;
        applyRadios(m);
        renderBar();
      } else if (m.t === "antennas") {
        antennas = m.antennas || null;
        renderBar();
      } else if (m.t === "radios") {
        if (hailed.synced && "shared_port" in m) hailed.port = m.shared_port;   // the station's own list: authoritative
        applyRadios(m);
      } else if (m.t === "winlink") {
        winlink.event(m);
        if (m.session === "ended" || "inbound" in m) refreshWlCounts(true);
        homeChanged();
        if ("armed" in m && !!m.armed !== wlArmed) wall.note(m.armed ? "Winlink session armed" : "Winlink session ended", m.armed ? "tx" : "info");
        if ("armed" in m) { wlArmed = !!m.armed; renderNav(); renderCards(); }
      } else if (m.t === "mesh") {
        mesh.event(m);
        homeChanged();
        if (m.status || m.select) { meshLinks(); renderNav(); renderCards(); }
        if (m.msg && !m.msg.mine && !m.msg.emoji && route() !== "mesh") { meshUnread++; renderNav(); renderCards(); }
        if (m.msg && !m.msg.mine && !m.msg.emoji) wall.note(`Mesh: a message from ${mesh.summary().last?.who || "a node"}`);
      } else if (m.t === "addon" && m.addon === "winlink") {
        winlink.power(m);                 // Winlink's page is its own panel
        if ("on" in m) modules.addonChanged();
      } else if (m.t === "addon" && m.addon === "mesh") {
        mesh.power(m);                    // Mesh's page is its own tab
        meshLinks();
        renderNav(); renderCards();
        if ("on" in m) modules.addonChanged();
      } else if (m.t === "addon") {
        addons.event(m);
        spotsTake(m.addon, m);
        if ("on" in m) modules.addonChanged();
      } else if (m.t === "vara_switch") {
        winlink.vara(m);                  // the Winlink page's VARA HF modem switch
      } else if (m.t === "logsync_settings") {
        addons.event({ ...m, t: "addon", addon: "logbook", settings: true });   // the Logbook tab's Settings
      } else if (m.t === "modules" || m.t === "module_plan" || m.t === "module_applied") {
        modules.event(m);
      } else if (m.t === "notice") {
        toast(m.msg, m.level);
        if (/^Read-only: unlock to operate/.test(m.msg || "")) window.rrAuth?.refresh?.();   // the session ran out
        wall.note(m.msg, m.level === "warn" ? "warn" : "info");
      } else if (m.t === "identity") {      // the Logbook settings changed the callsign
        cfg.call = m.call; cfg.grid = m.grid;
        showIdentity(cfg);
      }
      attentionChanged();           // mail, a message, a module: any of them can change what needs you
    };
    ws.onclose = () => {
      ws = null;
      hailed.synced = false;
      hailed.port = undefined;
      heardTrust = false;
      setConn(false);
      renderBar();                // Companion: the route is not known now
      dispatchEvent(new Event("rr:station-closed"));
      setTimeout(connect, wsBackoff);
      wsBackoff = Math.min(wsBackoff * 2, 5000);
    };
  }

  function clock() {
    const now = new Date();
    const u = $("#utc");
    u.textContent = now.toISOString().slice(11, 19) + " UTC";
    // Local time and the date on hover (2026-11-23): the Shack's own large
    // clock, which carried them, is gone; this one is on every view.
    u.title = `${now.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })} local · ${now.toISOString().slice(0, 10)} UTC`;
    companionChanged();
  }

  function start() {
    // Each add-on's panel goes in a view of its own; its tab and card redraw
    // when its state changes (batched to one redraw per frame).
    let queued = false;
    addons.setHost({
      place(name, panel) {
        const v = document.createElement("section");
        v.className = "st-view";
        v.id = `view-addon-${name}`;
        v.hidden = true;
        const g = document.createElement("div");
        g.className = "grid st-grid";
        g.append(panel);
        v.append(g);
        $(".st-main").append(v);
      },
      changed() {
        if (queued) return;
        queued = true;
        requestAnimationFrame(() => {
          queued = false;
          // Cards through homeChanged: at most three draws a second, and none off
          // the Shack (an add-on event can come several times a second).
          renderNav(); homeChanged();
          renderBar();            // a radio add-on's chip (the UV-50PRO, 2026-11-28)
          opFollow();             // the dial JTDX reports is part of the radio's mode (2026-11-29)
          if (opRoute(route())) { relayout(); operateStrip(); }   // an add-on on or off; the strip's data (PR 2b)
          else if (route() === "wall") relayout();                // the Map on or off (PR 5a)
        });
      },
      // The page's radios for an add-on (api.rigs(), 2026-12-05): every radio
      // this page lists, with the dial its own socket last reported, and which
      // one has focus. An absent radio is in here (present: false) as it is in
      // the bar: an add-on may still name it (the QSO log's picker). Another
      // station's radio on the LAN (station_peers.py, <radio>@<peer>) is in
      // here like any other: this page watches it
      // through the proxy, while an add-on's server side sees this host's
      // radios only (station.rigs_view). Without this the QSO log could not
      // list a LAN radio at all, and its entry followed a local radio's dial
      // instead (the local G90's 14.074 logged while the network radio on the
      // other station sat on 14.237, found on the LAN 2026-12-05). Read-only:
      // an add-on cannot tune from it.
      rigs: () => radios.map((r) => {
        const S = (r.present && live[r.id]?.S) || {};
        return { id: r.id, name: r.name, present: !!r.present, remote: r.remote || null,
          focus: r.id === focusId(), connected: !!S.connected,
          freq: S.freq ?? null, mode: S.mode ?? null, data: !!S.data };
      }),
      // An add-on's api.tune({band}) (UX plan PR 4c, 2026-11-19): the focus
      // radio, through tuneFocus.
      // An exact dial (the JS8 tab, 2026-11-21) is for the radio it names:
      // the focus radio must be that one, or nothing is sent.
      tune: ({ band, freq = null, mode = null, data = null, radio = null } = {}) =>
        freq == null ? tuneFocus({ band }) : tuneFocus({ freq, mode, data }, radio || focusId()),
    });
    // A resize can cross Operate's 1100 px (the tab comes or goes, the route
    // goes home) or its 1500 px (station.css re-places the panes by itself).
    let resizeQueued = false;
    window.addEventListener("resize", () => {
      if (resizeQueued) return;
      resizeQueued = true;
      requestAnimationFrame(() => {
        resizeQueued = false;
        renderNav();                // drawn only if it changed
        relayout();
      });
    });
    wall.setHost({
      scope: () => { const id = focusId(); return id ? mission.scopes[id] || null : null; },
      radio: () => {
        const r = present().find((x) => x.id === focusId());
        return r ? { name: r.name, ...(live[r.id]?.S || {}) } : null;
      },
      range: () => live[focusId()]?.cfg?.caps?.freq || null,
      linked: () => !!ws && ws.readyState === 1,
      // The direction line (slice 06): the same summary as the Shack's.
      direction: () => { try { return directionSummary(); } catch { return null; } },
    });
    modules.mount($("#modules"), { changed: renderNav, visible: () => route() === "modules" });
    window.addEventListener("hashchange", show);
    mission.hooks.firstFrame = () => { homeChanged(); companionChanged(); };
    document.addEventListener("visibilitychange", companionChanged);
    // The Rose add-on's Heard changed (rose.js heardChanged): installed on
    // this socket once its hello is in.
    window.addEventListener("rr:heard-changed", () => { if (hailed.synced) heardTrust = true; companionChanged(); homeChanged(); });
    $("#st-cards").addEventListener("click", openCard);
    $("#st-cards").addEventListener("keydown", openCard);
    document.addEventListener("keydown", hotkey);
    document.addEventListener("pointerdown", (e) => {
      pointerCtrl = e.target instanceof Element ? e.target.closest(CTRL) : null;
    }, true);
    document.addEventListener("focusout", (e) => { if (e.target === pointerCtrl) pointerCtrl = null; }, true);
    window.addEventListener("keydown", spaceKey);
    window.addEventListener("keyup", spaceKey);
    window.addEventListener("blur", spaceUp);
    window.addEventListener("hashchange", spaceUp);
    document.addEventListener("visibilitychange", () => { if (document.hidden) spaceUp(); });
    // Unread mail is the bell's on every view now, not only the Shack's.
    setInterval(() => { refreshWlCounts(); if (home()) homeChanged(); }, 30_000);
    toast.onlog = attentionChanged;
    $("#st-bell").onclick = () => bellOpen(!attn.open);
    document.addEventListener("click", (e) => {
      if (attn.open && !e.target.closest?.("#st-bell, #st-bell-pop")) bellOpen(false);
    });
    document.addEventListener("keydown", (e) => { if (e.key === "Escape" && attn.open) bellOpen(false); });
    // More (the phone's bar, PR 6a): Escape closes it and gives the focus back to More.
    document.addEventListener("keydown", (e) => { if (e.key === "Escape" && !$("#st-more").hidden) setMore(false, true); });
    window.addEventListener("resize", () => { if (attn.open) bellOpen(false); });
    document.addEventListener("click", (e) => {
      // Its openers (the rig bar's chip, Companion's Antenna panel) are not "outside".
      if (antPop.open && !e.target.closest?.("#st-ant-pop, .rb-ant, .cp-a-edit")) antOpen(null);
    });
    document.addEventListener("keydown", (e) => { if (e.key === "Escape" && antPop.open) antOpen(null); });
    $("#op-panels").onclick = () => opMenu($("#op-menu").hidden, true);
    $("#op-bandchip").onclick = () => { store.set("operate.bands.open", $("#op-bandchip").getAttribute("aria-expanded") !== "true"); operateStrip(); };
    document.addEventListener("click", (e) => { if (!e.composedPath().some((x) => x.id === "op-menu" || x.id === "op-panels")) opMenu(false); });
    document.addEventListener("keydown", (e) => { if (e.key === "Escape") opMenu(false, true); });
    window.addEventListener("blur", () => opMenu(false));     // a click in the radio's frame
    // A resize re-places the panel, never closes it: a phone fires one when its address bar hides.
    window.addEventListener("resize", () => { if (antPop.open) antOpen(antPop.radio); });
    clock();
    setInterval(clock, 1000);
    connect();
  }

  // tuneFocus: the band cells, openings and spots (PR 4c) and the tests.
  // potaTune: the POTA mode map, for the tests.
  return { start, tuneFocus, potaTune };
})();
