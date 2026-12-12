"use strict";

// Add-ons on a page (the radio page and the station page). The server lists
// its add-ons in config.addons ([{name, label, title, css, on, error}]); this
// loads each one's static/addons/<name>.js (and <name>.css), gives it a panel
// with its name and an on/off switch, and routes {"t": "addon"} messages to it.
//
// An add-on script calls addons.register(name, impl), where impl may have:
//   mount(body, api)   build the panel's content once (api.send(verb, extra);
//                      api.tune({band}) retunes, below)
//   hello(snapshot)    the server's state for it (on connect, and when switched on)
//   event(m)           a {"t": "addon", addon: name, ...} message
//   off()              it was switched off: forget the device's state
//   tab()              {dot: "ok"|"off"|"tx", off: bool, badge, needs, title} for the
//                      nav. needs: how many things here want the operator
//                      (unread messages), a number; it is what the tab's
//                      badge, its group's badge and the station's bell count.
//                      A numeric badge without needs is a count of activity
//                      (signals decoding, stations heard, clients joined):
//                      it is drawn small beside the name and alerts nobody
//                      (2026-11-29: "2 new on CW" was two signals decoding).
//                      A word (CQ, rx, on air) stays a badge
//   card()             {state, lines: [html]} for the station's Shack; a radio
//                      add-on may add big, sub (html) and meter {pct, text, tx}
//                      as the HF radios' cards have
//   rig()              a radio add-on's chip in the station's rig bar (UV-50PRO,
//                      2026-11-28): {state: "ok"|"off"|"tx", f, chan, mode, band,
//                      pct, lvl, title}; text only. The chip shows; it can't
//                      tune, focus or STOP TX the radio (the bar's STOP TX is
//                      for the HF radios' servers)
//   data()             its current merged state, for other views (UX plan
//                      5.3, PR 3a, 2026-11-19: this file keeps only the hello
//                      snapshot); read through addons.data(name)
//   rigs(list)         the page's radios moved: each one with the dial it is on
//                      and which has focus (api.rigs()'s shape, below). Called
//                      at most once a frame, and only on a page that keeps a
//                      radio list (the station's). An add-on keeps nothing of
//                      it: it reads what it needs and redraws
//   layout({pane, wall}) pane: true, it is shown in a narrow pane (the station's
//                      Operate view, UX plan 5.3, PR 2b, 2026-11-19); false,
//                      back at full width. wall: the pane is the station's
//                      read-only wall (PR 5a). Reversible; it persists nothing.
//                      Through addons.layout(name, opts); a script that
//                      registers later gets the last one at register().
// The page (tabs.js / station.js) sets a host: {place(name, panel), changed(),
// tune({band})}. api.tune({band}) (UX plan PR 4c, 2026-11-19) asks the page to
// put its radio on a band ("20m", "70cm" or "20"): the station tunes the focus
// radio through station.tuneFocus, a radio's own page uses its band stack
// (app.js bandStack); each refuses as its page does (locked, Winlink armed).
// api.tune({band, freq, mode?, data?, radio?}) asks for an exact dial inside
// that band: the station's focus radio only, and only if it is `radio`.
// An add-on never sends a radio a set itself. api.canTune(): the page has a
// way to tune (a radio page inside the station's frame has none).
// api.rigs() is the page's own radio list (the station's: each radio with its
// live dial, and another station's on the LAN among them, station_peers.py);
// null where the page has none. host.rigs() gives it, and the page calls
// addons.rigsMoved() when it changes.
// Uses common.js ($, esc, toast) and the page's send().

