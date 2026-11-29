"use strict";

// The CW panel (addons/cw.py; decoding in cw_skimmer.py and cw_activity.py).
//
//   On the band   where CW is keyed across the radio's scope (keyed now, or
//                 lately), strongest first; Tune puts the focus radio on it
//                 in CW.
//   Decoding      every signal in the receive audio, each its own line:
//                 frequency, speed, SNR, CQ, the callsigns heard (a click
//                 opens the call card), and the text as it comes. Zero-beat
//                 tunes the focus radio onto it in CW (it lands on the CW
//                 pitch). Filters: CQ only; a minimum SNR.
//   Log           what each finished signal said, newest first.
//   Send          type and Enter (typed ahead while one goes out), F1-F8
//                 macros with {MYCALL} {CALL} {RST} {NAME} {NR} {MYNAME}
//                 {MYQTH} (NR counts up after each use), speed (PgUp/PgDn),
//                 a repeated CQ that stops when someone answers, Esc stops.
//                 A callsign clicked anywhere becomes {CALL}. Everything is
//                 the radio server's to allow (cw_keyer.py): what it says
//                 (refused and why, sending, done, stopped) is shown as is.
//
// Every tune goes through api.tune (the station's tuneFocus: the lock, the
// focus radio, Winlink armed are its to refuse); nothing here keys the
// radio. Text from the air goes through esc(). Uses common.js (esc, toast,
// bandOf, fmtFreq if the page has it).

