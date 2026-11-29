"use strict";

// The CW panel (addons/cw.py; decoding in cw_skimmer.py and cw_activity.py).
//
//   Status card   the radio, its frequency and mode, listening or not, and a
//                 "ready to send" checklist: the radio server offers CW (an
//                 older one doesn't, and is refused here and in the add-on),
//                 the radio is in CW (one click puts it there), your call is
//                 set. Red while the radio is on the air.
//   How to use    numbered steps, open until your call is set, then folded.
//   Send          two clearly separate stations: THEIR station (the one you
//                 work: call, name, the RST you give, a contest serial) and
//                 MY station
//                 (yours, set once: call, name, QTH). Their call and name
//                 fill themselves from the signal you're listening to (the
//                 one you last tuned or zero-beat, else the one within
//                 FOLLOW_HZ of the dial): the call after DE, else one heard
//                 at least twice, never yours; a name after NAME or OP. A
//                 value you typed or a callsign you clicked is never
//                 overwritten until you tune to another signal. F1-F8, each
//                 showing what it will send right now, edited in place.
//                 Type and Enter (typed ahead while one goes out), speed
//                 (PgUp/PgDn), a repeated CQ that stops when someone answers,
//                 Esc stops. Everything is the radio server's to allow
//                 (cw_keyer.py): what it says (refused and why, sending,
//                 done, stopped) is shown as is.
//   Decoding      every signal in the receive audio, each a card: frequency,
//                 speed, SNR, CQ, the callsigns heard (click: their call;
//                 double click: the call card), the text as it comes.
//                 Zero-beat tunes the focus radio onto it in CW. Filters: CQ
//                 only; a minimum SNR.
//   On the band   where CW is keyed across the radio's scope (keyed now, or
//                 lately), strongest first; Tune puts the focus radio on it.
//   Log           what each finished signal said, newest first.
//
// Every tune goes through api.tune (the station's tuneFocus: the lock, the
// focus radio, Winlink armed are its to refuse); nothing here keys the
// radio. Text from the air goes through esc() or textContent. Uses common.js
// (esc, toast, bandOf, fmtFreq).