const addons = (() => {
  const desc = {}, impl = {}, snaps = {}, panels = {}, loaded = {};
  const lays = {};                 // name -> the last layout({pane}) asked for (PR 2b)
  // Messages for an add-on whose script hasn't registered yet: they are
  // newer than its hello snapshot, so register() replays them after it.
  // Dropping them left a panel on the snapshot (UV-PRO connected while its
  // script loaded: no battery, no channels until a reload; 2026-10-30).
  const early = {}, EARLY_MAX = 500;
  let host = { place: () => {}, changed: () => {} };

  const api = (name) => ({
    send: (verb, extra = {}) => send({ t: "addon", addon: name, do: verb, ...extra }),
    changed: () => host.changed(),
    canTune: () => typeof host.tune === "function",
    // The page's radios, each with the dial it is on (the QSO log follows the
    // radio it is logging, 2026-12-05): [{id, name, present, remote, focus,
    // connected, freq, mode, data}], the state first-hand from the page's own
    // socket to each radio; an absent one has no dial, as the bar shows it.
    // An add-on's server side sees this host's radios only
    // (station.rigs_view), so this is the only place a radio on another
    // station on the LAN (<radio>@<peer>) has a dial. null: this page keeps
    // no radio list.
    rigs: () => (typeof host.rigs === "function" ? host.rigs() : null),
    tune({ band, freq, mode, data, radio } = {}) {
      const s = String(band ?? "");
      const b = BANDS.find((x) => x.n === s || (x.label || `${x.n}m`) === s);
      if (!b || typeof host.tune !== "function") return Promise.resolve({ ok: false, why: b ? "no tuning here" : "no such band" });
      if (freq == null) return Promise.resolve(host.tune({ band: b.n }));
      // An exact dial (the JS8 tab's calling frequencies, 2026-11-21): only
      // inside the band it names, so an add-on can't name 20 m and land
      // elsewhere; mode a plain name, data a boolean, radio the id it is
      // aimed at (the station refuses if that isn't the focus radio).
      const f = Number(freq);
      if (!Number.isFinite(f) || f < b.lo || f > b.hi) return Promise.resolve({ ok: false, why: `not in the ${b.label || b.n + " m"} band` });
      const o = { band: b.n, freq: Math.round(f) };
      if (typeof mode === "string" && /^[A-Z]{2,4}$/.test(mode)) o.mode = mode;
      if (typeof data === "boolean") o.data = data;
      if (typeof radio === "string" && radio) o.radio = radio;
      return Promise.resolve(host.tune(o));
    },
  });

  function load(d) {
    if (loaded[d.name]) return;
    loaded[d.name] = true;
    if (d.css) {
      const l = document.createElement("link");
      l.rel = "stylesheet";
      l.href = `static/addons/${encodeURIComponent(d.name)}.css`;
      document.head.append(l);
    }
    const s = document.createElement("script");
    s.src = `static/addons/${encodeURIComponent(d.name)}.js`;
    s.onerror = () => { desc[d.name].error = "page script missing"; renderHead(d.name); host.changed(); };
    document.head.append(s);
  }

  function panel(d) {
    if (panels[d.name]) return panels[d.name];
    const p = document.createElement("section");
    p.className = `panel addon addon-${d.name}`;
    p.dataset.addon = d.name;
    // The head (2026-12-12, UX build PR 6c): links (the station's Full page,
    // in a pane) and the add-on's settings each have their own place. Switch
    // off sat beside the name, one tap from cutting a device's link in the
    // middle of a QSO; it is in Settings now, a disclosure (opening it
    // changes nothing). Off, or never started, Switch on is in the head
    // itself, so getting an add-on back never takes a menu. The confirmation
    // and what the server allows (operator only) are unchanged.
    p.innerHTML = `<div class="wl-head addon-head">
        <span class="label">${esc(d.label)}</span><span class="addon-state stat"></span>
        <span class="spacer"></span>
        <span class="addon-links"></span>
        <details class="addon-settings">
          <summary class="chip chip-mini" aria-label="${esc(d.label)} settings">Settings</summary>
          <div class="addon-settings-body">
            <p class="addon-settings-why">Switching ${esc(d.label)} off closes its link to its device, so other apps can use it.</p>
          </div>
        </details>
        <button class="chip chip-mini addon-power"></button>
      </div>
      <div class="addon-msg st-empty" hidden></div>
      <div class="addon-body"></div>`;
    const set = p.querySelector(".addon-settings");
    set.addEventListener("keydown", (e) => {
      if (e.key !== "Escape" || !set.open) return;
      e.stopPropagation();
      set.open = false;
      set.querySelector("summary").focus();
    });
    p.querySelector(".addon-power").onclick = () => {
      const want = !desc[d.name].on;
      if (!want && !confirm(`Switch ${d.label} off? Its link to the device is closed until you switch it on again.`)) return;
      send({ t: "addon", addon: d.name, do: "power", on: want });
    };
    panels[d.name] = p;
    host.place(d.name, p);
    return p;
  }

  function renderHead(name) {
    const d = desc[name], p = panels[name];
    if (!d || !p) return;
    const btn = p.querySelector(".addon-power"), set = p.querySelector(".addon-settings");
    // On: Switch off in Settings. Off: Switch on in the head (see panel()).
    const home = d.on ? set.querySelector(".addon-settings-body") : p.querySelector(".addon-head");
    if (btn.parentElement !== home) {
      const had = document.activeElement === btn;
      home.append(btn);
      if (had) btn.focus({ preventScroll: true });
    }
    set.hidden = !d.on;
    if (!d.on) set.open = false;
    btn.textContent = d.on ? "Switch off" : "Switch on";
    btn.title = d.on ? `Close ${d.label}'s link and stop it` : `Start ${d.label}`;
    btn.disabled = !!d.error && !d.on && d.error.startsWith("not loaded");
    const msg = p.querySelector(".addon-msg"), body = p.querySelector(".addon-body");
    const text = d.error ? `${d.label}: ${d.error}` : !d.on ? `${d.label} is switched off. Its device is free for other apps.` : "";
    msg.textContent = text;
    msg.hidden = !text;
    body.hidden = !d.on || !impl[name];
    p.classList.toggle("addon-off", !d.on);
  }

  function hello(list, snapshots) {
    for (const d of list || []) {
      desc[d.name] = { ...d };
      snaps[d.name] = (snapshots || {})[d.name] || null;
      delete early[d.name];            // a fresh snapshot supersedes them
      panel(d);
      renderHead(d.name);
      load(d);
      if (impl[d.name] && d.on && snaps[d.name]) impl[d.name].hello?.(snaps[d.name]);
    }
    host.changed();
  }

  function event(m) {
    const name = m.addon, d = desc[name];
    if (!d) return;
    if ("on" in m) {
      d.on = !!m.on;
      d.error = m.error || null;
      if (d.on && m.snapshot) { snaps[name] = m.snapshot; delete early[name]; impl[name]?.hello?.(m.snapshot); }
      if (!d.on) impl[name]?.off?.();
      renderHead(name);
    } else if (impl[name]) {
      impl[name].event?.(m);
    } else {
      const q = (early[name] ||= []);
      q.push(m);
      if (q.length > EARLY_MAX) q.shift();
    }
    host.changed();
  }

  function register(name, i) {
    impl[name] = i;
    const p = panels[name];
    if (p) i.mount?.(p.querySelector(".addon-body"), api(name));
    if (desc[name]?.on && snaps[name]) i.hello?.(snaps[name]);
    const q = early[name] || [];
    delete early[name];
    if (desc[name]?.on) for (const m of q) i.event?.(m);
    if (lays[name]?.pane) callLayout(name);   // registered while shown in a pane
    // Registered after the page's radio list was built: it would otherwise
    // wait for the next dial move to hear about it (an idle radio, none).
    if (i.rigs && desc[name]?.on && typeof host.rigs === "function") {
      try { i.rigs(host.rigs()); } catch (e) { console.warn(`${name}: rigs() failed`, e); }
    }
    renderHead(name);
    host.changed();
  }

  // An add-on's tab() for the nav: `needs` is the alert and becomes the
  // badge; a numeric badge with no needs is activity, moved to the small text
  // beside the name (nav.js sub), where it says the same and alerts nobody.
  function quiet(t) {
    const n = Number(t.needs);
    if (Number.isFinite(n) && n > 0) return { ...t, needs: n, badge: n };
    const out = { ...t, needs: 0 };
    if (/^\d+$/.test(String(t.badge ?? ""))) { out.sub = String(t.badge); out.badge = ""; }
    return out;
  }

  // A broken layout() must not take the page's layout down with it.
  function callLayout(name) {
    try { impl[name]?.layout?.(lays[name]); } catch (e) { console.warn(`${name}: layout() failed`, e); }
  }

  return {
    register, hello, event,
    setHost(h) { host = h; for (const [n, p] of Object.entries(panels)) h.place(n, p); },
    list: () => Object.values(desc),
    tab(name) {
      const d = desc[name];
      if (!d) return null;
      if (d.error) return { dot: "off", off: true, title: d.error };
      if (!d.on) return { dot: "off", off: true, title: `${d.label} is switched off` };
      return quiet({ title: d.title, ...(impl[name]?.tab?.() || {}) });
    },
    card(name) {
      const d = desc[name];
      if (!d) return null;
      if (d.error) return { state: "off", lines: [esc(d.error)] };
      if (!d.on) return { state: "off", lines: ["Switched off", "Open →"] };
      return impl[name]?.card?.() || { state: "ok", lines: ["Open →"] };
    },
    // null when the add-on is not here, not loaded or switched off, or has
    // no rig(): no chip in the bar.
    rig(name) {
      const d = desc[name];
      if (!d || d.error || !d.on || !impl[name]?.rig) return null;
      return impl[name].rig() || null;
    },
    // null when the add-on is not here, not loaded, switched off, or has no
    // data(): a reader shows that as unknown, never as an empty state.
    data(name) {
      const d = desc[name];
      if (!d || d.error || !d.on) return null;
      return impl[name]?.data?.() ?? null;
    },
    // The page's radio list moved (station.js: a dial, the focus, a radio
    // come or gone): to every add-on that follows it. A broken rigs() must
    // not stop the others, as a broken layout() must not.
    rigsMoved() {
      if (typeof host.rigs !== "function") return;
      for (const [name, i] of Object.entries(impl)) {
        const d = desc[name];
        if (!i.rigs || !d || d.error || !d.on) continue;
        try { i.rigs(host.rigs()); } catch (e) { console.warn(`${name}: rigs() failed`, e); }
      }
    },
    // {pane: bool} for an add-on's view in a layout (the station's Operate,
    // PR 2b). Only a change reaches the add-on.
    // wall: shown on the station's wall (PR 5a, 2026-11-19), a pane too.
    layout(name, opts) {
      const pane = !!opts?.pane, wall = pane && !!opts?.wall;
      if (!!lays[name]?.pane === pane && !!lays[name]?.wall === wall) return;
      lays[name] = { pane, wall };
      callLayout(name);
    },
  };
})();
