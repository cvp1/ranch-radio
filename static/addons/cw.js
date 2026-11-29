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
//
// Every tune goes through api.tune (the station's tuneFocus: the lock, the
// focus radio, Winlink armed are its to refuse); nothing here keys the
// radio. Text from the air goes through esc(). Uses common.js (esc, toast,
// bandOf, fmtFreq if the page has it).

(() => {
  let body = null, snap = {}, api = null;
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
    if (!body) return;
    body.innerHTML = `<div class="cw">${head()}${band()}${channels()}${logList()}</div>`;
    const q = (s) => body.querySelector(s);
    q(".cw-cq").onchange = (e) => { view.cqOnly = e.target.checked; keep(); render(); };
    q(".cw-snr").onchange = (e) => { view.minSnr = Number(e.target.value) || 0; keep(); render(); };
    q(".cw-clear").onclick = () => api.send("clear");
    q(".cw-logbtn").onclick = () => { view.showLog = !view.showLog; keep(); render(); };
    const lc = q(".cw-logclear");
    if (lc) lc.onclick = () => api.send("log_clear");
    body.querySelectorAll(".cw-tune").forEach((b) => { b.onclick = () => tune(Number(b.dataset.f)); });
    body.querySelectorAll(".cw-call").forEach((b) => {
      b.onclick = (e) => {
        e.stopPropagation();
        if (window.callcard) window.callcard.open(b.dataset.call, b, { mode: "CW" });
      };
    });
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
    render();
  }

  addons.register("cw", {
    mount(b, a) { body = b; api = a; render(); },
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