(() => {
  let body = null, snap = {}, api = null, rx = null, txEl = null, headEl = null, guideEl = null;
  const DEFAULT_MACROS = [
    ["CQ", "CQ CQ DE {MYCALL} {MYCALL} K"],
    ["Answer", "{CALL} DE {MYCALL} TNX FER CALL UR RST {RST} {RST} <BT> NAME {MYNAME} QTH {MYQTH} <BT> HW? {CALL} DE {MYCALL} <KN>"],
    ["TU 73", "{CALL} TNX QSO 73 DE {MYCALL} <SK>"],
    ["My call", "{MYCALL}"],
    ["Their call", "{CALL}"],
    ["AGN?", "AGN?"],
    ["Contest", "{CALL} 5NN {NR}"],
    ["QRZ?", "QRZ? DE {MYCALL}"],
  ];
  // What each field is, in words: the macro editor and the previews say these.
  const FIELDS = {
    CALL: "their call", NAME: "their name", RST: "the RST you give", NR: "your contest serial",
    MYCALL: "your call", MYNAME: "your name", MYQTH: "your QTH",
  };
  const tx = { wpm: 22, mycall: "", myname: "", myqth: "", call: "", rst: "599", name: "", nr: 1,
    macros: DEFAULT_MACROS, repeat: 3, gap: 8 };
  try { Object.assign(tx, JSON.parse(localStorage.getItem("cw.tx") || "{}")); } catch { /* defaults */ }
  // Labels from before 2026-11-29 that read ambiguously: renamed where untouched.
  const OLD_LABELS = { "His call": "Their call", "Exch": "Answer" };
  tx.macros = (Array.isArray(tx.macros) && tx.macros.length === 8 ? tx.macros : DEFAULT_MACROS).map((m, i) =>
    (OLD_LABELS[m[0]] && DEFAULT_MACROS[i][1] === m[1] ? [OLD_LABELS[m[0]], m[1]] : m));
  const keepTx = () => { try { localStorage.setItem("cw.tx", JSON.stringify(tx)); } catch { /* private mode */ } };
  const view = { cqOnly: false, minSnr: 0, showLog: false, guide: null };
  try { Object.assign(view, JSON.parse(localStorage.getItem("cw.view") || "{}")); } catch { /* defaults */ }
  const keep = () => { try { localStorage.setItem("cw.view", JSON.stringify(view)); } catch { /* private mode */ } };
  let editing = false;
  let follow = null;                 // the channel id you tuned or zero-beat onto
  const FOLLOW_HZ = 150;             // a channel this close to the dial is the one you're listening to
  // Saved before auto-fill existed (2026-11-29): no saved value was typed as a hold.
  if (tx.callAuto === undefined) tx.callAuto = true;
  if (tx.nameAuto === undefined) tx.nameAuto = true;

  const khz = (f) => (Number.isFinite(f) ? (f / 1000).toFixed(2) : "?");
  const ago = (s) => (s < 60 ? `${Math.round(s)} s` : `${Math.round(s / 60)} min`);
  const when = (t) => new Date(t * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
  const mhz = (f) => (typeof fmtFreq === "function" ? fmtFreq(f) : (f / 1e6).toFixed(6));
  const pct = (v, top) => Math.max(4, Math.min(100, Math.round((100 * (Number(v) || 0)) / top)));

  function tune(f, said, chId = null) {
    if (chId != null) {
      // A new signal: whoever it is fills their call and name again.
      follow = chId; tx.callAuto = true; tx.nameAuto = true; keepTx();
      render();
    }
    const b = typeof bandOf === "function" ? bandOf(f) : null;
    if (!b) { toast(`${khz(f)} kHz is not in a ham band here`, "warn"); return; }
    if (!api.canTune()) { toast("This page can't tune; use the station page.", "warn"); return; }
    Promise.resolve(api.tune({ band: b.label || `${b.n}m`, freq: f, mode: "CW", radio: snap.radio_id || undefined }))
      .then((r) => {
        if (r && r.ok === false && r.why && r.why !== "locked") toast(`CW: not tuned (${r.why})`, "warn");
        else if (said) toast(said);
      });
  }

  function calls(list) {
    return (list || []).map((c) => `<button type="button" class="cw-call${c === tx.call ? " on" : ""}" data-call="${esc(c)}"
      title="Click: work this station (fills their call). Double-click: the call card.">${esc(c)}</button>`).join("");
  }

  // ---- why sending would be refused, before the radio is even asked

  function serverWhy() {
    const rc = snap.radio_cw || {};
    if (!("wired" in rc)) return "The radio's server doesn't offer CW sending: it's older than this tab, or still connecting. Run ranch-radio update while the radio is idle.";
    if (!rc.wired) return "Sending CW isn't wired for this radio.";
    return null;
  }

  // ---- the status card

  function head() {
    const s = snap, d = s.dial || {}, rc = s.radio_cw || {};
    const onAir = !!d.tx || (!!s.tx && s.tx.state === "sending");
    const cwMode = d.mode === "CW" || d.mode === "CW-R";
    const listen = s.error ? `<span class="pill pill-bad"><i></i>${esc(s.error)}</span>`
      : s.listening ? `<span class="pill pill-ok"><i></i>Listening</span>`
        : `<span class="pill pill-wait"><i></i>Not listening yet</span>`;
    const scope = !s.scope ? "" : s.scope_error ? `<span class="pill pill-ghost">Scope: ${esc(s.scope_error)}</span>`
      : `<span class="pill pill-ghost">Scope: watching</span>`;
    const sw = serverWhy();
    const cls = String(rc.license_class || "general").replace(/^./, (c) => c.toUpperCase());
    const checks = [
      [!sw, sw ? ("wired" in rc ? "This radio can't send CW" : "Radio server needs an update") : `Keyer ready · ${esc(cls)} privileges`,
        sw || "The radio checks your privileges at the band edges before it keys."],
      [cwMode, cwMode ? `In ${esc(d.mode)}` : d.mode ? `In ${esc(d.mode)}: sending needs CW` : "Mode unknown",
        cwMode ? "" : "The radio only sends CW in CW mode."],
      [!!tx.mycall, tx.mycall ? `You are ${esc(tx.mycall)}` : "Set your call below", "Your call goes into every macro."],
    ];
    const fix = !cwMode && Number.isFinite(d.freq) && d.freq > 0
      ? `<button type="button" class="chip chip-mini cw-tocw" title="Keep the frequency, switch the mode to CW">Switch to CW</button>` : "";
    return `<div class="panel cw-headcard${onAir ? " onair" : ""}">
      <div class="cw-head-top">
        <div class="cw-dial">
          <span class="label">${esc(s.radio || "Radio")}</span>
          <span class="cw-dial-f">${Number.isFinite(d.freq) && d.freq > 0 ? mhz(d.freq) : "–.–––.–––"}</span>
          ${d.mode ? `<span class="badge">${esc(d.mode)}</span>` : ""}
          ${onAir ? `<span class="badge badge-tx">ON THE AIR</span>` : ""}
        </div>
        <div class="cw-pills">${listen}${scope}</div>
      </div>
      <div class="cw-ready"><span class="label">Ready to send</span>
        ${checks.map(([ok, txt, tip]) => `<span class="cw-check ${ok ? "ok" : "no"}" title="${esc(tip)}">${ok ? "✓" : "!"} ${txt}</span>`).join("")}
        ${fix}
      </div>
    </div>`;
  }

  function renderHead() {
    if (!headEl) return;
    headEl.innerHTML = head();
    const b = headEl.querySelector(".cw-tocw");
    if (b) b.onclick = () => tune(Number(snap.dial.freq), "CW: switching the radio to CW");
  }

  // ---- the guide

  function buildGuide() {
    const open = view.guide == null ? !tx.mycall : view.guide;
    guideEl.innerHTML = `<details class="panel cw-guide" ${open ? "open" : ""}>
      <summary><span class="label">How to use the CW tab</span></summary>
      <ol>
        <li><b>Set My station once</b> (your call, name and QTH, below). The macros fill them in for you.</li>
        <li><b>Open the receive filter wide</b>: USB, or CW at 1.2 kHz or more. The decoder reads every signal in the passband at once.</li>
        <li><b>Find someone.</b> <i>On the band</i> lists CW keyed across the scope; <b>Tune</b> goes there. Each signal you can hear gets a card under <i>Decoding</i>.</li>
        <li><b>Pick a station.</b> Click its callsign: it becomes <b>Their call</b>. Double-click for the call card. <b>Zero-beat</b> puts the signal right on your CW pitch.</li>
        <li><b>Send.</b> The radio must be in CW, inside your privileges. <kbd>F1</kbd> calls CQ, <kbd>F2</kbd> answers with your report, name and QTH, <kbd>F3</kbd> signs off. Or type a line and press <kbd>Enter</kbd>. Each key shows exactly what it will send.</li>
        <li><b>Stop at once</b> with <kbd>Esc</kbd> or <b>Stop</b>. <kbd>PgUp</kbd>/<kbd>PgDn</kbd> change speed by 2 WPM.</li>
      </ol>
      <p class="cw-hint">Prosigns go in angle brackets: &lt;AR&gt; end of message, &lt;KN&gt; over to you only, &lt;BT&gt; pause, &lt;SK&gt; end of contact.</p>
    </details>`;
    const d = guideEl.querySelector("details");
    d.ontoggle = () => { view.guide = d.open; keep(); };
  }

  // ---- receive

  function band() {
    if (!snap.scope) return "";
    const a = (snap.activity || []).slice(0, 20);
    const rows = !a.length ? `<div class="cw-empty">Nothing keyed across the scope's span yet.</div>`
      : a.map((e) => `<div class="cw-act ${e.keyed ? "cw-on" : "cw-fade"}">
        <span class="cw-dot" title="${e.keyed ? "keyed now" : "quiet now"}"></span>
        <span class="cw-f">${khz(e.hz)}</span>
        <span class="cw-bar-db" title="${Number(e.db)} dB over the floor"><i style="width:${pct(e.db, 40)}%"></i></span>
        <span class="cw-meta">${e.keyed ? "keyed now" : `${ago(e.last_s)} ago`} · busy ${Math.round(e.busy_s)} s/min</span>
        <button type="button" class="chip chip-mini cw-tune" data-f="${Number(e.hz)}">Tune</button></div>`).join("");
    return `<div class="panel cw-sec cw-bandcard"><div class="cw-sec-head"><h3>On the band</h3>
      <span class="cw-sub">CW on the scope, strongest first</span></div>${rows}</div>`;
  }

  function channels() {
    const all = snap.channels || [], listened = listenedTo();
    const ch = all.filter((c) => (!view.cqOnly || c.cq) && (c.snr_db == null || c.snr_db >= view.minSnr));
    const rows = !ch.length ? `<div class="cw-empty">${all.length ? "Nothing matches the filter."
      : "No CW in the passband yet. Tune to a signal, or open the filter wider."}</div>`
      : ch.map((c) => `<div class="cw-ch${c.cq ? " cq" : ""}${listened && c.id === listened.id ? " listening" : ""}" data-id="${Number(c.id)}">
        <div class="cw-ch-head">
          <span class="cw-f">${c.rf ? khz(c.rf) : `${Math.round(c.hz)} Hz`}</span>
          ${listened && c.id === listened.id ? `<span class="cw-listen" title="Their call and name fill from this signal">◉ listening</span>` : ""}
          ${c.cq ? `<b class="cw-cqtag">CQ</b>` : ""}
          <span class="cw-meta">${c.wpm ? `${Number(c.wpm)} WPM` : "measuring speed"}${c.de ? ` · de ${esc(c.de)}` : ""}</span>
          <span class="cw-bar-db" title="${Number(c.snr_db)} dB SNR"><i style="width:${pct(c.snr_db, 30)}%"></i></span>
          <span class="cw-meta">${Number(c.snr_db)} dB</span>
          <span class="cw-calls">${calls(c.calls)}</span>
          ${c.rf ? `<button type="button" class="chip chip-mini cw-tune" data-f="${Number(c.rf)}" title="Tune onto it in CW, right on your pitch">Zero-beat</button>` : ""}
        </div>
        <div class="cw-text">${esc(c.text || "")}</div></div>`).join("");
    return `<div class="panel cw-sec cw-deccard"><div class="cw-sec-head"><h3>Decoding</h3>
      <span class="cw-sub">every signal in the receive audio</span>
      <span class="cw-tools">
        <label><input type="checkbox" class="cw-cq" ${view.cqOnly ? "checked" : ""}> CQ only</label>
        <label>SNR ≥ <select class="cw-snr">${[0, 6, 10, 15, 20].map((v) =>
          `<option value="${v}" ${v === view.minSnr ? "selected" : ""}>${v} dB</option>`).join("")}</select></label>
        <button type="button" class="chip chip-mini cw-clear" title="Start every decoder over">Clear</button>
        <button type="button" class="chip chip-mini cw-logbtn">${view.showLog ? "Hide" : "Show"} log (${(snap.log || []).length})</button>
      </span></div>${rows}</div>`;
  }

  function logList() {
    if (!view.showLog) return "";
    const l = snap.log || [];
    const rows = !l.length ? `<div class="cw-empty">Nothing finished yet.</div>` : l.map((e) =>
      `<div class="cw-log"><span class="cw-meta">${when(e.at)}–${when(e.end)} · ${e.rf ? `${khz(e.rf)} kHz` : "?"}${e.wpm ? ` · ${Number(e.wpm)} WPM` : ""}${e.cq ? " · CQ" : ""} · ${esc(e.why)}</span>
        <span class="cw-calls">${calls(e.calls)}</span><div class="cw-text">${esc(e.text)}</div></div>`).join("");
    return `<div class="panel cw-sec"><div class="cw-sec-head"><h3>Log</h3>
      <span class="cw-sub">what each finished signal said, newest first</span>
      <span class="cw-tools">${l.length ? `<button type="button" class="chip chip-mini cw-logclear">Clear log</button>` : ""}</span></div>${rows}</div>`;
  }

  // ---- who you're listening to

  function listenedTo() {
    const list = snap.channels || [];
    if (follow != null) {
      const c = list.find((x) => x.id === follow);
      if (c) return c;
    }
    const d = (snap.dial || {}).freq;
    if (!Number.isFinite(d)) return null;
    let best = null;
    for (const c of list) {
      if (!Number.isFinite(c.rf) || Math.abs(c.rf - d) > FOLLOW_HZ) continue;
      if (!best || Math.abs(c.rf - d) < Math.abs(best.rf - d)) best = c;
    }
    return best;
  }

  const mine = (c) => !!tx.mycall && (c === tx.mycall || c.split("/").includes(tx.mycall));

  // Their call from a channel: the sender after DE, else a call heard at
  // least twice (once is often a misread), never yours.
  function callOf(c) {
    if (c.de && !mine(c.de)) return c.de;
    let best = null, n = 1;
    for (const [k, v] of Object.entries(c.counts || {})) if (!mine(k) && v > n) { best = k; n = v; }
    return best;
  }

  function autoFill() {
    const c = listenedTo();
    if (!c) return false;
    let changed = false;
    const call = callOf(c);
    if (call && tx.callAuto && tx.call !== call) {
      tx.call = call; tx.callFrom = c.rf || null; changed = true;
      if (tx.nameAuto) tx.name = "";                // a new station: its name is not the last one's
    }
    // A name only from the sender's own words (the channel's DE is them).
    if (c.name && tx.nameAuto && c.de && c.de === tx.call && tx.name !== c.name.charAt(0) + c.name.slice(1).toLowerCase()) {
      tx.name = c.name.charAt(0) + c.name.slice(1).toLowerCase(); changed = true;
    }
    if (changed) { keepTx(); syncFields(); }
    return changed;
  }

  function render() {
    autoFill();
    renderHead();
    if (!rx) return;
    rx.innerHTML = `<div class="cw-rxgrid">${channels()}${band()}</div>${logList()}`;
    const q = (s) => rx.querySelector(s);
    q(".cw-cq").onchange = (e) => { view.cqOnly = e.target.checked; keep(); render(); };
    q(".cw-snr").onchange = (e) => { view.minSnr = Number(e.target.value) || 0; keep(); render(); };
    q(".cw-clear").onclick = () => api.send("clear");
    q(".cw-logbtn").onclick = () => { view.showLog = !view.showLog; keep(); render(); };
    const lc = q(".cw-logclear");
    if (lc) lc.onclick = () => api.send("log_clear");
    rx.querySelectorAll(".cw-tune").forEach((b) => {
      const ch = b.closest(".cw-ch");
      b.onclick = () => tune(Number(b.dataset.f), null, ch ? Number(ch.dataset.id) : -1);
    });
    rx.querySelectorAll(".cw-call").forEach((b) => {
      b.onclick = (e) => { e.stopPropagation(); setCall(b.dataset.call); };
      b.ondblclick = (e) => {
        e.stopPropagation();
        if (window.callcard) window.callcard.open(b.dataset.call, b, { mode: "CW" });
      };
    });
    txStatus();
  }

  // ---- send

  function vals() {
    return { MYCALL: tx.mycall, CALL: tx.call, RST: tx.rst, NAME: tx.name, NR: String(tx.nr).padStart(3, "0"),
      MYNAME: tx.myname, MYQTH: tx.myqth };
  }

  function fill(t) {
    const v = vals(), missing = [];
    const out = String(t).replace(/\{([A-Z]+)\}/g, (m, k) => {
      if (!(k in v)) return m;
      if (!v[k]) missing.push(k);
      return v[k] || "";
    });
    return { text: out.replace(/\s+/g, " ").trim(), missing, usedNr: /\{NR\}/.test(t) };
  }

  // What a macro sends right now, with a gap named where a field is empty.
  function preview(t) {
    const v = vals();
    return String(t).replace(/\{([A-Z]+)\}/g, (m, k) => (k in v ? v[k] || `‹${FIELDS[k]}›` : m)).replace(/\s+/g, " ").trim();
  }

  function sendText(t, opts = {}) {
    const sw = serverWhy();
    if (sw) { toast(`CW: ${sw}`, "warn"); return; }
    const f = fill(t);
    if (f.missing.length) { toast(`CW: fill in ${f.missing.map((k) => `{${k}} (${FIELDS[k]})`).join(", ")} first`, "warn"); return; }
    if (!f.text) return;
    const extra = { text: f.text, wpm: tx.wpm };
    if (opts.repeat) { extra.repeat = tx.repeat; extra.gap = tx.gap; }
    api.send("send", extra);
    if (f.usedNr) { tx.nr += 1; keepTx(); syncFields(); }
  }

  function setCall(c) {
    tx.call = String(c || "").toUpperCase();
    tx.callAuto = false;                              // your choice: kept until you tune elsewhere
    keepTx(); syncFields(); render();
    toast(`CW: working ${tx.call}`);
  }

  function field(k, label, size, hint, cls = "") {
    return `<label class="cw-field ${cls}"><span>${label}</span>
      <input class="cw-in" data-k="${k}" size="${size}" spellcheck="false" autocomplete="off" title="${esc(hint)}" placeholder="${esc(hint)}"></label>`;
  }

  function macrosHtml() {
    if (editing) {
      return `<div class="cw-medit">${tx.macros.map((m, i) => `<div class="cw-mrow"><kbd>F${i + 1}</kbd>
          <input class="cw-mlabel" data-i="${i}" maxlength="12" value="${esc(m[0])}" spellcheck="false">
          <input class="cw-mtext" data-i="${i}" maxlength="200" value="${esc(m[1])}" spellcheck="false"></div>`).join("")}
        <p class="cw-hint">Fields: ${Object.entries(FIELDS).map(([k, v]) => `<code>{${k}}</code> ${v}`).join(" · ")}.
          Prosigns: <code>&lt;AR&gt;</code> <code>&lt;SK&gt;</code> <code>&lt;KN&gt;</code> <code>&lt;BT&gt;</code>.</p>
        <div class="cw-mbtns"><button type="button" class="chip on cw-msave">Save</button>
          <button type="button" class="chip cw-mcancel">Cancel</button>
          <button type="button" class="chip cw-mreset">Restore defaults</button></div></div>`;
    }
    return `<div class="cw-macros">${tx.macros.map((m, i) =>
      `<button type="button" class="cw-macro" data-i="${i}"><kbd>F${i + 1}</kbd><b>${esc(m[0])}</b><span class="cw-prev"></span></button>`).join("")}</div>`;
  }

  function buildTx() {
    txEl.innerHTML = `<div class="panel cw-send">
      <div class="cw-sec-head"><h3>Send</h3><span class="cw-sub">through the radio's own keyer</span>
        <span class="cw-tools"><button type="button" class="chip chip-mini cw-edit${editing ? " on" : ""}">${editing ? "Editing macros" : "Edit macros"}</button></span></div>
      <div class="cw-stations">
        <fieldset class="cw-them"><legend><span class="cw-legend">Their station</span>
          <span class="cw-sub">fills from the signal you're listening to · click a callsign to pick one</span>
          <span class="cw-autotag"></span></legend>
          <div class="cw-fields">${field("call", "Their call", 9, "N9ABC", "big")}${field("name", "Their name", 9, "first name")}
          ${field("rst", "RST you give", 4, "599")}${field("nr", "Contest serial", 4, "001")}</div>
        </fieldset>
        <details class="cw-me" ${tx.mycall ? "" : "open"}><summary><span class="cw-legend">My station</span>
          <span class="cw-mysum"></span></summary>
          <div class="cw-fields">${field("mycall", "Your call", 9, "your callsign", "big")}${field("myname", "Your name", 9, "first name")}
          ${field("myqth", "Your QTH", 12, "town or state")}</div>
        </details>
      </div>
      ${macrosHtml()}
      <div class="cw-sendrow">
        <div class="cw-speed"><button type="button" class="chip chip-mini cw-slow" title="PgDn">−</button>
          <input class="cw-in cw-wpm" data-k="wpm" size="2" title="Speed, WPM (6–48)"><span>WPM</span>
          <button type="button" class="chip chip-mini cw-fast" title="PgUp">+</button></div>
        <input class="cw-line" placeholder="Type a message, Enter sends (Esc stops)" spellcheck="false" autocomplete="off">
        <button type="button" class="chip cw-go">Send</button>
        <button type="button" class="chip cw-stop" title="Esc">Stop</button>
      </div>
      <div class="cw-repeat"><label><input type="checkbox" class="cw-rep"> Repeat F1 CQ</label>
        <label>up to <input class="cw-in" data-k="repeat" size="2"> times</label>
        <label>listening <input class="cw-in" data-k="gap" size="2"> s between</label>
        <span class="cw-sub">stops by itself when someone answers near your frequency</span></div>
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
        if (k === "call") tx.callAuto = !tx.call;      // typed: yours; emptied: fills again
        if (k === "name") tx.nameAuto = !tx.name;
        keepTx(); syncFields();
        if (k === "mycall" || k === "call") render();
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
    q(".cw-edit").onclick = () => { editing = !editing; buildTx(); };
    if (editing) {
      q(".cw-msave").onclick = () => {
        tx.macros = tx.macros.map((m, i) => [
          (q(`.cw-mlabel[data-i="${i}"]`).value.trim() || m[0]).slice(0, 12),
          q(`.cw-mtext[data-i="${i}"]`).value.trim().slice(0, 200)]);
        editing = false; keepTx(); buildTx();
      };
      q(".cw-mcancel").onclick = () => { editing = false; buildTx(); };
      q(".cw-mreset").onclick = () => { tx.macros = DEFAULT_MACROS.map((m) => m.slice()); editing = false; keepTx(); buildTx(); };
    }
    const line = q(".cw-line");
    const go = () => { if (line.value.trim()) { sendText(line.value); line.value = ""; } };
    line.onkeydown = (e) => { if (e.key === "Enter") { e.preventDefault(); go(); } };
    q(".cw-go").onclick = go;
    // Keys anywhere in the panel: F1-F8 macros, Esc stops, PgUp/PgDn speed.
    body.onkeydown = (e) => {
      const m = /^F([1-8])$/.exec(e.key);
      if (m) { e.preventDefault(); txEl.querySelectorAll(".cw-macro")[Number(m[1]) - 1]?.click(); }
      else if (e.key === "Escape") { e.preventDefault(); api.send("abort"); }
      else if (e.key === "PageUp") { e.preventDefault(); speed(2); }
      else if (e.key === "PageDown") { e.preventDefault(); speed(-2); }
    };
    syncFields();
    txStatus();
  }

  function syncFields() {
    if (!txEl) return;
    txEl.querySelectorAll(".cw-in").forEach((el) => {
      if (document.activeElement !== el) el.value = tx[el.dataset.k] ?? "";
    });
    txEl.querySelectorAll(".cw-macro").forEach((b) => {
      const t = tx.macros[Number(b.dataset.i)][1];
      const p = preview(t);
      b.querySelector(".cw-prev").textContent = p;
      b.title = `Sends: ${p}`;
      b.classList.toggle("gap", fill(t).missing.length > 0);
    });
    const tag = txEl.querySelector(".cw-autotag");
    if (tag) {
      tag.textContent = !tx.call ? "" : tx.callAuto ? `auto${tx.callFrom ? ` · ${khz(tx.callFrom)}` : ""}` : "set by you";
      tag.classList.toggle("on", !!tx.call && tx.callAuto);
    }
    const sum = txEl.querySelector(".cw-mysum");
    if (sum) {
      sum.textContent = tx.mycall ? [tx.mycall, tx.myname, tx.myqth].filter(Boolean).join(" · ") : "not set yet: the macros need your call";
      sum.classList.toggle("cw-warn", !tx.mycall);
    }
  }

  function txStatus() {
    if (!txEl) return;
    const el = txEl.querySelector(".cw-txstat"), card = txEl.querySelector(".cw-send");
    if (!el) return;
    const t = snap.tx, q = snap.queue || [], r = snap.repeat;
    const sw = serverWhy();
    let line = "";
    if (t && t.state === "sending") line = `Sending at ${Number(t.wpm)} WPM (${Number(t.secs)} s): ${t.text}`;
    else if (t && t.state === "asked") line = `Asking the radio: ${t.text}`;
    else if (t && t.state === "refused") line = `Not sent: ${t.why}`;
    else if (t && t.state === "stopped") line = `Stopped: ${t.why}`;
    else if (t && t.state === "done") line = `Sent: ${t.text}`;
    else if (t && t.state === "unknown") line = String(t.why || "");
    if (q.length) line += ` · waiting: ${q.join(" | ")}`;
    if (r) line += ` · repeating ${r.left} more, ${r.gap} s apart, until answered`;
    if (sw) line = sw;                              // whatever was said before
    el.textContent = line;                         // text from the radio: never HTML
    el.classList.toggle("cw-warn", !!sw || (!!t && (t.state === "refused" || t.state === "stopped")));
    card.classList.toggle("onair", !!t && t.state === "sending");
    card.classList.toggle("asking", !!t && t.state === "asked");
    renderHead();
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
    else if (m.event === "list") { snap.channels = m.channels; snap.activity = m.activity; if (m.dial) snap.dial = m.dial; }
    else if (m.event === "logged") snap.log = [m.entry].concat(snap.log || []).slice(0, 100);
    else if (m.event === "log") snap.log = m.log || [];
    else if (m.event === "tx") { snap.tx = m.tx; snap.queue = m.queue; snap.repeat = m.repeat; txStatus(); return; }
    else if (m.event === "radio_cw") { snap.radio_cw = m.radio_cw; txStatus(); return; }
    render();
  }

  addons.register("cw", {
    mount(b, a) {
      body = b; api = a;
      body.innerHTML = `<div class="cw"><div class="cw-headhost"></div><div class="cw-guidehost"></div>
        <div class="cw-txhost"></div><div class="cw-rxhost"></div></div>`;
      headEl = body.querySelector(".cw-headhost"); guideEl = body.querySelector(".cw-guidehost");
      txEl = body.querySelector(".cw-txhost"); rx = body.querySelector(".cw-rxhost");
      buildGuide(); buildTx(); render();
    },
    hello(s) { snap = s || {}; render(); },
    event,
    off() { snap = {}; render(); },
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