(() => {
  let body = null, snap = {}, api = null, rx = null, txEl = null;
  const DEFAULT_MACROS = [
    ["CQ", "CQ CQ DE {MYCALL} {MYCALL} K"],
    ["Exch", "{CALL} DE {MYCALL} TNX FER CALL UR RST {RST} {RST} <BT> NAME {MYNAME} QTH {MYQTH} <BT> HW? {CALL} DE {MYCALL} <KN>"],
    ["TU 73", "{CALL} TNX QSO 73 DE {MYCALL} <SK>"],
    ["My call", "{MYCALL}"],
    ["His call", "{CALL}"],
    ["AGN?", "AGN?"],
    ["Contest", "{CALL} 5NN {NR}"],
    ["QRZ?", "QRZ? DE {MYCALL}"],
  ];
  const tx = { wpm: 22, mycall: "", myname: "", myqth: "", call: "", rst: "599", name: "", nr: 1,
    macros: DEFAULT_MACROS, repeat: 3, gap: 8 };
  try { Object.assign(tx, JSON.parse(localStorage.getItem("cw.tx") || "{}")); } catch { /* defaults */ }
  const keepTx = () => { try { localStorage.setItem("cw.tx", JSON.stringify(tx)); } catch { /* private mode */ } };
  const view = { cqOnly: false, minSnr: 0, showLog: false };
  try { Object.assign(view, JSON.parse(localStorage.getItem("cw.view") || "{}")); } catch { /* defaults */ }
  const keep = () => { try { localStorage.setItem("cw.view", JSON.stringify(view)); } catch { /* private mode */ } };

  const khz = (f) => (Number.isFinite(f) ? (f / 1000).toFixed(2) : "?");
  const ago = (s) => (s < 60 ? `${Math.round(s)} s` : `${Math.round(s / 60)} min`);
  const when = (t) => new Date(t * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });

  function tune(f) {
    const b = typeof bandOf === "function" ? bandOf(f) : null;
    if (!b) { toast(`${khz(f)} kHz is not in a ham band here`, "warn"); return; }
    if (!api.canTune()) { toast("This page can't tune; use the station page.", "warn"); return; }
    Promise.resolve(api.tune({ band: b.label || `${b.n}m`, freq: f, mode: "CW", radio: snap.radio_id || undefined }))
      .then((r) => { if (r && r.ok === false && r.why && r.why !== "locked") toast(`CW: not tuned (${r.why})`, "warn"); });
  }

  function calls(list) {
    return (list || []).map((c) => `<button type="button" class="cw-call" data-call="${esc(c)}">${esc(c)}</button>`).join(" ");
  }

  function head() {
    const s = snap;
    const scope = !s.scope ? "" : s.scope_error ? ` · scope: ${esc(s.scope_error)}` : " · scope: watching";
    const stat = s.error ? `<div class="cw-warn">${esc(s.error)}</div>`
      : s.listening ? `<div class="stat">Listening to ${esc(s.radio || "the radio")}${scope}. Open the filter wide (1.2 kHz or more, or USB) to see more than one signal.</div>`
        : `<div class="stat">Not listening yet.</div>`;
    return `${stat}<div class="cw-bar">
      <label><input type="checkbox" class="cw-cq" ${view.cqOnly ? "checked" : ""}> CQ only</label>
      <label>SNR at least <select class="cw-snr">${[0, 6, 10, 15, 20].map((v) =>
        `<option value="${v}" ${v === view.minSnr ? "selected" : ""}>${v} dB</option>`).join("")}</select></label>
      <button type="button" class="chip chip-mini cw-clear" title="Start every decoder over">Clear</button>
      <button type="button" class="chip chip-mini cw-logbtn">${view.showLog ? "Hide" : "Show"} log (${(s.log || []).length})</button>
    </div>`;
  }

  function band() {
    const a = (snap.activity || []).slice(0, 20);
    if (!snap.scope) return "";
    if (!a.length) return `<div class="cw-sec"><b>On the band</b> <span class="stat">nothing keyed on the scope's span yet</span></div>`;
    const rows = a.map((e) => `<div class="cw-act ${e.keyed ? "cw-on" : "cw-fade"}">
        <span class="cw-f">${khz(e.hz)}</span>
        <span class="cw-meta">${Number(e.db)} over the floor · ${e.keyed ? "keyed now" : `last keyed ${ago(e.last_s)} ago`} · busy ${Math.round(e.busy_s)} s of the last minute</span>
        <button type="button" class="chip chip-mini cw-tune" data-f="${Number(e.hz)}">Tune</button></div>`).join("");
    return `<div class="cw-sec"><b>On the band</b>${rows}</div>`;
  }

  function channels() {
    let ch = snap.channels || [];
    ch = ch.filter((c) => (!view.cqOnly || c.cq) && (c.snr_db == null || c.snr_db >= view.minSnr));
    if (!ch.length) return `<div class="cw-sec"><b>Decoding</b> <span class="stat">${(snap.channels || []).length ? "nothing matches the filter" : "no CW in the passband yet"}</span></div>`;
    const rows = ch.map((c) => `<div class="cw-ch" data-id="${Number(c.id)}">
        <div class="cw-ch-head">
          <span class="cw-f">${c.rf ? khz(c.rf) : `${Math.round(c.hz)} Hz`}</span>
          <span class="cw-meta">${c.wpm ? `${Number(c.wpm)} WPM` : "measuring speed"} · ${Number(c.snr_db)} dB${c.cq ? ` · <b class="cw-cqtag">CQ</b>` : ""}${c.de ? ` · de ${esc(c.de)}` : ""}</span>
          ${calls(c.calls)}
          ${c.rf ? `<button type="button" class="chip chip-mini cw-tune" data-f="${Number(c.rf)}" title="Tune onto it in CW: zero-beat">Zero-beat</button>` : ""}
        </div>
        <div class="cw-text">${esc(c.text || "")}</div></div>`).join("");
    return `<div class="cw-sec"><b>Decoding</b>${rows}</div>`;
  }

  function logList() {
    if (!view.showLog) return "";
    const l = snap.log || [];
    if (!l.length) return `<div class="cw-sec"><b>Log</b> <span class="stat">nothing finished yet</span> </div>`;
    return `<div class="cw-sec"><b>Log</b> <button type="button" class="chip chip-mini cw-logclear">Clear log</button>${l.map((e) =>
      `<div class="cw-log"><span class="cw-meta">${when(e.at)}–${when(e.end)} · ${e.rf ? `${khz(e.rf)} kHz` : "?"}${e.wpm ? ` · ${Number(e.wpm)} WPM` : ""}${e.cq ? " · CQ" : ""} · ${esc(e.why)}</span>
        ${calls(e.calls)}<div class="cw-text">${esc(e.text)}</div></div>`).join("")}</div>`;
  }

  function render() {
    if (!rx) return;
    rx.innerHTML = `${head()}${band()}${channels()}${logList()}`;
    const q = (s) => rx.querySelector(s);
    q(".cw-cq").onchange = (e) => { view.cqOnly = e.target.checked; keep(); render(); };
    q(".cw-snr").onchange = (e) => { view.minSnr = Number(e.target.value) || 0; keep(); render(); };
    q(".cw-clear").onclick = () => api.send("clear");
    q(".cw-logbtn").onclick = () => { view.showLog = !view.showLog; keep(); render(); };
    const lc = q(".cw-logclear");
    if (lc) lc.onclick = () => api.send("log_clear");
    rx.querySelectorAll(".cw-tune").forEach((b) => { b.onclick = () => tune(Number(b.dataset.f)); });
    txStatus();
    rx.querySelectorAll(".cw-call").forEach((b) => {
      // A click makes it {CALL}; a double click opens its call card.
      b.onclick = (e) => { e.stopPropagation(); setCall(b.dataset.call); };
      b.ondblclick = (e) => {
        e.stopPropagation();
        if (window.callcard) window.callcard.open(b.dataset.call, b, { mode: "CW" });
      };
    });
  }

  // ---- send

  function fill(t) {
    const vals = { MYCALL: tx.mycall, CALL: tx.call, RST: tx.rst, NAME: tx.name, NR: String(tx.nr).padStart(3, "0"),
      MYNAME: tx.myname, MYQTH: tx.myqth };
    const missing = [];
    const out = String(t).replace(/\{([A-Z]+)\}/g, (m, k) => {
      if (!(k in vals)) return m;
      if (!vals[k]) missing.push(k);
      return vals[k] || "";
    });
    return { text: out.replace(/\s+/g, " ").trim(), missing, usedNr: /\{NR\}/.test(t) };
  }

  function sendText(t, opts = {}) {
    if (snap.radio_cw && snap.radio_cw.wired === false) { toast("Sending CW isn't wired for this radio.", "warn"); return; }
    const f = fill(t);
    if (f.missing.length) { toast(`CW: fill in ${f.missing.map((k) => `{${k}}`).join(", ")} first`, "warn"); return; }
    if (!f.text) return;
    const extra = { text: f.text, wpm: tx.wpm };
    if (opts.repeat) { extra.repeat = tx.repeat; extra.gap = tx.gap; }
    api.send("send", extra);
    if (f.usedNr) { tx.nr += 1; keepTx(); syncFields(); }
  }

  function setCall(c) {
    tx.call = String(c || "").toUpperCase();
    keepTx(); syncFields();
    toast(`CW: {CALL} is ${tx.call}`);
  }

  function field(k, label, size) {
    return `<label>${label} <input class="cw-in" data-k="${k}" size="${size}" spellcheck="false" autocomplete="off"></label>`;
  }

  function buildTx() {
    txEl.innerHTML = `<div class="cw-sec cw-send"><b>Send</b>
      <div class="cw-bar">
        <label>Speed <button type="button" class="chip chip-mini cw-slow" title="PgDn">−</button>
          <input class="cw-in cw-wpm" data-k="wpm" size="3"> WPM
          <button type="button" class="chip chip-mini cw-fast" title="PgUp">+</button></label>
        ${field("call", "Call", 9)}${field("rst", "RST", 4)}${field("name", "Name", 8)}${field("nr", "Nr", 4)}
        <button type="button" class="chip cw-stop" title="Esc">Stop</button>
      </div>
      <div class="cw-bar">${field("mycall", "My call", 9)}${field("myname", "My name", 8)}${field("myqth", "My QTH", 10)}
        <label><input type="checkbox" class="cw-rep"> Repeat CQ</label>
        <label>× <input class="cw-in" data-k="repeat" size="2"></label>
        <label>every <input class="cw-in" data-k="gap" size="2"> s</label>
      </div>
      <div class="cw-macros">${tx.macros.map((m, i) =>
        `<button type="button" class="chip cw-macro" data-i="${i}" title="${esc(m[1])}">F${i + 1} ${esc(m[0])}</button>`).join("")}
        <button type="button" class="chip chip-mini cw-edit" title="Edit the macros">Edit</button></div>
      <input class="cw-line" placeholder="Type, Enter sends (Esc stops)" spellcheck="false" autocomplete="off">
      <div class="cw-txstat stat"></div></div>`;
    const q = (sel) => txEl.querySelector(sel);
    txEl.querySelectorAll(".cw-in").forEach((el) => {
      el.onchange = () => {
        const k = el.dataset.k;
        if (["wpm", "nr", "repeat", "gap"].includes(k)) {
          const n = parseInt(el.value, 10);
          const lim = { wpm: [6, 48], nr: [1, 99999], repeat: [1, 10], gap: [3, 60] }[k];
          if (Number.isFinite(n)) tx[k] = Math.max(lim[0], Math.min(lim[1], n));
        } else tx[k] = ["call", "mycall"].includes(k) ? el.value.trim().toUpperCase() : el.value.trim();
        keepTx(); syncFields();
      };
    });
    const speed = (d) => { tx.wpm = Math.max(6, Math.min(48, tx.wpm + d)); keepTx(); syncFields(); };
    q(".cw-slow").onclick = () => speed(-2);
    q(".cw-fast").onclick = () => speed(2);
    q(".cw-stop").onclick = () => api.send("abort");
    txEl.querySelectorAll(".cw-macro").forEach((b) => {
      b.onclick = () => {
        const i = Number(b.dataset.i);
        sendText(tx.macros[i][1], { repeat: i === 0 && q(".cw-rep").checked });
      };
    });
    q(".cw-edit").onclick = editMacros;
    const line = q(".cw-line");
    line.onkeydown = (e) => {
      if (e.key === "Enter" && line.value.trim()) { e.preventDefault(); sendText(line.value); line.value = ""; }
    };
    // Keys anywhere in the panel: F1-F8 macros, Esc stops, PgUp/PgDn speed.
    body.onkeydown = (e) => {
      const m = /^F([1-8])$/.exec(e.key);
      if (m) { e.preventDefault(); txEl.querySelectorAll(".cw-macro")[Number(m[1]) - 1]?.click(); }
      else if (e.key === "Escape") { e.preventDefault(); api.send("abort"); }
      else if (e.key === "PageUp") { e.preventDefault(); speed(2); }
      else if (e.key === "PageDown") { e.preventDefault(); speed(-2); }
    };
    syncFields();
  }

  function editMacros() {
    const lines = tx.macros.map((m, i) => `F${i + 1} ${m[0]} = ${m[1]}`).join("\n");
    const v = window.prompt("One per line: F<n> <label> = <text>.  Fields: {MYCALL} {CALL} {RST} {NAME} {NR} {MYNAME} {MYQTH}; prosigns <AR> <SK> <KN> <BT>.", lines);
    if (v == null) return;
    const out = DEFAULT_MACROS.map((m) => m.slice());
    for (const row of v.split("\n")) {
      const r = /^F([1-8])\s+(.+?)\s*=\s*(.*)$/.exec(row.trim());
      if (r) out[Number(r[1]) - 1] = [r[2].slice(0, 12), r[3].slice(0, 200)];
    }
    tx.macros = out; keepTx(); buildTx();
  }

  function syncFields() {
    if (!txEl) return;
    txEl.querySelectorAll(".cw-in").forEach((el) => {
      if (document.activeElement !== el) el.value = tx[el.dataset.k] ?? "";
    });
  }

  function txStatus() {
    if (!txEl) return;
    const el = txEl.querySelector(".cw-txstat");
    if (!el) return;
    const t = snap.tx, q = snap.queue || [], r = snap.repeat;
    const wired = !(snap.radio_cw && snap.radio_cw.wired === false);
    let line = !wired ? "Sending CW isn't wired for this radio." : "";
    if (t && t.state === "sending") line = `Sending at ${Number(t.wpm)} WPM (${Number(t.secs)} s): ${t.text}`;
    else if (t && t.state === "asked") line = `Asking the radio: ${t.text}`;
    else if (t && t.state === "refused") line = `Not sent: ${t.why}`;
    else if (t && t.state === "stopped") line = `Stopped: ${t.why}`;
    else if (t && t.state === "done") line = `Sent: ${t.text}`;
    else if (t && t.state === "unknown") line = String(t.why || "");
    if (q.length) line += ` · waiting: ${q.join(" | ")}`;
    if (r) line += ` · repeating ${r.left} more, ${r.gap} s apart, until answered`;
    if (!wired) line = "Sending CW isn't wired for this radio.";       // whatever was said before
    el.textContent = line;                         // text from the radio: never HTML
    el.classList.toggle("cw-warn", !!t && (t.state === "refused" || t.state === "stopped"));
  }

  // Text arrives in pieces; only the lines that changed are redrawn, so a
  // fast operator does not rebuild the whole panel ten times a second.
  function text(m) {
    const by = {};
    for (const c of m.channels || []) by[c.id] = c;
    const list = snap.channels || (snap.channels = []);
    for (const id of Object.keys(m.text || {})) {
      const c = by[id];
      if (!c) continue;
      const i = list.findIndex((x) => String(x.id) === String(id));
      if (i < 0) list.push(c); else list[i] = c;
    }
    render();
  }

  function event(m) {
    if (m.event === "status") { snap.error = m.error; snap.listening = m.listening; snap.scope_error = m.scope_error; }
    else if (m.event === "text") { text(m); return; }
    else if (m.event === "list") { snap.channels = m.channels; snap.activity = m.activity; }
    else if (m.event === "logged") snap.log = [m.entry].concat(snap.log || []).slice(0, 100);
    else if (m.event === "log") snap.log = m.log || [];
    else if (m.event === "tx") { snap.tx = m.tx; snap.queue = m.queue; snap.repeat = m.repeat; txStatus(); return; }
    else if (m.event === "radio_cw") { snap.radio_cw = m.radio_cw; txStatus(); return; }
    render();
  }

  addons.register("cw", {
    mount(b, a) {
      body = b; api = a;
      body.innerHTML = `<div class="cw"><div class="cw-txhost"></div><div class="cw-rxhost"></div></div>`;
      txEl = body.querySelector(".cw-txhost"); rx = body.querySelector(".cw-rxhost");
      buildTx(); render();
    },
    hello(s) { snap = s || {}; render(); },
    event,
    off() { snap = {}; render(); txStatus(); },
    data() { return snap; },
    tab() {
      const n = (snap.channels || []).length, cq = (snap.channels || []).filter((c) => c.cq).length;
      return { dot: snap.error ? "off" : "ok", badge: cq ? "CQ" : n ? String(n) : "",
        title: "Morse on the air: every CW signal decoded at once" };
    },
    card() {
      const n = (snap.channels || []).length, k = (snap.activity || []).filter((e) => e.keyed).length;
      return { state: snap.error ? "off" : "on",
        lines: [snap.error ? esc(snap.error) : `${n} decoding · ${k} keyed on the scope`] };
    },
  });
})();
