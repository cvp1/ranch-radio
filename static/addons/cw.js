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
//                 done, stopped, "the radio didn't key") is shown as is.
//                 Power (W) beside the speed: set on the radio for each
//                 message and put back after (the radio server does it).
//                 CW setup also shows the radio's break-in: off, the
//                 IC-7300 takes a message and never keys, so Set Semi.
//   Received      every CW signal heard, one card per frequency (the add-on's
//                 cw_received threads): frequency, speed, SNR, CQ, the
//                 callsigns heard (click: their call; double click: the
//                 call card), and every over heard there on its own
//                 timestamped line. Cards stay in frequency order and stay
//                 after the signal stops (dimmed, "quiet 2 min"); the same
//                 station coming back adds a line. Zero-beat tunes the focus
//                 radio onto it in CW. Filters: CQ only; a minimum SNR.
//                 Clear empties it and starts the decoders over.
//   On the band   where CW is keyed across the radio's scope (keyed now, or
//                 lately), strongest first; Tune puts the focus radio on it.
//   Log           each over as it finished, newest first.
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
  const tx = { wpm: 22, watts: 25, mycall: "", myname: "", myqth: "", call: "", rst: "599", name: "", nr: 1,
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
  const hm = (t) => new Date(t * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", hourCycle: "h23" });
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
    // No class from the radio's server: it applies General, and says so here (2026-12-12).
    const cls = rc.license_class ? String(rc.license_class).replace(/^./, (c) => c.toUpperCase()) : "General (assumed)";
    const checks = [
      [!sw, sw ? ("wired" in rc ? "This radio can't send CW" : "Radio server needs an update") : `Keyer ready · ${esc(cls)} privileges`,
        sw || "The radio checks your privileges at the band edges before it keys."],
      [cwMode, cwMode ? `In ${esc(d.mode)}` : d.mode ? `In ${esc(d.mode)}: sending needs CW` : "Mode unknown",
        cwMode ? "" : "The radio only sends CW in CW mode."],
      [!!tx.mycall, tx.mycall ? `You are ${esc(tx.mycall)}` : "Set your call below", "Your call goes into every macro."],
    ];
    // Break-in: with it off the IC-7300 takes a message and never keys.
    const bk = (s.radio_set || {}).bkin;
    if (bk !== undefined) {
      checks.splice(2, 0, [bk === 1 || bk === 2,
        bk === 1 ? "Break-in Semi" : bk === 2 ? "Break-in Full" : bk === 0 ? "Break-in off: CW won't key" : "Break-in not read yet",
        bk === 0 ? "The radio only transmits a CW message with break-in on. Set Semi." : "The radio keys itself for each message."]);
    }
    if (rc.power_settable) {
      const now = (s.radio_set || {}).power, top = Number(rc.max_watts) || 100;
      const nowW = Number.isFinite(now) ? Math.round((now * top) / 255) : null;
      checks.push([true, `Sends at ${Number(tx.watts)} W`, `Set on the radio for each message, then put back${nowW != null ? ` (it's at ${nowW} W now)` : ""}. Change it next to the speed.`]);
    }
    const fix = !cwMode && Number.isFinite(d.freq) && d.freq > 0
      ? `<button type="button" class="chip chip-mini cw-tocw" title="Keep the frequency, switch the mode to CW">Switch to CW</button>` : "";
    // Which radio this pane sends on, when it is not the focus radio
    // (2026-12-12, UX build PR 4): the add-on keeps its own radio (its host
    // block's radio_id), and the radio pane beside it in Operate is the focus.
    const focus = (api?.rigs?.() || []).find((r) => r.focus);
    const owner = focus && s.radio_id && focus.id !== s.radio_id
      ? `<div class="cw-owner" role="note">Radio pane ${esc(focus.name)} · CW sends on ${esc(s.radio || s.radio_id)}</div>` : "";
    const semi = bk === 0 ? `<button type="button" class="chip chip-mini cw-semi" title="Set the radio's break-in to Semi">Set Semi</button>` : "";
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
      ${owner}
      <div class="cw-ready"><span class="label">CW setup</span>
        ${checks.map(([ok, txt, tip]) => `<span class="cw-check ${ok ? "ok" : "no"}" title="${esc(tip)}">${ok ? "✓" : "!"} ${txt}</span>`).join("")}
        ${fix}${semi}
      </div>
    </div>`;
  }

  function renderHead() {
    if (!headEl) return;
    headEl.innerHTML = head();
    const b = headEl.querySelector(".cw-tocw");
    if (b) b.onclick = () => tune(Number(snap.dial.freq), "CW: switching the radio to CW");
    const sb = headEl.querySelector(".cw-semi");
    if (sb) sb.onclick = () => { api.send("bkin", { v: 1 }); toast("CW: break-in set to Semi"); };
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

  // ---- received: one card per frequency, every over heard there (cw_received.py)
  //
  // Cards stay put: in frequency order, kept (dimmed, "quiet 2 min") after
  // the signal stops, carried on as a new timestamped over when it comes
  // back. Only what changed is touched: a card's head when its facts change,
  // its text by appending, so scrolling back and selecting text survive the
  // decodes arriving. The text box follows the newest line unless you've
  // scrolled up to read.

  const threads = () => snap.received || (snap.received = []);

  function thread(id) {
    const l = threads();
    let t = l.find((x) => x.id === id);
    if (!t) { t = { id, overs: [] }; l.push(t); }
    return t;
  }

  function applyRx(ups) {
    for (const u of ups || []) {
      const t = thread(u.id);
      // over: the whole over as the station has it (its finished words can be
      // tidied behind the end, CQTESTK7GM -> CQ TEST K7GM); said: just what's new.
      const { n, at, text: said, over, ...facts } = u;
      Object.assign(t, facts);
      if (n === t.overs.length && t.overs.length) {
        const o = t.overs[t.overs.length - 1];
        o.text = typeof over === "string" ? over : o.text + said;
      } else { t.overs.push({ at, text: typeof over === "string" ? over : said }); if (t.overs.length > 40) t.overs.splice(0, t.overs.length - 40); }
    }
  }

  function liveRx(live) {
    if (!live) return;
    const by = {};
    for (const x of live) by[x.id] = x;
    for (const t of threads()) if (by[t.id]) { t.ch = by[t.id].ch; t.last = by[t.id].last; }
  }

  function shownThreads() {
    return threads().filter((t) => (!view.cqOnly || t.cq) && (t.snr_db == null || t.snr_db >= view.minSnr))
      .slice().sort((a, b) => (a.rf ?? Infinity) - (b.rf ?? Infinity) || a.id - b.id);
  }

  function decHead() {
    const n = threads().length;
    return `<div class="cw-sec-head"><h3>Received</h3>
      <span class="cw-sub">every CW signal heard, by frequency; each over timestamped</span>
      <span class="cw-tools">
        <label><input type="checkbox" class="cw-cq" ${view.cqOnly ? "checked" : ""}> CQ only</label>
        <label>SNR ≥ <select class="cw-snr">${[0, 6, 10, 15, 20].map((v) =>
          `<option value="${v}" ${v === view.minSnr ? "selected" : ""}>${v} dB</option>`).join("")}</select></label>
        <button type="button" class="chip chip-mini cw-clear" title="Empty the received text and start every decoder over">Clear${n ? ` (${n})` : ""}</button>
        <button type="button" class="chip chip-mini cw-logbtn">${view.showLog ? "Hide" : "Show"} log (${(snap.log || []).length})</button>
      </span></div>`;
  }

  function cardHead(t, live, listening, now) {
    const meta = live
      ? `${live.wpm ? `${Number(live.wpm)} WPM` : t.wpm ? `${Number(t.wpm)} WPM` : "measuring speed"}${t.de ? ` · de ${esc(t.de)}` : ""}`
      : `quiet ${ago(Math.max(0, now - (t.last || now)))}${t.wpm ? ` · was ${Number(t.wpm)} WPM` : ""}${t.de ? ` · de ${esc(t.de)}` : ""}`;
    const snr = live ? live.snr_db : t.snr_db;
    return `<span class="cw-f">${Number.isFinite(t.rf) ? khz(t.rf) : `${Math.round(t.hz || 0)} Hz`}</span>
      ${live ? `<span class="cw-dot cw-live" title="${live.keyed ? "keyed now" : "heard now"}"></span>` : ""}
      ${listening ? `<span class="cw-listen" title="Their call and name fill from this signal">◉ listening</span>` : ""}
      ${t.cq ? `<b class="cw-cqtag">CQ</b>` : ""}
      <span class="cw-meta">${meta}</span>
      ${snr != null ? `<span class="cw-bar-db" title="${Number(snr)} dB SNR"><i style="width:${pct(snr, 30)}%"></i></span>
      <span class="cw-meta">${Number(snr)} dB</span>` : ""}
      <span class="cw-calls">${calls(t.calls)}</span>
      ${Number.isFinite(t.rf) ? `<button type="button" class="chip chip-mini cw-tune" data-f="${Number(t.rf)}" title="Tune onto it in CW, right on your pitch">Zero-beat</button>` : ""}`;
  }

  function overLine(o) {
    const d = document.createElement("div");
    d.className = "cw-over";
    const a = document.createElement("span");
    a.className = "cw-at"; a.textContent = o.at ? hm(o.at) : "";
    if (o.at) a.title = new Date(o.at * 1000).toLocaleString();
    const s = document.createElement("span");
    s.className = "cw-said"; s.textContent = o.text || "";
    d.append(a, s);
    return d;
  }

  // The text box: append new overs, extend the last one, rebuild only when
  // the oldest were trimmed away.
  function syncText(box, t) {
    const atEnd = box.scrollHeight - box.scrollTop - box.clientHeight < 12;
    const lines = box.children, overs = t.overs || [];
    const first = overs.length ? `${overs[0].at}` : "";
    if (box.dataset.first !== first || lines.length > overs.length) {
      box.replaceChildren(...overs.map(overLine));
      box.dataset.first = first;
    } else {
      for (let i = 0; i < overs.length; i++) {
        if (i >= lines.length) { box.append(overLine(overs[i])); continue; }
        const s = lines[i].lastChild;
        if (s.textContent !== overs[i].text) s.textContent = overs[i].text;
      }
    }
    if (atEnd) box.scrollTop = box.scrollHeight;
  }

  function renderDec() {
    const sec = rx.querySelector(".cw-deccard");
    const hd = decHead();
    if (sec.dataset.head !== hd) { sec.querySelector(".cw-dechead").innerHTML = hd; sec.dataset.head = hd; }
    const list = sec.querySelector(".cw-chs");
    const shown = shownThreads(), all = threads(), listened = listenedTo();
    const live = {};
    for (const c of snap.channels || []) live[c.id] = c;
    const now = Date.now() / 1000;
    const empty = list.querySelector(".cw-empty");
    if (!shown.length) {
      const msg = all.length ? "Nothing matches the filter."
        : "No CW in the passband yet. Tune to a signal, or open the filter wider.";
      list.replaceChildren();
      const e = document.createElement("div"); e.className = "cw-empty"; e.textContent = msg; list.append(e);
      return;
    }
    if (empty) empty.remove();
    const have = {};
    for (const el of [...list.children]) have[el.dataset.tid] = el;
    let prev = null;
    for (const t of shown) {
      let el = have[t.id];
      delete have[t.id];
      if (!el) {
        el = document.createElement("div");
        el.dataset.tid = String(t.id);
        el.innerHTML = `<div class="cw-ch-head"></div><div class="cw-text"></div>`;
      }
      const lc = t.ch != null ? live[t.ch] : null;
      const listening = !!(listened && lc && lc.id === listened.id);
      el.className = `cw-ch${t.cq ? " cq" : ""}${listening ? " listening" : ""}${lc ? "" : " quiet"}`;
      el.dataset.id = lc ? String(lc.id) : "";
      const h = cardHead(t, lc, listening, now);
      const head = el.firstElementChild;
      if (head.dataset.h !== h) { head.innerHTML = h; head.dataset.h = h; }
      syncText(el.lastElementChild, t);
      const want = prev ? prev.nextElementSibling : list.firstElementChild;
      if (want !== el) list.insertBefore(el, want);
      prev = el;
    }
    for (const el of Object.values(have)) el.remove();
  }

  function renderBand() {
    const h = band();
    const host = rx.querySelector(".cw-bandhost");
    if (host.dataset.h !== h) { host.innerHTML = h; host.dataset.h = h; }
  }

  function logList() {
    if (!view.showLog) return "";
    const l = snap.log || [];
    const rows = !l.length ? `<div class="cw-empty">Nothing finished yet.</div>` : l.map((e) =>
      `<div class="cw-log"><span class="cw-meta">${when(e.at)}–${when(e.end)} · ${e.rf ? `${khz(e.rf)} kHz` : "?"}${e.wpm ? ` · ${Number(e.wpm)} WPM` : ""}${e.cq ? " · CQ" : ""} · ${esc(e.why)}</span>
        <span class="cw-calls">${calls(e.calls)}</span><div class="cw-text">${esc(e.text)}</div></div>`).join("");
    return `<div class="panel cw-sec"><div class="cw-sec-head"><h3>Log</h3>
      <span class="cw-sub">each over as it finished, newest first</span>
      <span class="cw-tools">${l.length ? `<button type="button" class="chip chip-mini cw-logclear">Clear log</button>` : ""}</span></div>${rows}</div>`;
  }

  function renderLog() {
    const h = logList();
    const host = rx.querySelector(".cw-loghost");
    if (host.dataset.h !== h) { host.innerHTML = h; host.dataset.h = h; }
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
    if (!rx.querySelector(".cw-deccard")) {
      rx.innerHTML = `<div class="cw-rxgrid"><div class="panel cw-sec cw-deccard"><div class="cw-dechead"></div>
        <div class="cw-chs"></div></div><div class="cw-bandhost"></div></div><div class="cw-loghost"></div>`;
      bindRx();
    }
    renderDec(); renderBand(); renderLog();
    txStatus();
  }

  // One set of handlers for everything in the receive side, however often
  // its parts are redrawn.
  function bindRx() {
    rx.addEventListener("change", (e) => {
      if (e.target.matches(".cw-cq")) { view.cqOnly = e.target.checked; keep(); render(); }
      else if (e.target.matches(".cw-snr")) { view.minSnr = Number(e.target.value) || 0; keep(); render(); }
    });
    rx.addEventListener("click", (e) => {
      const b = e.target.closest("button");
      if (!b || !rx.contains(b)) return;
      if (b.matches(".cw-call")) { e.stopPropagation(); setCall(b.dataset.call); }
      else if (b.matches(".cw-tune")) {
        const ch = b.closest(".cw-ch");
        tune(Number(b.dataset.f), null, ch && ch.dataset.id !== "" ? Number(ch.dataset.id) : (ch ? -1 : null));
      } else if (b.matches(".cw-clear")) api.send("clear");
      else if (b.matches(".cw-logbtn")) { view.showLog = !view.showLog; keep(); render(); }
      else if (b.matches(".cw-logclear")) api.send("log_clear");
    });
    rx.addEventListener("dblclick", (e) => {
      const b = e.target.closest(".cw-call");
      if (b && window.callcard) { e.stopPropagation(); window.callcard.open(b.dataset.call, b, { mode: "CW" }); }
    });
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
    if ((snap.radio_cw || {}).power_settable) extra.watts = tx.watts;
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
          <button type="button" class="chip chip-mini cw-fast" title="PgUp">+</button>
          <input class="cw-in cw-watts" data-k="watts" size="3" title="CW power, watts: set on the radio for each message, then put back"><span>W</span></div>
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
        if (["wpm", "nr", "repeat", "gap", "watts"].includes(k)) {
          const n = parseInt(el.value, 10);
          const lim = { wpm: [6, 48], nr: [1, 99999], repeat: [1, 10], gap: [3, 60],
            watts: [1, Number((snap.radio_cw || {}).max_watts) || 100] }[k];
          if (Number.isFinite(n)) tx[k] = Math.max(lim[0], Math.min(lim[1], n));
        } else tx[k] = ["call", "mycall"].includes(k) ? el.value.trim().toUpperCase() : el.value.trim();
        if (k === "call") tx.callAuto = !tx.call;      // typed: yours; emptied: fills again
        if (k === "name") tx.nameAuto = !tx.name;
        keepTx(); syncFields();
        if (k === "mycall" || k === "call" || k === "watts") render();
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
    applyRx(m.received);
    render();
  }

  function event(m) {
    if (m.event === "status") { snap.error = m.error; snap.listening = m.listening; snap.scope_error = m.scope_error; }
    else if (m.event === "text") { text(m); return; }
    else if (m.event === "list") {
      snap.channels = m.channels; snap.activity = m.activity; if (m.dial) snap.dial = m.dial; liveRx(m.received_live);
    } else if (m.event === "received") snap.received = m.received || [];
    else if (m.event === "logged") snap.log = [m.entry].concat(snap.log || []).slice(0, 100);
    else if (m.event === "log") snap.log = m.log || [];
    else if (m.event === "tx") { snap.tx = m.tx; snap.queue = m.queue; snap.repeat = m.repeat; txStatus(); return; }
    else if (m.event === "radio_cw") { snap.radio_cw = m.radio_cw; txStatus(); }
    else if (m.event === "radio_set") snap.radio_set = m.radio_set;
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
    hello(s) {
      snap = s || {};
      const l = rx && rx.querySelector(".cw-chs");
      if (l) l.replaceChildren();          // a new snapshot: its threads, not the last server's
      render();
    },
    event,
    off() { snap = {}; render(); },
    data() { return snap; },
    rigs() { renderHead(); },       // the focus radio moved: the owner line follows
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
