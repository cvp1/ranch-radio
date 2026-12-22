"use strict";

// The Roster tab: who JTDX is hearing now (the logbook sync's intake), each
// coloured by what the station still needs (logsync_needs: new DXCC, new on
// this band or in this mode, new grid, not yet confirmed, new call), with a
// LoTW marker, distance and bearing.
//
// Inspect first, Reply deliberately (2026-12-12, UX build PR 2): a click on
// a callsign, or on a row's empty space, opens its call card and sends no
// Reply. Each row has its own Reply button, which asks JTDX to answer that
// decode, exactly as a double-click in JTDX would; it is enabled only while
// static/ui/roster-actions.js (decideRoster) says the decode is current and
// this page may operate, and it is decided again at the click. Ranch Radio
// never enables transmit; JTDX's own double-click setting decides that.
//
// The bar (filters, counts, alert), the status line and the table header are
// made once at mount; a snapshot or push patches the counts and the rows by
// decode key, so a focused filter or button keeps the keyboard (the whole
// table was rebuilt on every push, 2026-12-12 review: a focused checkbox was
// lost to BODY).
//
// Server: addons/roster.py ({"roster": {band, mode, dial, rows, needs}} in
// the snapshot and in pushes). Uses common.js (esc, toast) and send().

(() => {
  // Distances in the page's unit (theme.js: rr.units); plain km where a page
  // loads this without theme.js (test pages do: 2026-12-16, CI).
  const unitsU = typeof theme !== "undefined" && theme.units ? theme.units : null;
  const unitU = () => (unitsU ? unitsU.get() : "km");
  const distU = (km, o = {}) => (unitsU ? unitsU.dist(km, o)
    : km == null || !Number.isFinite(Number(km)) ? ""
    : `${o.fine && km < 10 ? Number(km).toFixed(1) : Math.round(km).toLocaleString()}${o.bare ? "" : " km"}`);
  let body = null, snap = {}, alerted = new Set(), on = false;
  let gen = 0, snapConn = null;          // the station socket's generation; the snapshot's (null: its socket closed)
  let els = null;                        // the mounted skeleton
  const rowsByKey = new Map();           // key -> the latest snapshot's row
  const trs = new Map();                 // key -> <tr>
  const DEFAULTS = { cq: false, needs: false, alert: "off" };
  const opt = { ...DEFAULTS };
  // Bad or blocked storage: the defaults, and this visit's choices kept in memory.
  try {
    const o = JSON.parse(localStorage.getItem("roster.opts") || "{}");
    if (o && typeof o === "object") {
      if (typeof o.cq === "boolean") opt.cq = o.cq;
      if (typeof o.needs === "boolean") opt.needs = o.needs;
      if (typeof o.alert === "string") opt.alert = o.alert;
    }
  } catch (e) { /* the defaults */ }
  const NEED = {
    dxcc: ["New DXCC", "rs-dxcc"], dxcc_band: ["New band", "rs-band"], dxcc_mode: ["New mode", "rs-mode"],
    grid: ["New grid", "rs-grid"], grid_band: ["Grid on band", "rs-gridband"], grid_mode: ["Grid in mode", "rs-gridmode"],
    dxcc_unconfirmed: ["Unconfirmed", "rs-unconf"], call_band_mode: ["New call", "rs-newcall"],
  };
  const RANK = ["dxcc", "dxcc_band", "dxcc_mode", "grid", "grid_band", "grid_mode", "dxcc_unconfirmed", "call_band_mode"];
  const ALERTS = { off: -1, dxcc: 0, band: 1, grid: 5, any: 7 };   // indexes into RANK: "grid" takes grid_mode too
  if (!(opt.alert in ALERTS)) opt.alert = "off";

  // Strong needs on the decoding band (UX plan PR 3a, 2026-11-19): one filter
  // for this tab's Shack card and the band strip (via data()). A
  // row keeps the band and mode it arrived on and outlives a band change
  // (logsync_roster.py Roster.add), so only rows on the roster's current band
  // and mode count, and only fresh ones: KEEP_S there is 120 s, and a snapshot
  // ages here while JTDX is quiet. null while the needs index is unavailable
  // (still building, or no logbook): unknown, never zero.
  const STRONG = ["dxcc", "dxcc_band", "dxcc_mode", "grid", "grid_band", "grid_mode"];   // grid_mode: 2026-11-20
  const FRESH_S = 120;
  let snapAt = 0;
  function needCounts() {
    const R = snap.roster;
    if (!R || !R.needs) return null;
    const late = (Date.now() - snapAt) / 1000;
    const rows = (R.rows || []).filter((r) => r.band === R.band && r.mode === R.mode && (r.age || 0) + late <= FRESH_S);
    return { band: R.band, mode: R.mode, strong: rows.filter((r) => STRONG.includes(r.need)),
             unconfirmed: rows.filter((r) => r.need === "dxcc_unconfirmed").length,
             new_calls: rows.filter((r) => r.need === "call_band_mode").length };
  }
  function take(s) {
    snap = s; snapAt = Date.now(); snapConn = gen;
    rowsByKey.clear();
    for (const r of s?.roster?.rows || []) rowsByKey.set(r.key, r);
  }

  // The station's socket closed (station.js): what this snapshot offered to
  // answer belonged to that connection. Nothing is answerable until the next
  // snapshot arrives on the new one.
  window.addEventListener("rr:station-closed", () => { gen++; snapConn = null; patchReplies(); });
  window.addEventListener("rr:auth", () => patchReplies());

  // The one decision, for both surfaces (this tab and the Shack's Now).
  // Missing decision script: unavailable, never a fallback to replying.
  function decide(action, target) {
    const fn = globalThis.RRUI?.decideRoster;
    if (typeof fn !== "function") return { result: "unavailable", why: "Reply is unavailable on this page." };
    return fn({ action, target, row: target ? rowsByKey.get(target.key) || null : null,
                snap: snap.roster ? { band: snap.roster.band, mode: snap.roster.mode, at: snapAt, conn: snapConn } : null,
                now: Date.now(), role: window.rrAuth?.role, addonOn: on && !snap.error });
  }

  // A Reply to one decode: the only way this page asks JTDX to answer a
  // station, once per explicit activation and only when decide() allows it.
  // JTDX's outcome comes back as addons/roster.py's notice (a toast); a
  // dispatch is never reported as success.
  function reply(key, call) { send({ t: "addon", addon: "roster", do: "reply", key, call }); }
  function tryReply(target) {
    const d = decide("reply", target);
    if (d.result !== "reply") { toast(d.why, "warn"); patchReplies(); return false; }
    reply(target.key, target.call);
    return true;
  }
  function tipFor(r) {
    return r.answer === "cq" ? `Reply answers ${r.call}'s CQ in JTDX`
      : r.answer === "line" ? `${r.call} isn't calling CQ: JTDX answers this only if its UDP reply filter accepts any message`
      : `Nothing fresh from ${r.call} to answer`;
  }
  // For the Shack's Now (station.js): the call card's Reply action for one
  // decode, decided now and again when pressed.
  function action(key, call) {
    const target = { key, call, conn: snapConn };
    const d = decide("reply", target);
    return { label: `Reply to ${call} in JTDX`, enabled: d.result === "reply", why: d.why,
             run: () => tryReply(target) };
  }
  window.roster = { action };

  function save() {
    try { localStorage.setItem("roster.opts", JSON.stringify(opt)); } catch (e) { /* kept in memory for this visit */ }
  }

  function beep() {
    try {
      const a = new (window.AudioContext || window.webkitAudioContext)(), o = a.createOscillator(), g = a.createGain();
      o.frequency.value = 880; g.gain.value = 0.08; o.connect(g); g.connect(a.destination);
      o.start(); o.stop(a.currentTime + 0.18);
    } catch (e) { /* no audio: the toast still shows */ }
  }

  function alertFor(rows) {
    const lim = ALERTS[opt.alert];
    if (lim < 0) return;
    for (const r of rows) {
      const k = `${r.call}|${r.band}|${r.mode}`;
      if (alerted.has(k) || r.need == null || RANK.indexOf(r.need) > lim) continue;
      alerted.add(k);
      toast(`Roster: ${r.call} (${r.entity || "?"}) — ${(NEED[r.need] || [r.need])[0]}`, "info");
      beep();
      if (window.Notification && Notification.permission === "granted") {
        try { new Notification(`${r.call}: ${(NEED[r.need] || [r.need])[0]}`, { body: r.message }); } catch (e) { /* ignore */ }
      }
    }
  }

  const COLS = [
    ["Call", "rs-call"], ["To", "rs-to"], ["Entity", "rs-c-entity"], ["Grid", "rs-c-grid"], ["Distance", "rs-num rs-dist rs-c-dist"],
    ["dB", "rs-num rs-snr"], ["DF", "rs-num rs-c-df"], ["Need", "rs-need"], ["Message", "rs-msg rs-c-msg"], ["Age", "rs-num rs-c-age"],
  ];

  function mount(b) {
    body = b;
    rowsByKey.clear(); trs.clear();
    b.innerHTML = `<h2 class="rs-h" tabindex="-1">Roster</h2>
      <div class="rs-bar stat">
        <span class="rs-where"></span><span class="rs-heard"></span>
        <button type="button" class="chip chip-mini rs-needed" title="Only stations you need for DXCC or grids on this band and mode, and anyone calling you">Needed only</button>
        <span class="rs-dx"></span>
        <details class="rs-filters"><summary>Filters<span class="rs-fcount"></span></summary><div class="rs-fbody">
          <label><input type="checkbox" class="rs-o rr-check" data-o="cq"> CQ only</label>
          <label>alert <select class="rs-alert rr-select">${Object.keys(ALERTS).map((k) => `<option>${k}</option>`).join("")}</select></label>
        </div></details>
      </div>
      <div class="rs-status st-empty" role="status"></div>
      <div class="rs-hint">Select a call for details. Reply asks JTDX to answer.</div>
      <table class="rs-t"><thead><tr>${COLS.map(([h, c]) => `<th class="${c.split(" ").filter((x) => x.startsWith("rs-c-")).join(" ")}">${h}</th>`).join("")}</tr></thead><tbody></tbody></table>`;
    els = { head: b.querySelector(".rs-h"), where: b.querySelector(".rs-where"), heard: b.querySelector(".rs-heard"),
            dx: b.querySelector(".rs-dx"), status: b.querySelector(".rs-status"), hint: b.querySelector(".rs-hint"),
            table: b.querySelector(".rs-t"), tbody: b.querySelector(".rs-t tbody"), bar: b.querySelector(".rs-bar"),
            alert: b.querySelector(".rs-alert"), checks: [...b.querySelectorAll(".rs-o")], fcount: b.querySelector(".rs-fcount"), needed: b.querySelector(".rs-needed") };
    // The filters behind one labelled control (2026-12-19, slice 05: their
    // two lines on a phone pushed the first call below the fold); how many
    // are on stays in its label, so a hidden filter is never a surprise.
    const fcount = () => {
      const n = (opt.cq ? 1 : 0) + (opt.alert !== "off" ? 1 : 0);
      els.fcount.textContent = n ? ` · ${n} on` : "";
    };
    for (const c of els.checks) {
      c.checked = !!opt[c.dataset.o];
      c.addEventListener("change", () => { opt[c.dataset.o] = c.checked; save(); fcount(); render(); });
    }
    // Needed only (2026-12-22): one press, out of the folded filters, and the
    // same needs the band strip counts. Any need at all kept nearly every row,
    // since most of them are "New call".
    const needed = () => { els.needed.classList.toggle("on", opt.needs); els.needed.setAttribute("aria-pressed", String(opt.needs)); };
    needed();
    els.needed.addEventListener("click", () => { opt.needs = !opt.needs; save(); needed(); render(); });
    els.alert.value = opt.alert;
    els.alert.addEventListener("change", () => {
      opt.alert = els.alert.value; save(); fcount();
      if (opt.alert !== "off" && window.Notification && Notification.permission === "default") Notification.requestPermission();
    });
    fcount();
    // One delegated click path (pointer, Enter and Space all arrive as a
    // click on a native button). Nested controls first; a row's empty
    // space inspects. Nothing here falls through to a Reply.
    els.tbody.addEventListener("click", (e) => {
      const tr = e.target.closest(".rs-row");
      if (!tr) return;
      const target = { key: tr.dataset.key, call: tr.dataset.call, conn: Number(tr.dataset.conn) };
      if (e.target.closest(".rs-reply")) { tryReply(target); return; }
      if (!e.target.closest(".rs-callbtn")) {
        if (e.target.closest("a, button, input, select")) return;
        if (String(getSelection?.() || "")) return;             // selecting text is not a click
      }
      if (decide("inspect", target).result !== "inspect") return;
      e.stopPropagation();                // the card's outside-click must not see the click that opened it
      inspect(tr);
    });
    render();
  }

  function inspect(tr) {
    const btn = tr.querySelector(".rs-callbtn"), r = rowsByKey.get(tr.dataset.key);
    if (!window.callcard || !btn) return;
    // Beside the whole Call cell, so the row's Reply stays in reach; focus
    // comes back to the callsign.
    // Distance travels with it: a narrow pane drops that column (roster.css).
    const dist = r?.km != null ? `${distU(r.km)}${r.bearing != null ? ` · ${r.bearing}°` : ""}` : "";
    callcard.open(tr.dataset.call, btn.closest("td"), { grid: r?.grid, band: r?.band, mode: r?.mode, dist, opener: btn, fallback: els.head });
  }

  function cell(tr, i) { return tr.children[i]; }
  function set(el, html) { if (el.innerHTML !== html) el.innerHTML = html; }

  function makeRow(r) {
    const tr = document.createElement("tr");
    tr.dataset.key = r.key;
    tr.dataset.call = r.call;
    for (const [, c] of COLS) { const td = document.createElement("td"); td.className = c; tr.append(td); }
    const call = cell(tr, 0);
    const btn = document.createElement("button");
    btn.type = "button"; btn.className = "rs-callbtn"; btn.setAttribute("data-cc-opener", "");
    const lotw = document.createElement("span");
    const rep = document.createElement("button");
    rep.type = "button"; rep.className = "rs-reply"; rep.textContent = "Reply";
    call.append(btn, lotw, rep);
    return tr;
  }

  function patchRow(tr, r) {
    const [label, cls] = NEED[r.need] || ["", "rs-none"];
    tr.className = `rs-row ${cls}${r.to_me ? " rs-me" : ""}${r.answer === "cq" ? "" : " rs-nocq"}`;
    tr.dataset.conn = String(snapConn);
    const btn = tr.querySelector(".rs-callbtn");
    if (btn.textContent !== r.call) btn.textContent = r.call;
    btn.setAttribute("aria-label", `Details for ${r.call}`);
    btn.title = `What the logbook says about ${r.call}`;
    const lotw = btn.nextElementSibling;
    lotw.className = r.lotw ? "rs-lotw" : "";
    lotw.title = r.lotw ? "uses LoTW" : "";
    lotw.textContent = r.lotw ? "L" : "";
    tr.querySelector(".rs-reply").setAttribute("aria-label", `Reply to ${r.call} in JTDX`);
    set(cell(tr, 1), r.cq ? `CQ${r.cq_word ? " " + esc(r.cq_word) : ""}` : r.to_me ? "<b>you</b>" : esc(r.to || ""));
    set(cell(tr, 2), esc(r.entity));
    cell(tr, 2).title = r.entity || "";       // a narrow pane cuts it short
    set(cell(tr, 3), esc(r.grid));
    set(cell(tr, 4), r.km != null ? `${esc(distU(r.km))}<span class="rs-c-brg"> ${esc(r.bearing)}°</span>` : "");
    set(cell(tr, 5), esc(r.snr));
    set(cell(tr, 6), esc(r.df));
    set(cell(tr, 7), esc(label));
    set(cell(tr, 8), esc(r.message));
    set(cell(tr, 9), `${esc(r.age)}s`);
  }

  // Each Reply button: enabled only while the decision allows it.
  function patchReplies() {
    for (const tr of trs.values()) {
      const b = tr.querySelector(".rs-reply"), r = rowsByKey.get(tr.dataset.key);
      const d = decide("reply", { key: tr.dataset.key, call: tr.dataset.call, conn: Number(tr.dataset.conn) });
      const ok = d.result === "reply";
      b.disabled = !ok;
      b.title = ok ? (r ? tipFor(r) : "") : d.why;
    }
  }

  window.addEventListener("rr-units", () => render());   // the page's distance unit changed

  function render() {
    if (!body || !els) return;
    const R = snap.roster;
    const status = snap.error ? snap.error : !R ? "Waiting for JTDX…" : "";
    let rows = R?.rows || [];
    if (opt.cq) rows = rows.filter((r) => r.cq || r.to_me);
    if (opt.needs) rows = rows.filter((r) => STRONG.includes(r.need) || r.to_me);
    const n = R?.needs;
    els.bar.hidden = !!snap.error || !R;
    if (R) {
      set(els.where, `<b>${esc(R.band || "?")}</b> ${esc(R.mode || "")} ${R.dial ? (R.dial / 1e6).toFixed(3) : ""}`);
      els.heard.textContent = `${(R.rows || []).length} heard`;
      set(els.dx, n ? `<span title="worked / confirmed">DXCC ${esc(n.dxcc_worked)}/${esc(n.dxcc_confirmed)} · grids ${esc(n.grids_worked)}/${esc(n.grids_confirmed)}</span>`
        : `<span class="lb-bad">needs: building…</span>`);
    }
    const empty = !status && !rows.length ? `Nothing ${opt.cq || opt.needs ? "matching the filters " : ""}heard in the last two minutes.` : "";
    els.status.textContent = status || empty;
    els.status.hidden = !(status || empty);
    els.hint.hidden = !rows.length;
    els.table.hidden = !rows.length;

    // Rows by key: reuse, patch, reorder, drop. Focus inside a row that
    // moves is put back on the same control; inside one that goes, on the
    // heading. Focus elsewhere is left alone.
    const act = document.activeElement;
    const focusTr = act && els.tbody.contains(act) ? act.closest(".rs-row") : null;
    const focusKey = focusTr?.dataset.key, focusWhat = act?.classList.contains("rs-reply") ? ".rs-reply" : ".rs-callbtn";
    const want = new Set(rows.map((r) => r.key));
    for (const [k, tr] of trs) if (!want.has(k)) { tr.remove(); trs.delete(k); }
    let at = els.tbody.firstElementChild;
    for (const r of rows) {
      let tr = trs.get(r.key);
      if (!tr) { tr = makeRow(r); trs.set(r.key, tr); }
      patchRow(tr, r);
      if (tr === at) at = at.nextElementSibling;
      else els.tbody.insertBefore(tr, at);
    }
    patchReplies();
    if (focusKey && document.activeElement !== act) {
      const tr = trs.get(focusKey);
      (tr ? tr.querySelector(focusWhat) : els.head)?.focus();
    }
  }

  addons.register("roster", {
    mount(b) { mount(b); },
    hello(s) { on = true; take(s || {}); render(); },
    event(m) {
      if (m.callcard) { window.callcard?.answer(m.callcard); return; }     // a call card's answer (static/callcard.js)
      if (m.roster) { on = true; take({ roster: m.roster }); alertFor(m.roster.rows || []); render(); }
    },
    off() { on = false; snap = {}; snapConn = null; rowsByKey.clear(); render(); },
    // UX plan 5.3: the snapshot plus the strong-needs counts (null: unknown),
    // and the first five of those rows for the Shack's Now row (PR 3b),
    // in the server's order (to you, then need, then signal), each with its
    // need's name, band and mode (its call card's context) and the Reply's
    // tooltip as this tab gives it.
    data() {
      const c = needCounts();
      return { ...snap, need_counts: c && { ...c, strong: c.strong.length,
        now: c.strong.slice(0, 5).map((r) => ({ key: r.key, call: r.call, need: r.need, label: (NEED[r.need] || [r.need])[0],
          entity: r.entity, snr: r.snr, to_me: r.to_me, grid: r.grid, band: r.band, mode: r.mode, tip: tipFor(r) })) } };
    },
    tab() {
      const rows = snap.roster?.rows || [];
      // A new DXCC is an opportunity, not a transmission (2026-12-12, UX
      // build PR 3: it lit the on-air dot): its own dot, said in the title.
      const top = rows.find((r) => r.need === "dxcc");
      return { dot: !snap.roster ? "off" : top ? "opp" : "ok",
               title: top ? `${top.call}: new DXCC` : `${rows.length} heard` };
    },
    card() {
      // The band strip's filter (PR 3a). It was a count of every row with
      // any need, which counted rows kept from the previous band and the
      // weak levels (unconfirmed, new call) alike.
      if (!snap.roster) return { state: "off", lines: [] };
      const c = needCounts();
      if (!c) return { state: "needs unknown", lines: ["the needs index is not ready"] };
      // The tag names what it counts (2026-11-23, was "N strong needs").
      return { state: `${c.strong.length} needed for DXCC or grids`, lines: c.strong.slice(0, 3).map((r) => `${esc(r.call)} — ${esc((NEED[r.need] || [r.need])[0])}`) };
    },
  });
})();
