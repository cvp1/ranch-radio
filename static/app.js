"use strict";

// Inside the station page (station.html): its navigation names the radio.
if (window.top !== window) document.documentElement.classList.add("embedded");

// ============================================================ constants


// What the connected radio can do (sent by the server; IC-7300 until then).
let CAPS = {
  name: "IC-7300", max_watts: 100, freq: [30_000, 74_800_000],
  modes: ["LSB", "USB", "AM", "CW", "RTTY", "FM", "CW-R", "RTTY-R"], data_modes: ["LSB", "USB", "AM", "FM"],
  filters: 3, agc: [[1, "FAST"], [2, "MID"], [3, "SLOW"]], preamp: ["OFF", "AMP 1", "AMP 2"],
  att_label: "20 dB", levels: ["af", "rf", "sql", "power"], meters: ["smeter", "po", "swr", "alc"],
  features: ["nb", "nr", "tuner", "split", "vfo_b", "power_on"], scope: true,
};
const has = (f) => CAPS.features.includes(f);
const MODE_ORDER = ["LSB", "USB", "CW", "CW-R", "AM", "FM", "RTTY", "RTTY-R"];
const STEPS = [[10, "10"], [100, "100"], [500, "500"], [1000, "1k"], [5000, "5k"], [10000, "10k"]];
const SPANS = [[2500, "±2.5k"], [5000, "±5k"], [10000, "±10k"], [25000, "±25k"], [50000, "±50k"],
  [100000, "±100k"], [250000, "±250k"], [500000, "±500k"]];
const FILTER_BW = { SSB: [3000, 2400, 1800], CW: [1200, 500, 250], RTTY: [2400, 500, 250],
  AM: [9000, 6000, 3000], FM: [15000, 10000, 7000] };
const METER_KEYS = new Set(["smeter", "po", "swr", "alc"]);
const TXRED = [255, 77, 94], VIOLET = [167, 139, 250];
// The accent follows the theme (theme.js); the canvases redraw with it.
let ACCENT = theme.rgb("--accent-rgb", [57, 225, 198]);
window.addEventListener("rr-theme", () => { ACCENT = theme.rgb("--accent-rgb", ACCENT); });
// A flat theme (2026-12-22, the Nexus ones) names the spectrum's ground and
// gets no glow on the trace or the S meter; the others keep the page's own.
const scopeGround = () => getComputedStyle(document.documentElement).getPropertyValue("--scope-bg").trim();
let SCOPE_BG = scopeGround();
window.addEventListener("rr-theme", () => { SCOPE_BG = scopeGround(); });

// ============================================================ helpers

const rgba = (c, a) => `rgba(${c[0]},${c[1]},${c[2]},${a})`;

// fmtFreq is in common.js (shared with the station's rig bar, 2026-11-19).

// Animation loops the station can stop while this page is a hidden frame (UX
// plan PR 1c, 2026-11-19). A display:none frame in a visible tab counts as
// visible, so the browser may keep running its rAF callbacks; the host says
// when it is hidden (rrFrame.setHost) instead. Display only: nothing here
// keys, unkeys or times a transmission (the server does).
const loops = { paused: false, list: [] };
function rafLoop(fn) {
  const l = { on: false };
  const tick = () => {
    if (loops.paused) { l.on = false; return; }
    fn();
    requestAnimationFrame(tick);
  };
  l.start = () => { if (!l.on) { l.on = true; requestAnimationFrame(tick); } };
  loops.list.push(l);
  l.start();
}
function pauseLoops(p) {
  loops.paused = p;
  if (!p) for (const l of loops.list) l.start();
}

function modeFamily(m) { return m === "LSB" || m === "USB" ? "SSB" : m.startsWith("CW") ? "CW" : m.startsWith("RTTY") ? "RTTY" : m; }

// Receive passband relative to the dial frequency, in Hz.
function passband() {
  const bw = (FILTER_BW[modeFamily(S.mode)] || [3000])[(S.filter || 1) - 1];
  if (S.mode === "USB") return [100, 100 + bw];
  if (S.mode === "LSB") return [-100 - bw, -100];
  return [-bw / 2, bw / 2];
}

function swrVal(r) {
  const pts = [[0, 1], [48, 1.5], [80, 2], [120, 3], [255, 9.9]];
  for (let i = 1; i < pts.length; i++) {
    if (r <= pts[i][0]) {
      const [x0, y0] = pts[i - 1], [x1, y1] = pts[i];
      return y0 + ((r - x0) / (x1 - x0)) * (y1 - y0);
    }
  }
  return 9.9;
}

// Scroll first (2026-12-01): unlocked, the VFO, the scope and the level
// knobs each took any wheel that crossed them, so scrolling the Operate pane
// with Controls open (most of it is scope, VFO and knobs) retuned the radio
// mid-QSO. A wheel gesture now has one owner, picked at its first event and
// kept until the wheel is quiet for GAP ms, as a browser latches nested
// scrollers: a scroll that starts on the page stays a scroll whatever slides
// under the pointer, trackpad momentum included. And after the page scrolled,
// a control takes a new gesture only once the pointer has moved onto it
// (MOVE px): scrolling on, after a pause, over a control the content carried
// under a still pointer is still scrolling. A control's wheel handler asks
// wheelGate.mine(el) and, when not, returns without preventDefault.
const wheelGate = (() => {
  const GAP = 400, MOVE = 4, els = new WeakSet();
  let last = 0, owner = null, x = 0, y = 0, pageAt = null;
  addEventListener("pointermove", (e) => { x = e.clientX; y = e.clientY; }, { capture: true, passive: true });
  addEventListener("wheel", (e) => {
    const now = performance.now();
    if (now - last > GAP) {
      let el = e.target instanceof Element ? e.target : null;
      while (el && !els.has(el)) el = el.parentElement;
      const moved = !pageAt || Math.hypot(x - pageAt[0], y - pageAt[1]) >= MOVE;
      owner = el && moved ? el : "page";
    }
    last = now;
    if (owner === "page") pageAt = [x, y];
  }, { capture: true, passive: true });
  return {
    add(el) { els.add(el); },
    mine(el) { return owner === el; },
  };
})();

// Mouse-wheel notches -> one step each; trackpad pixel scrolling accumulates.
function wheelSteps(e, acc) {
  if (e.deltaMode !== 0 || Math.abs(e.deltaY) >= 50) return e.deltaY < 0 ? 1 : -1;
  acc.v += e.deltaY;
  const n = Math.trunc(-acc.v / 30);
  acc.v += n * 30;
  return n;
}


// ============================================================ link

const S = {};          // mirror of the radio state
let CFG = {};          // server config
// key -> {t: our last change, held: every value this page had or sent since
// the window opened}. Inside ECHO_MS a state that repeats one of those is a
// stale echo of our own edits and is dropped; any other value is another
// client's change and is applied (2026-11-20: a retune from a second page
// inside the window used to be dropped too, so this page showed stale).
const localEdit = {};
const ECHO_MS = 700;
const echoKey = (v) => JSON.stringify(v);
let ws = null, wsBackoff = 500, overlayTimer = null, lastPing = 0, rtt = null;


function send(m) { if (ws && ws.readyState === 1) ws.send(JSON.stringify(m)); }
// A line in the radio server's log from this page (diagnosis; the server caps it).
function pageLog(msg) { send({ t: "page_log", msg: String(msg).slice(0, 300) }); }

function setRadio(k, v) {
  const now = performance.now(), e = localEdit[k];
  const held = e && now - e.t < ECHO_MS ? e.held : new Set();
  held.add(echoKey(S[k])).add(echoKey(v));
  localEdit[k] = { t: now, held };
  S[k] = v;
  send({ t: "set", k, v });
  render();
}

function connect() {
  ws = new WebSocket(withToken("ws"));
  ws.binaryType = "arraybuffer";
  clearTimeout(overlayTimer);
  ws.onopen = () => { wsBackoff = 500; $("#overlay").hidden = true; };
  ws.onmessage = (e) => {
    if (typeof e.data !== "string") { scope.push(e.data); return; }
    const m = JSON.parse(e.data);
    if (m.t === "hello") {
      Object.assign(S, m.state);
      applyConfig(m.config);
      wlArmed = !!(m.winlink && m.winlink.armed);
      if (typeof winlink !== "undefined") { winlink.ownRadio(m.config.name); winlink.hello(m.winlink, m.config); }
      if (typeof mesh !== "undefined") mesh.hello(m.mesh, m.config);
      if (typeof addons !== "undefined") addons.hello(m.config.addons, m.addons);
      if (typeof modules !== "undefined") modules.hello(m.config);
    } else if (m.t === "config") {
      applyConfig(m.config);
      if (typeof winlink !== "undefined") winlink.ownRadio(m.config.name);
    } else if (m.t === "state") {
      let structural = false;
      const now = performance.now();
      for (const [k, v] of Object.entries(m.d)) {
        // confirmed: the server refused our change and says what the radio has
        if (m.confirmed) delete localEdit[k];
        else if (k !== "tx" && k !== "connected" && localEdit[k] && now - localEdit[k].t < ECHO_MS
                 && localEdit[k].held.has(echoKey(v))) continue;
        S[k] = v;
        if (!METER_KEYS.has(k)) structural = true;
      }
      if (structural) render();
      if ("freq" in m.d) txLevel.bandMaybeChanged();
    } else if (m.t === "codec") {
      txLevel.event(m);
    } else if (m.t === "hold") {
      // An app that set the frequency/mode pins the radio there; click to release.
      $("#b-hold").hidden = !m.on;
    } else if (m.t === "voice") {
      $("#b-usbsrc").hidden = !m.usb_src;
    } else if (m.t === "winlink") {
      if ("armed" in m) {
        wlArmed = !!m.armed;
        if (wlArmed) pttUp();
        renderTx();
      }
      if (typeof winlink !== "undefined") winlink.event(m);
    } else if (m.t === "mesh") {
      if (typeof mesh !== "undefined") mesh.event(m);
    } else if (m.t === "addon" && m.addon === "winlink") {
      if (typeof winlink !== "undefined") winlink.power(m);   // Winlink's page is its own panel
      if (typeof modules !== "undefined" && "on" in m) modules.addonChanged();
    } else if (m.t === "addon" && m.addon === "mesh") {
      if (typeof mesh !== "undefined") mesh.power(m);   // Mesh's page is its own tab
      if (typeof modules !== "undefined" && "on" in m) modules.addonChanged();
    } else if (m.t === "addon") {
      if (typeof addons !== "undefined") addons.event(m);
      if (typeof modules !== "undefined" && "on" in m) modules.addonChanged();
    } else if (m.t === "modules" || m.t === "module_plan" || m.t === "module_applied") {
      if (typeof modules !== "undefined") modules.event(m);
    } else if (m.t === "notice") {
      toast(m.msg, m.level);
    } else if (m.t === "tx_stop") {
      txStop.show(m.stopped || null);
    } else if (m.t === "ptt_released") {
      // The server let go of our PTT (time limit, another operator, the
      // radio) while the button was held: stop the keep-alives and let go
      // here too. Press again to transmit.
      pttUp();
    } else if (m.t === "pong") {
      rtt = performance.now() - m.ts;
      $("#rtt").textContent = `${Math.round(rtt)} ms`;
    }
  };
  ws.onclose = (e) => {
    ws = null;
    renderConn();
    if (e.code === 4401) {
      const t = prompt("This station needs an access token:", "");
      if (t !== null) { token = t.trim(); store.set("token", token); }
    }
    overlayTimer = setTimeout(() => {
      $("#overlay-msg").textContent = "Reconnecting to station…";
      $("#overlay").hidden = false;
    }, 800);
    setTimeout(connect, wsBackoff);
    wsBackoff = Math.min(wsBackoff * 1.6, 5000);
  };
}

setInterval(() => send({ t: "ping", ts: performance.now() }), 2000);
setInterval(() => scope.checkQuiet(), 1000);

// ============================================================ rendering

const freqEl = $("#freq");
const digitEls = [], sepEls = [];

let digits = 8;

function buildFreq() {
  digits = CAPS.freq[1] >= 1e9 ? 10 : CAPS.freq[1] >= 1e8 ? 9 : 8;
  freqEl.innerHTML = "";
  digitEls.length = sepEls.length = 0;
  freqEl.classList.toggle("long", digits > 8);
  for (let pow = digits - 1; pow >= 0; pow--) {
    const d = document.createElement("span");
    d.className = "d" + (pow < 3 ? " hz" : "");
    d.dataset.pow = pow;
    digitEls[pow] = d;
    freqEl.append(d);
    if (pow === 9 || pow === 6 || pow === 3) {
      const sep = document.createElement("span");
      sep.className = "sep" + (pow === 3 ? " hz" : "");
      sep.textContent = ".";
      sepEls[pow] = sep;
      freqEl.append(sep);
    }
  }
  const u = document.createElement("span");
  u.className = "unit"; u.textContent = "MHz";
  freqEl.append(u);
}

function renderFreq() {
  const s = String(Math.round(S.freq || 0)).padStart(digits, "0").slice(-digits);
  let leading = true;
  for (let pow = digits - 1; pow >= 0; pow--) {
    const ch = s[digits - 1 - pow];
    if (ch !== "0" || pow <= 6) leading = false;
    const d = digitEls[pow];
    if (d.textContent !== ch) d.textContent = ch;
    d.classList.toggle("ghost", leading);
    if (sepEls[pow]) sepEls[pow].classList.toggle("ghost", leading);
  }
}


function renderConn() {
  const pill = $("#conn");
  let cls = "pill-ok", text = "Connected";
  if (!ws || ws.readyState !== 1) { cls = "pill-bad"; text = "Offline"; }
  else if (!S.connected) { cls = "pill-wait"; text = S.radio_off ? "Radio off" : "Radio not responding"; }
  pill.className = `pill ${cls}`;
  pill.querySelector("b").textContent = text;
  on($("#power-btn"), S.connected && ws);
}

// Before the first line: what the scope waits for. Opened while the radio
// transmits (2026-12-23), it waits for the over to end, not for a fault.
function scopeEmptyText() {
  const text = S.radio_off ? "The radio is off" : S.tx ? "Transmitting: the scope starts on receive"
    : $(".scope").classList.contains("audio-scope") ? "Listening for receive audio…" : "Waiting for scope data…";
  if ($("#scope-empty").textContent !== text) $("#scope-empty").textContent = text;
}

function render() {
  document.body.classList.toggle("tx", !!S.tx);
  scopeEmptyText();
  renderConn();
  renderFreq();
  $("#freq-b").textContent = fmtFreq(S.freq_b || 0);
  $("#vfo-label").textContent = `VFO ${S.vfo}`;
  $("#vfo-b-label").textContent = `VFO ${S.vfo === "A" ? "B" : "A"}${S.split ? " · TX" : ""}`;
  $("#b-mode").textContent = S.mode;
  $("#b-filter").textContent = `FIL${S.filter}`;
  $("#b-data").hidden = !S.data;
  $("#b-split").hidden = !S.split;
  $("#b-tx").hidden = !S.tx;

  const band = bandOf(S.freq);
  document.querySelectorAll("#bands .chip").forEach((c) => on(c, band && c.dataset.v === band.n));
  document.querySelectorAll("#modes .chip").forEach((c) => {
    if (c.dataset.v === "DATA") {
      on(c, S.data);
      c.disabled = !CAPS.data_modes.includes(S.mode);
      c.classList.toggle("dim", c.disabled);
    } else on(c, c.dataset.v === S.mode);
  });
  document.querySelectorAll("#filters .chip").forEach((c) => on(c, +c.dataset.v === S.filter));
  document.querySelectorAll("#agcs .chip").forEach((c) => on(c, +c.dataset.v === S.agc));
  document.querySelectorAll("#spans .chip").forEach((c) => {
    // Span only applies in centre mode; fixed mode uses the radio's band edges.
    on(c, +c.dataset.v === S.scope_span && S.scope_mode === "center");
    c.disabled = S.scope_mode !== "center";
    c.classList.toggle("dim", c.disabled);
  });
  document.querySelectorAll("#steps .chip").forEach((c) => on(c, +c.dataset.v === step));
  on($("#btn-center"), S.scope_mode === "center");
  on($("#btn-fixed"), S.scope_mode === "fixed");
  // The short pane's scope toggle names the mode in force (slice 05).
  const sm = S.scope_mode === "fixed" ? "Fixed" : "Center";
  if ($("#btn-scope-more").textContent !== sm) $("#btn-scope-more").textContent = sm;
  $("#btn-scope-more").setAttribute("aria-label", `Scope options: ${sm} now; Center, Fixed, 3D and the range`);
  on($("#btn-split"), S.split);
  on($("#btn-ab"), S.vfo === "B");

  const tog = (id, active, sub) => { const b = $(id); on(b, active); b.querySelector("small").textContent = sub; };
  tog("#t-preamp", S.preamp > 0, CAPS.preamp[S.preamp] || "OFF");
  tog("#t-att", S.att, S.att ? CAPS.att_label : "OFF");
  tog("#t-nb", S.nb, S.nb ? "ON" : "OFF");
  tog("#t-nr", S.nr, S.nr ? "ON" : "OFF");
  tog("#t-tuner", S.tuner > 0, S.tuner === 2 ? "TUNING" : S.tuner ? "ON" : "OFF");
  tog("#t-tune", S.tuner === 2, S.tuner === 2 ? "TUNING…" : "TX");
  $("#t-tune").disabled = !armed;

  for (const k of knobs) k.sync();
  renderTx();
}

// ============================================================ frequency entry & tuning

let step = store.get("step", 100);

// Lock: frequency and level controls ignore the wheel, drags and clicks, so
// scrolling the page over them can't retune the radio. Locked by default.
let locked = store.get("locked", true);

function setLocked(v) {
  locked = v;
  store.set("locked", v);
  document.body.classList.toggle("locked", v);
  const b = $("#btn-lock");
  on(b, v);
  b.setAttribute("aria-checked", String(v));
  b.querySelector("span").textContent = v ? "LOCKED" : "UNLOCKED";
  freqTitle();
  frameChanged();
}

function freqTitle() {
  freqEl.title = (locked ? "Locked · press LOCK (or L) to tune"
    : "Scroll a digit to tune · click to type a frequency") + `. ${bandChangeNote(CFG.auto_tune)}`;
  $("#freq-input").title = `A frequency in MHz, kHz or Hz. ${bandChangeNote(CFG.auto_tune)}`;
}

// The lock is one key ("ic7300.locked") for every radio page and the
// station's rig bar (UX plan PR 1d, 2026-11-19). A change made in another
// document arrives here as a storage event (never in the writer's own);
// take it, so a page never acts on a lock that was changed elsewhere.
window.addEventListener("storage", (e) => {
  if (e.key !== null && e.key !== "ic7300.locked") return;
  const v = store.get("locked", true) !== false;
  if (v !== locked) setLocked(v);
});

// A deliberate click on a locked control: point at the lock, don't act.
let nudgeT = 0;
function nudgeLock() {
  const b = $("#btn-lock");
  b.classList.remove("flash"); void b.offsetWidth; b.classList.add("flash");
  const now = performance.now();
  if (now - nudgeT > 3000) { nudgeT = now; toast("Tuning is locked · press LOCK (or L) to change it"); }
}

function tune(f) {
  if (locked) { nudgeLock(); return; }
  f = clamp(Math.round(f), CAPS.freq[0], CAPS.freq[1]);
  if (f !== S.freq) setRadio("freq", f);
}
const snap = (f, s = step) => Math.round(f / s) * s;

function bindFreq() {
  let wheelAcc = { v: 0 }, drag = null;
  wheelGate.add(freqEl);
  freqEl.addEventListener("wheel", (e) => {
    if (locked || !wheelGate.mine(freqEl)) return;   // let the page scroll
    e.preventDefault();
    const d = e.target.closest(".d");
    const unit = d ? 10 ** +d.dataset.pow : step;
    const n = wheelSteps(e, wheelAcc);
    if (n) tune((d ? S.freq : snap(S.freq, unit)) + n * unit);
  }, { passive: false });

  freqEl.addEventListener("pointerdown", (e) => {
    if (locked) return;
    const d = e.target.closest(".d");
    drag = { y: e.clientY, moved: false, unit: d ? 10 ** +d.dataset.pow : step, acc: 0 };
    freqEl.setPointerCapture(e.pointerId);
  });
  freqEl.addEventListener("pointermove", (e) => {
    if (!drag) return;
    const dy = drag.y - e.clientY;
    if (Math.abs(dy) > 4) drag.moved = true;
    const steps = Math.trunc(dy / 14);
    if (steps) { drag.y -= steps * 14; tune(S.freq + steps * drag.unit); }
  });
  freqEl.addEventListener("pointerup", () => {
    if (locked) { nudgeLock(); return; }
    if (drag && !drag.moved) openEntry();
    drag = null;
  });

  const form = $("#freq-entry"), input = $("#freq-input");
  function openEntry() {
    freqEl.hidden = true; form.hidden = false;
    input.value = (S.freq / 1e6).toFixed(6).replace(/0+$/, "").replace(/\.$/, "");
    input.focus(); input.select();
  }
  function closeEntry() { form.hidden = true; freqEl.hidden = false; }
  form.addEventListener("submit", (e) => {
    e.preventDefault();
    const f = parseFreq(input.value);
    if (f) tune(f); else if (input.value.trim()) toast("Couldn't read that frequency", "warn");
    closeEntry();
  });
  input.addEventListener("blur", closeEntry);
  input.addEventListener("keydown", (e) => { if (e.key === "Escape") closeEntry(); });
}

// ============================================================ spectrum + waterfall

// Spot labels on the scope (UX plan PR 4a, 2026-11-19). The station feeds
// them (rrFrame.spots); this page only draws them. Rank as the Roster sorts
// (logsync_roster.NEED_RANK); colours are theme variables (themes.css).
const SPOT_MAX = 200;             // a busy band, not a DoS: the rest are dropped, least needed first
const SPOT_MERGE_PX = 40;         // labels closer than this collapse to one ("FT8 ×23 · 4 new")
const SPOT_ROWS = 3;
const SPOT_RANK = { dxcc: 0, dxcc_band: 1, dxcc_mode: 2, grid: 3, grid_band: 4, grid_mode: 5, dxcc_unconfirmed: 6, call_band_mode: 7 };
const SPOT_VAR = { dxcc: "dxcc", dxcc_band: "band", dxcc_mode: "mode", grid: "grid", grid_band: "grid", grid_mode: "grid",
  dxcc_unconfirmed: "unconf", call_band_mode: "call" };
const spotRank = (s) => SPOT_RANK[s.need] ?? 8;
const spotOrder = (a, b) => spotRank(a) - spotRank(b) || (a.kind < b.kind ? -1 : a.kind > b.kind ? 1 : 0) || a.f - b.f;
function spotColours() {
  const c = { pota: theme.rgb("--spot-pota-rgb", [70, 167, 88]), none: theme.rgb("--need-none-rgb", [160, 172, 184]) };
  for (const v of new Set(Object.values(SPOT_VAR))) c[v] = theme.rgb(`--need-${v}-rgb`, c.none);
  return c;
}

// A CSS colour variable (#rrggbb) as [r, g, b].
function cssRgb(name, fallback) {
  const m = /^#([0-9a-f]{6})$/i.exec(getComputedStyle(document.documentElement).getPropertyValue(name).trim());
  return m ? [0, 2, 4].map((i) => parseInt(m[1].slice(i, i + 2), 16)) : fallback;
}

// 2D or 3D waterfall (2026-12-06): the radio's own default (caps.scope_3d) until
// this browser picks, per radio ("rr.wf3d.<id>").
const wf3d = {
  key() { return `rr.wf3d.${CAPS.id || CAPS.name}`; },
  on() {
    if (!CAPS.scope) return false;
    let v = null;
    try { v = localStorage.getItem(this.key()); } catch { /* storage blocked: the default */ }
    return v === null ? !!CAPS.scope_3d : v === "1";
  },
  set(on) {
    try { localStorage.setItem(this.key(), on ? "1" : "0"); } catch { /* this page only */ }
    this.show();
    if (typeof scope !== "undefined") scope.dirty = true;
  },
  show() {
    const b = $("#btn-3d");
    if (!b) return;
    b.classList.toggle("on", this.on());
    b.setAttribute("aria-pressed", String(this.on()));
  },
};

class Scope {
  constructor() {
    this.spec = $("#spectrum"); this.wf = $("#waterfall"); this.body = $("#scope-body");
    this.sctx = this.spec.getContext("2d"); this.wctx = this.wf.getContext("2d");
    this.off = document.createElement("canvas");
    this.octx = this.off.getContext("2d", { willReadFrequently: false });
    this.start = 0; this.end = 0; this.n = 0;
    this.avg = null; this.peak = null; this.floor = 30;
    this.dirty = false; this.hoverX = null;
    this.spots = []; this.spotBoxes = []; this.spotHidden = 0; this.spotRgb = spotColours();
    // The waterfall's colours are the theme's (theme.wfLut), or the palette
    // picked in the theme menu. A new pick repaints the whole history at once
    // (2026-12-15: new rows only looked like nothing changed), and the 3D view
    // takes a picked palette too ("Match theme": its own Strength ramp).
    window.addEventListener("rr-theme", () => {
      this.spotRgb = spotColours(); this.lut = theme.wfLut(); this.repaint();
      this.d3.setPalette(theme.wfGet() === "theme" ? null : this.lut);
      this.dirty = true;
    });
    this.lut = theme.wfLut();
    this.lev = null;    // the waterfall's history as levels (0..255), row 0 newest: the picture, repaintable
    // The 3D waterfall (scope3d.js): a radio whose screen shows one (caps.scope_3d,
    // the X6200) starts in it; the 3D button switches, kept per radio in this browser.
    this.d3 = new scope3d.Waterfall3D();
    this.d3.setPalette(theme.wfGet() === "theme" ? null : this.lut);
    new ResizeObserver(() => this.resize()).observe(this.body);
    this.resize();
    this.bindPointer();
    rafLoop(() => { if (this.dirty) this.draw(); });
  }

  // The waterfall's empty colour: the bottom of its palette.
  blank() { return `rgb(${this.lut[0]},${this.lut[1]},${this.lut[2]})`; }

  // The whole waterfall again from its levels, in the current colours.
  repaint() {
    if (!this.lev || !this.n) return;
    const n = this.n, H = this.off.height, img = this.octx.createImageData(n, H), px = img.data, lut = this.lut;
    for (let i = 0; i < n * H; i++) {
      const v = this.lev[i] * 3;
      px[i * 4] = lut[v]; px[i * 4 + 1] = lut[v + 1]; px[i * 4 + 2] = lut[v + 2]; px[i * 4 + 3] = 255;
    }
    this.octx.putImageData(img, 0, 0);
  }

  resize() {
    const dpr = window.devicePixelRatio || 1;
    for (const c of [this.spec, this.wf]) {
      c.width = Math.round(c.clientWidth * dpr);
      c.height = Math.round(c.clientHeight * dpr);
    }
    this.dpr = dpr; this.dirty = true;
  }

  push(buf) {
    const dv = new DataView(buf);
    if (dv.getUint8(0) !== 1) return;
    this.pushLine(dv.getFloat64(1, true), dv.getFloat64(9, true), new Uint8Array(buf, 17));
  }

  // A radio that sends no spectrum (2026-12-22: an IC-7300 stopped, and a
  // third of Operate's radio pane was an empty box saying "Waiting"): after
  // QUIET_MS the pane keeps one line that says so (app.css). The first line
  // brings the scope back.
  quiet = false;
  lineAt = performance.now();
  setQuiet(v) {
    if (!$("#scope-quiet")) return;       // a radio's server from before this serves its own page
    this.quiet = v;
    $(".scope").classList.toggle("quiet", v);
    $("#scope-quiet").hidden = !v;
  }
  checkQuiet() {
    if (!document.hidden && !this.quiet && !$(".scope").hidden && !$(".scope").classList.contains("audio-scope") && S.connected && !S.tx && performance.now() - this.lineAt > 8000) this.setQuiet(true);
    if (S.tx || !S.connected || document.hidden) this.lineAt = performance.now();        // counted from here
  }

  // One spectrum line: values 0..160 spread evenly from start to end (Hz).
  pushLine(start, end, data) {
    const n = data.length;
    $("#scope-empty").hidden = true;
    this.lineAt = performance.now();
    if (this.quiet) this.setQuiet(false);

    if (n !== this.n || Math.abs((end - start) - (this.end - this.start)) > 1) {
      // New geometry: restart averages and waterfall history.
      this.n = n; this.avg = Float32Array.from(data); this.peak = Float32Array.from(data); this.d3.clear();
      this.floor = scopeFloor(data, scopeLevels(CAPS).group);   // no warm-up glare
      this.off.width = n; this.off.height = 180;
      this.octx.fillStyle = this.blank(); this.octx.fillRect(0, 0, n, 180);
      this.lev = new Uint8Array(n * 180);      // 0: the blank colour, as the fill above
      this.row = this.octx.createImageData(n, 1);
    } else if (start !== this.start) {
      // Tuned in centre mode: slide history sideways so signals stay aligned.
      const dx = Math.round(((this.start - start) / (end - start)) * n);
      if (dx) {
        this.octx.drawImage(this.off, dx, 0);
        this.octx.fillStyle = this.blank();
        this.octx.fillRect(dx > 0 ? 0 : n + dx, 0, Math.abs(dx), this.off.height);
        const shift = (arr) => { const c = arr.slice(); arr.fill(this.floor); for (let i = 0; i < n; i++) { const j = i + dx; if (j >= 0 && j < n) arr[j] = c[i]; } };
        shift(this.avg); shift(this.peak);
        for (let r = 0; r < this.off.height; r++) {     // the levels slide with the picture
          const row = this.lev.subarray(r * n, (r + 1) * n), c = row.slice();
          row.fill(0);
          for (let i = 0; i < n; i++) { const j = i + dx; if (j >= 0 && j < n) row[j] = c[i]; }
        }
      }
    }
    this.start = start; this.end = end;

    // Noise floor estimate (scopeFloor), smoothed.
    const L = scopeLevels(CAPS);
    this.floor += (scopeFloor(data, L.group) - this.floor) * 0.08;

    for (let i = 0; i < n; i++) {
      this.avg[i] += (data[i] - this.avg[i]) * 0.55;
      this.peak[i] = Math.max(this.peak[i] - 0.35, this.avg[i]);
    }

    // Waterfall row.
    this.octx.drawImage(this.off, 0, 1);
    this.lev.copyWithin(n, 0, n * (this.off.height - 1));
    const px = this.row.data, lut = this.lut, lo = this.floor - L.below, range = L.range;
    for (let i = 0; i < n; i++) {
      const v = (clamp((data[i] - lo) / range, 0, 1) * 255) | 0;
      this.lev[i] = v;
      px[i * 4] = lut[v * 3]; px[i * 4 + 1] = lut[v * 3 + 1]; px[i * 4 + 2] = lut[v * 3 + 2]; px[i * 4 + 3] = 255;
    }
    this.octx.putImageData(this.row, 0, 0);
    this.d3.push(start, end, data, lo, range);
    $("#scope-range").textContent = `${fmtFreq(start)} – ${fmtFreq(end)}`;
    this.dirty = true;
  }

  // Spots: [{f (Hz), label, kind, need, tip, key}]. This page never tunes
  // from a label: a click hands the label's key to the station
  // (rrFrame.onspot, PR 4c, 2026-11-19), which tunes through its tuneFocus.
  setSpots(list) {
    const ok = [];
    for (const s of Array.isArray(list) ? list : []) {
      const f = Number(s?.f);
      if (!Number.isFinite(f) || f <= 0 || typeof s.label !== "string" || !s.label.trim()) continue;
      ok.push({ f: Math.round(f), label: s.label.trim().slice(0, 16), kind: String(s.kind || "").slice(0, 8),
        need: s.need in SPOT_RANK ? s.need : null, tip: String(s.tip || "").slice(0, 300),
        key: s.key == null ? null : String(s.key).slice(0, 40) });
    }
    this.spots = ok.sort(spotOrder).slice(0, SPOT_MAX);
    this.dirty = true;
  }

  // Lay the spots out in CSS px (this.spotBoxes, which the pointer and the
  // tests read): cull outside the span, collapse neighbours within
  // SPOT_MERGE_PX, then place by need rank, then kind, in the first of
  // SPOT_ROWS rows with room. A label with no room in any row is not drawn.
  layoutSpots(c) {
    const span = this.end - this.start, W = this.spec.clientWidth, dpr = this.dpr;
    this.spotBoxes = []; this.spotHidden = 0;
    if (!this.spots.length || span <= 0 || !W) return;
    const at = (f) => ((f - this.start) / span) * W;
    const vis = this.spots.filter((s) => s.f >= this.start && s.f <= this.end)
      .map((s) => ({ s, x: at(s.f) })).sort((a, b) => a.x - b.x);
    const groups = [];
    for (const v of vis) {
      const g = groups[groups.length - 1];
      if (g && v.x - g.x < SPOT_MERGE_PX) g.push(v.s); else groups.push(Object.assign([v.s], { x: v.x }));
    }
    const labels = groups.map((g) => {
      const m = [...g].sort(spotOrder), best = m[0];
      if (m.length === 1) return { ...best, n: 1 };
      const kinds = [...new Set(m.map((s) => s.kind || "?"))].join("/");
      const fresh = m.filter((s) => s.need).length;
      const tip = m.slice(0, 12).map((s) => s.tip || s.label).join("\n") + (m.length > 12 ? `\n… and ${m.length - 12} more` : "");
      // The tick points at the most needed signal in the cluster.
      return { ...best, n: m.length, label: `${kinds} ×${m.length}${fresh ? ` · ${fresh} new` : ""}`, tip };
    }).sort(spotOrder);
    c.font = `600 ${10 * dpr}px ${getComputedStyle(document.body).getPropertyValue("--mono")}`;
    const rows = Array.from({ length: SPOT_ROWS }, () => []), H = 14, GAP = 3, TOP = 8;
    for (const l of labels) {
      const w = c.measureText(l.label).width / dpr + 8, x = at(l.f);
      const left = clamp(x - w / 2, 0, Math.max(0, W - w));
      const r = rows.findIndex((row) => row.every((b) => left + w + GAP <= b.left || left >= b.left + b.w + GAP));
      if (r < 0) { this.spotHidden += l.n; continue; }
      const box = { x, f: l.f, left, top: TOP + r * (H + 2), w, h: H, row: r, label: l.label, tip: l.tip, n: l.n,
        need: l.need, kind: l.kind, key: l.key };
      rows[r].push(box);
      this.spotBoxes.push(box);
    }
  }

  drawSpots(c, yv) {
    const dpr = this.dpr, n = this.n;
    for (const b of this.spotBoxes) {
      const col = this.spotRgb[b.need ? SPOT_VAR[b.need] : b.kind === "POTA" ? "pota" : "none"] || this.spotRgb.none;
      const x = Math.round(b.x * dpr) + 0.5, y0 = (b.top + b.h) * dpr;
      const i = clamp(Math.round(((b.f - this.start) / (this.end - this.start)) * (n - 1)), 0, n - 1);
      const y1 = yv(this.avg[i]);
      c.strokeStyle = rgba(col, 0.75); c.lineWidth = dpr;
      if (y1 > y0) { c.beginPath(); c.moveTo(x, y0); c.lineTo(x, y1); c.stroke(); }
      c.fillStyle = "rgba(4,6,10,0.82)";
      c.beginPath(); c.roundRect(b.left * dpr, b.top * dpr, b.w * dpr, b.h * dpr, 3 * dpr); c.fill();
      c.strokeStyle = rgba(col, 0.95); c.stroke();
      c.fillStyle = rgba(col, 1); c.textAlign = "center"; c.textBaseline = "middle";
      c.fillText(b.label, (b.left + b.w / 2) * dpr, (b.top + b.h / 2 + 0.5) * dpr);
    }
  }

  // The label under a pointer event, or null.
  // Centre mode, and the drawn span doesn't hold the radio's frequency: the
  // frames are still catching up with a retune.
  stale() {
    return S.scope_mode === "center" && !(S.freq >= this.start && S.freq <= this.end);
  }

  spotAt(e) {
    const r = this.spec.getBoundingClientRect(), x = e.clientX - r.left, y = e.clientY - r.top;
    return this.spotBoxes.find((b) => x >= b.left && x <= b.left + b.w && y >= b.top && y <= b.top + b.h) || null;
  }

  fx(f) { return ((f - this.start) / (this.end - this.start)) * this.spec.width; }
  xf(xCss) { return this.start + (xCss / this.spec.clientWidth) * (this.end - this.start); }

  draw() {
    this.dirty = false;
    const c = this.sctx, W = this.spec.width, H = this.spec.height, dpr = this.dpr;
    const accent = S.tx ? TXRED : ACCENT;
    c.clearRect(0, 0, W, H);
    const bg = c.createLinearGradient(0, 0, 0, H);
    bg.addColorStop(0, "#081018"); bg.addColorStop(1, "#04060a");
    c.fillStyle = SCOPE_BG || bg; c.fillRect(0, 0, W, H);
    if (!this.n) { this.spotBoxes = []; return; }

    // The radio's window fills the height, as on its screen; else the page's own.
    const L = scopeLevels(CAPS);
    const bottom = L.radio ? this.floor - L.below : this.floor - 18;
    const top = L.radio ? bottom + L.range : this.floor + 105;
    const yv = (v) => H - ((v - bottom) / (top - bottom)) * (H - 22 * dpr) - 18 * dpr;

    // grid
    c.strokeStyle = "rgba(255,255,255,0.045)"; c.lineWidth = 1;
    for (let v = Math.ceil(bottom / 20) * 20; v < top; v += 20) {
      const y = Math.round(yv(v)) + 0.5; c.beginPath(); c.moveTo(0, y); c.lineTo(W, y); c.stroke();
    }
    const span = this.end - this.start;
    const gstep = [500, 1000, 2000, 2500, 5000, 10000, 20000, 25000, 50000, 100000, 200000]
      .find((s) => span / s <= Math.min(10, W / (72 * dpr))) || 250000;
    c.font = `${10.5 * dpr}px ${getComputedStyle(document.body).getPropertyValue("--mono")}`;
    c.textAlign = "center"; c.textBaseline = "bottom";
    for (let f = Math.ceil(this.start / gstep) * gstep; f <= this.end; f += gstep) {
      const x = Math.round(this.fx(f)) + 0.5;
      c.strokeStyle = "rgba(255,255,255,0.05)";
      c.beginPath(); c.moveTo(x, 0); c.lineTo(x, H - 16 * dpr); c.stroke();
      c.fillStyle = "rgba(160,172,184,0.65)";
      c.fillText((f / 1e6).toFixed(gstep < 1000 ? 4 : 3), x, H - 3 * dpr);
    }

    // passband
    const [plo, phi] = passband();
    const x0 = this.fx(S.freq + plo), x1 = this.fx(S.freq + phi);
    c.fillStyle = rgba(accent, 0.09); c.fillRect(x0, 0, x1 - x0, H - 16 * dpr);
    c.fillStyle = rgba(accent, 0.35);
    c.fillRect(Math.round(x0), 0, dpr, H - 16 * dpr); c.fillRect(Math.round(x1), 0, dpr, H - 16 * dpr);

    // peak hold
    const n = this.n, dx = W / (n - 1);
    c.beginPath();
    for (let i = 0; i < n; i++) { const y = yv(this.peak[i]); i ? c.lineTo(i * dx, y) : c.moveTo(0, y); }
    c.strokeStyle = "rgba(255,255,255,0.13)"; c.lineWidth = dpr; c.stroke();

    // trace + fill
    c.beginPath();
    for (let i = 0; i < n; i++) { const y = yv(this.avg[i]); i ? c.lineTo(i * dx, y) : c.moveTo(0, y); }
    c.save();
    c.lineTo(W, H); c.lineTo(0, H); c.closePath();
    const g = c.createLinearGradient(0, H * 0.15, 0, H);
    g.addColorStop(0, rgba(accent, 0.5)); g.addColorStop(0.6, rgba(accent, 0.1)); g.addColorStop(1, rgba(accent, 0.0));
    c.fillStyle = g; c.fill();
    c.restore();
    c.beginPath();
    for (let i = 0; i < n; i++) { const y = yv(this.avg[i]); i ? c.lineTo(i * dx, y) : c.moveTo(0, y); }
    c.strokeStyle = rgba(accent, 0.95); c.lineWidth = 1.4 * dpr;
    c.shadowColor = rgba(accent, 0.8); c.shadowBlur = SCOPE_BG ? 0 : 8 * dpr; c.stroke(); c.shadowBlur = 0;

    // spot labels (PR 4a), under the split and dial markers
    this.layoutSpots(c);
    this.drawSpots(c, yv);

    // split TX marker
    if (S.split && S.freq_b > this.start && S.freq_b < this.end) {
      const xb = Math.round(this.fx(S.freq_b)) + 0.5;
      c.setLineDash([4 * dpr, 4 * dpr]); c.strokeStyle = rgba(VIOLET, 0.9); c.lineWidth = dpr;
      c.beginPath(); c.moveTo(xb, 0); c.lineTo(xb, H - 16 * dpr); c.stroke(); c.setLineDash([]);
    }
    // dial marker
    const xv = Math.round(this.fx(S.freq)) + 0.5;
    c.strokeStyle = S.tx ? rgba(TXRED, 1) : "rgba(255,181,71,0.95)"; c.lineWidth = 1.5 * dpr;
    c.beginPath(); c.moveTo(xv, 0); c.lineTo(xv, H - 16 * dpr); c.stroke();
    c.fillStyle = c.strokeStyle;
    c.beginPath(); c.moveTo(xv - 5 * dpr, 0); c.lineTo(xv + 5 * dpr, 0); c.lineTo(xv, 6 * dpr); c.closePath(); c.fill();

    // waterfall (scaled from the offscreen history), or the 3D one (scope3d.js)
    const w = this.wctx;
    if (wf3d.on()) {
      w.clearRect(0, 0, this.wf.width, this.wf.height);
      this.d3.draw(w, this.wf.width, this.wf.height, dpr, {
        start: this.start, end: this.end, cx: xv, range: scopeLevels(CAPS).range,
        refs: Array.from({ length: Math.floor(this.end / gstep) - Math.ceil(this.start / gstep) + 1 },
          (_, i) => (Math.ceil(this.start / gstep) + i) * gstep).filter((f) => f >= this.start && f <= this.end),
        label: (f) => (f / 1e6).toFixed(gstep < 1000 ? 4 : 3),
        mono: getComputedStyle(document.body).getPropertyValue("--mono"),
        panel: cssRgb("--deep", [8, 9, 12]),
      });
    } else {
      w.imageSmoothingEnabled = true;
      w.drawImage(this.off, 0, 0, n, this.off.height, 0, 0, this.wf.width, this.wf.height);
    }
    w.fillStyle = S.tx ? rgba(TXRED, 0.7) : "rgba(255,181,71,0.55)";
    w.fillRect(xv - dpr / 2, 0, dpr, this.wf.height);
  }

  bindPointer() {
    const b = this.body, cur = $("#scope-cursor");
    let drag = null, wheelAcc = { v: 0 }, onSpot = null;
    const showCursor = (x) => {
      if (!this.n) return;
      const f = snap(this.xf(x), Math.max(step, 10));
      cur.hidden = false; cur.style.left = `${x}px`;
      cur.classList.toggle("flip", x > b.clientWidth - 120);
      cur.firstElementChild.textContent = fmtFreq(f);
    };
    b.addEventListener("pointerdown", (e) => {
      // A spot label (PR 4a, 2026-11-19): pressing one starts no drag, and
      // this page's own tune() never runs for it, locked or not. Its release
      // on the same label goes to the station (PR 4c, below).
      onSpot = this.spotAt(e);
      if (onSpot) { drag = null; return; }
      if (!this.n || locked) return;
      b.setPointerCapture(e.pointerId);
      drag = { x: e.offsetX, f: S.freq, moved: false };
    });
    b.addEventListener("pointermove", (e) => {
      const x = e.offsetX;
      if (drag) {
        const dxp = x - drag.x;
        if (Math.abs(dxp) > 4) drag.moved = true;
        if (drag.moved) {
          const hzPerPx = (this.end - this.start) / b.clientWidth;
          tune(snap(drag.f - dxp * hzPerPx, Math.min(step, 100)));
        }
      }
      if (e.pointerType === "mouse") showCursor(x);
      if (!drag) {
        const s = this.spotAt(e);
        // A label that tunes says so, and what a band change can do (PR 1d's note).
        const how = s && s.key != null && typeof window.rrFrame?.onspot === "function"
          ? `\nClick: tune the station's focus radio to it (tuning must be unlocked). ${bandChangeNote(CFG.auto_tune)}` : "";
        if (s) b.title = (s.tip || s.label) + how; else b.removeAttribute("title");
      }
    });
    b.addEventListener("pointerup", (e) => {
      if (onSpot) {
        // PR 4c (2026-11-19): the station decides and tunes (tuneFocus reads
        // the lock, the focus, Winlink and the rest); this page sends nothing.
        const s = this.spotAt(e), was = onSpot;
        onSpot = null; drag = null;
        const host = window.rrFrame?.onspot;
        if (s && s.key != null && s.key === was.key && typeof host === "function") {
          try { host(s.key); } catch { /* the station's problem, not the scope's */ }
        }
        return;
      }
      if (locked && this.n) { nudgeLock(); return; }
      // A click tunes to where it lands on the span the scope last drew. In
      // centre mode that span must hold the radio's own frequency: right after
      // a retune a late frame can still show the old band, and a click there
      // would land on a frequency nobody saw. Then the click sends nothing
      // (2026-11-20, the tune_actions CI failure: 21.267 MHz after a 20 m click).
      if (drag && !drag.moved && !this.stale()) tune(snap(this.xf(e.offsetX), Math.max(step, 10)));
      drag = null;
    });
    b.addEventListener("pointerleave", () => { cur.hidden = true; });
    wheelGate.add(b);
    b.addEventListener("wheel", (e) => {
      if (locked || !wheelGate.mine(b)) return;   // let the page scroll
      e.preventDefault();
      const n = wheelSteps(e, wheelAcc);
      if (n) tune(snap(S.freq, step) + n * step);
    }, { passive: false });
  }
}

// ============================================================ S-meter

const smeter = { el: $("#smeter"), v: 0, peak: 0, peakT: 0 };

// PO, SWR and ALC at their highest over a transmission, held after it ends
// until the next one starts, so a short FT8 cycle or a tune can still be read
// (the bars drop to zero at unkey). Display only: nothing here sends.
const txPeak = { on: false, any: false, po: 0, watts: 0, swr: 0, swrPct: 0, alc: 0 };
function trackTxPeak(po, watts, swr, swrPct, alc) {
  if (S.tx && !txPeak.on) Object.assign(txPeak, { on: true, any: true, po: 0, watts: 0, swr: 0, swrPct: 0, alc: 0 });
  if (!S.tx) { txPeak.on = false; return; }
  txPeak.po = Math.max(txPeak.po, po); txPeak.watts = Math.max(txPeak.watts, watts);
  if (swrPct >= txPeak.swrPct) { txPeak.swrPct = swrPct; txPeak.swr = swr; }
  txPeak.alc = Math.max(txPeak.alc, alc);
}
function renderTxPeak() {
  const when = txPeak.on ? "peak" : "last TX peak";
  const show = (k, pct, text, bad = false) => {
    const m = $(`#k-${k}`), p = $(`#p-${k}`);
    if (!m || !p) return;
    m.hidden = !txPeak.any; m.style.left = `${clamp(pct, 0, 100)}%`; m.classList.toggle("bad", bad);
    p.textContent = txPeak.any ? `${when} ${text}` : "";
    p.classList.toggle("bad", bad);
  };
  show("po", txPeak.po, `${Math.round(txPeak.watts)} W`);
  show("swr", txPeak.swrPct, txPeak.swr >= 9.9 ? "∞" : txPeak.swr.toFixed(1), txPeak.swr > 2);
  show("alc", txPeak.alc, `${Math.round(txPeak.alc)}%`);
}

function renderMeters() {
  const raw = S.smeter || 0;
  const su = sUnits(raw);
  $("#s-units").textContent = S.tx ? "TX" : su.text;
  const watts = (poPct(S.po || 0) / 100) * CAPS.max_watts;
  $("#s-dbm").textContent = S.tx ? (CAPS.meters.includes("po") ? (CFG.amp ? `${watts.toFixed(1)} W drive` : `${Math.round(watts)} W out`) : "") : `${su.dbm} dBm`;
  const po = poPct(S.po || 0), swr = swrVal(S.swr || 0), alc = clamp((S.alc || 0) / 120 * 100, 0, 100);
  $("#m-po").style.width = `${po}%`;
  $("#v-po").textContent = CFG.amp ? `${watts.toFixed(1)} W` : `${Math.round(watts)} W`;
  $("#m-swr").style.width = `${clamp((S.swr || 0) / 120 * 100, 0, 100)}%`;
  $("#m-swr").classList.toggle("bad", swr > 2);
  $("#v-swr").textContent = swr >= 9.9 ? "∞" : swr.toFixed(1);
  $("#m-alc").style.width = `${alc}%`;
  $("#v-alc").textContent = `${Math.round(alc)}%`;
  trackTxPeak(po, watts, swr, clamp((S.swr || 0) / 120 * 100, 0, 100), alc);
  renderTxPeak();
}

function drawSmeter() {
  const c = smeter.el, dpr = window.devicePixelRatio || 1;
  const W = Math.round(c.clientWidth * dpr), H = Math.round(c.clientHeight * dpr);
  if (c.width !== W || c.height !== H) { c.width = W; c.height = H; }
  const x = c.getContext("2d");
  const target = S.tx ? 0 : (S.smeter || 0);
  // Analog-ish ballistics: quick attack, slower release.
  smeter.v += (target - smeter.v) * (target > smeter.v ? 0.45 : 0.12);
  const now = performance.now();
  if (smeter.v >= smeter.peak) { smeter.peak = smeter.v; smeter.peakT = now; }
  else if (now - smeter.peakT > 1200) smeter.peak = Math.max(smeter.v, smeter.peak - 1.5);

  x.clearRect(0, 0, W, H);
  const pad = 2 * dpr, barY = 26 * dpr, barH = 22 * dpr, segs = 46;
  const gap = 2.5 * dpr, segW = (W - pad * 2 - gap * (segs - 1)) / segs;
  const rawAt = (i) => ((i + 0.5) / segs) * 241;
  const peakSeg = Math.floor((smeter.peak / 241) * segs);
  for (let i = 0; i < segs; i++) {
    const r = rawAt(i), lit = r <= smeter.v;
    let col;
    if (r <= 120) col = ACCENT;
    else { const t = (r - 120) / 121; col = [255, Math.round(181 - t * 104), Math.round(71 + t * 23)]; }
    const sx = pad + i * (segW + gap);
    x.fillStyle = lit ? rgba(col, 0.95) : (i === peakSeg && smeter.peak > 4 ? rgba(col, 0.85) : rgba(col, r <= 120 ? 0.07 : 0.1));
    if (lit && !SCOPE_BG) { x.shadowColor = rgba(col, 0.7); x.shadowBlur = 8 * dpr; } else x.shadowBlur = 0;
    x.beginPath(); x.roundRect(sx, barY, segW, barH, 2 * dpr); x.fill();
  }
  x.shadowBlur = 0;
  // scale
  x.font = `600 ${11 * dpr}px ${getComputedStyle(document.body).getPropertyValue("--mono")}`;
  x.textBaseline = "alphabetic"; x.textAlign = "center";
  const marks = [[1, 13.3], [3, 40], [5, 66.7], [7, 93.3], [9, 120], ["+20", 160.3], ["+40", 200.7], ["+60", 241]];
  for (const [lab, r] of marks) {
    const px = pad + (r / 241) * (W - pad * 2);
    x.fillStyle = r > 120 ? "rgba(255,150,90,0.85)" : "rgba(160,172,184,0.8)";
    x.textAlign = r >= 241 ? "right" : "center";
    x.fillText(String(lab), r >= 241 ? W - pad : px, 16 * dpr);
    x.fillStyle = "rgba(255,255,255,0.18)";
    x.fillRect(Math.min(px, W - pad - dpr), barY + barH + 5 * dpr, dpr, 5 * dpr);
  }
  x.fillStyle = "rgba(160,172,184,0.5)"; x.textAlign = "left";
  x.font = `500 ${9.5 * dpr}px ${getComputedStyle(document.body).getPropertyValue("--mono")}`;
  x.fillText("S", pad, H - 2 * dpr);
  x.textAlign = "right"; x.fillText("dB", W - pad, H - 2 * dpr);
}

// ============================================================ knobs

let levelStyle = store.get("levelStyle", "dials");

function setLevelStyle(style) {
  levelStyle = style;
  store.set("levelStyle", style);
  $("#knobs").classList.toggle("sliders", style === "sliders");
  document.querySelectorAll("#level-style .chip").forEach((c) => on(c, c.dataset.v === style));
}

class Knob {
  constructor(host) {
    this.host = host; this.key = host.dataset.key; this.unit = host.dataset.unit || "%";
    this.v = -1; this.editT = -1e9;
    host.tabIndex = 0;
    host.innerHTML = `
      <svg viewBox="0 0 100 100">
        <path class="track" d="${Knob.arc(1)}" pathLength="100"/>
        <path class="val" d="${Knob.arc(1)}" pathLength="100" stroke-dasharray="0 100"/>
        <circle class="cap" cx="50" cy="50" r="27"/>
        <line class="tick" x1="50" y1="30" x2="50" y2="38"/>
      </svg>
      <span class="kv"></span><span class="kl">${host.dataset.label}</span>
      <div class="sl">
        <span class="sl-label">${host.dataset.label}</span>
        <div class="sl-track"><i class="sl-fill"></i><b class="sl-thumb"></b></div>
        <span class="sl-val"></span>
      </div>`;
    this.valEl = host.querySelector(".val"); this.tick = host.querySelector(".tick");
    this.kv = host.querySelector(".kv"); this.track = host.querySelector(".sl-track");
    this.fill = host.querySelector(".sl-fill"); this.thumb = host.querySelector(".sl-thumb");
    this.slv = host.querySelector(".sl-val");
    this.draw();
    this.bind();
  }
  static arc(frac) {
    const a0 = (135 * Math.PI) / 180, a1 = a0 + (270 * frac * Math.PI) / 180, r = 40;
    const p = (a) => `${50 + r * Math.cos(a)} ${50 + r * Math.sin(a)}`;
    return `M ${p(a0)} A ${r} ${r} 0 ${frac > 2 / 3 ? 1 : 0} 1 ${p(a1)}`;
  }
  draw() {
    const f = Math.max(this.v, 0) / 255;
    this.valEl.setAttribute("stroke-dasharray", `${f * 100} 100`);
    this.tick.setAttribute("transform", `rotate(${-135 + f * 270} 50 50)`);
    this.kv.textContent = this.slv.textContent = this.v < 0 ? "—"   // radio doesn't report it
      : this.unit === "W" ? `${Math.round(f * CAPS.max_watts)} W` : `${Math.round(f * 100)}%`;
    this.fill.style.width = this.thumb.style.left = `${f * 100}%`;
  }
  sync() {
    if (performance.now() - this.editT < 700) return;
    const v = S[this.key] === null ? -1 : S[this.key];
    if (v !== undefined && v !== this.v) { this.v = v; this.draw(); }
  }
  change(v) {
    v = clamp(Math.round(v), 0, 255);
    if (v === this.v) return;
    this.v = v; this.editT = performance.now(); this.draw();
    clearTimeout(this.sendT);
    const now = performance.now();
    if (now - (this.lastSend || 0) > 60) { this.lastSend = now; setRadio(this.key, v); }
    else this.sendT = setTimeout(() => { this.lastSend = performance.now(); setRadio(this.key, this.v); }, 60);
  }
  bind() {
    let drag = null;
    // Dials drag vertically (relative); sliders jump to and follow the pointer.
    const fromX = (x) => { const r = this.track.getBoundingClientRect(); return ((x - r.left) / r.width) * 255; };
    this.host.addEventListener("pointerdown", (e) => {
      if (locked) return;
      this.host.setPointerCapture(e.pointerId); this.host.focus();
      drag = { y: e.clientY, v: this.v, slider: levelStyle === "sliders" };
      if (drag.slider) this.change(fromX(e.clientX));
    });
    this.host.addEventListener("pointermove", (e) => {
      if (!drag) return;
      this.change(drag.slider ? fromX(e.clientX) : drag.v + ((drag.y - e.clientY) / 160) * 255);
    });
    this.host.addEventListener("pointerup", () => { if (locked) nudgeLock(); drag = null; });
    wheelGate.add(this.host);
    this.host.addEventListener("wheel", (e) => {
      if (locked || !wheelGate.mine(this.host)) return;   // let the page scroll
      e.preventDefault(); this.change(this.v + (e.deltaY < 0 ? 5 : -5));
    }, { passive: false });
    this.host.addEventListener("keydown", (e) => {
      const d = { ArrowUp: 5, ArrowRight: 5, ArrowDown: -5, ArrowLeft: -5, PageUp: 25, PageDown: -25 }[e.key];
      if (d && locked) { e.stopPropagation(); nudgeLock(); }
      else if (d) { e.preventDefault(); e.stopPropagation(); this.change(this.v + d); }
    });
  }
}

// ============================================================ audio

const audio = {
  ctx: null, node: null, gain: null, ws: null, mic: null, micStream: null, level: 0,
  heardAt: 0, silent: false, watch: null,

  // Listening, and nothing has come for this long: say so (2026-12-28: the
  // server had lost the sound card, and Listen looked fine). The radio may
  // send no receive audio while it transmits, so that time doesn't count.
  SILENT_MS: 4000,
  checkSilent() {
    if (!this.ctx || S.tx) this.heardAt = performance.now();
    const silent = performance.now() - this.heardAt > this.SILENT_MS;
    if (silent !== this.silent) { this.silent = silent; audioWhy(); }
  },

  async start() {
    this.heardAt = performance.now();
    clearInterval(this.watch);
    this.watch = setInterval(() => this.checkSilent(), 1000);
    this.ctx = new AudioContext({ latencyHint: "interactive" });
    this.ctx.onstatechange = frameChanged;   // a browser may suspend it: the station's bar follows
    this.gain = this.ctx.createGain();
    this.setVolume($("#vol").value);
    if (this.ctx.audioWorklet) {
      await this.ctx.audioWorklet.addModule(BASE + "static/worklet.js");
      this.node = new AudioWorkletNode(this.ctx, "rx-player", { outputChannelCount: [1] });
      this.feed = (buf) => this.node.port.postMessage(buf, [buf]);
      this.node.port.postMessage({ agc: store.get("agc", true) });
    } else {
      // Plain-http fallback: browsers only expose AudioWorklet on secure origins.
      const ring = makeRing(this.ctx.sampleRate);
      this.node = this.ctx.createScriptProcessor(2048, 0, 1);
      this.node.onaudioprocess = (e) => ring.pull(e.outputBuffer.getChannelData(0));
      this.feed = (buf) => ring.push(new Int16Array(buf));
    }
    this.node.connect(this.gain).connect(this.ctx.destination);
    this.syncSocket();
  },

  // The audio socket is open while listening, or while the audio spectrum
  // needs it and is on screen. hostHidden: the station holds this page as a
  // hidden frame (UX plan PR 1c, 2026-11-19); a spectrum nobody sees is not
  // worth a socket's 32 kB/s.
  wantSpectrum: false, hostHidden: false,
  syncSocket() {
    const want = !!this.ctx || (this.wantSpectrum && !this.hostHidden);
    if (want && !this.ws) this.openSocket();
    else if (!want && this.ws) { const w = this.ws; this.ws = null; w.close(); this.level = 0; }
  },

  openSocket() {
    const sock = new WebSocket(withToken("audio"));
    sock.binaryType = "arraybuffer";
    sock.onmessage = (e) => {
      this.heardAt = performance.now();
      const s = new Int16Array(e.data);
      let sum = 0; for (let i = 0; i < s.length; i += 4) sum += s[i] * s[i];
      this.level = Math.sqrt(sum / (s.length / 4)) / 32768;
      if (this.wantSpectrum && !this.hostHidden) audioSpectrum.push(s);   // before feed(): that transfers the buffer
      if (this.ctx && this.feed) this.feed(e.data);   // player may still be loading
    };
    sock.onclose = () => {
      if (this.ws === sock) { this.ws = null; setTimeout(() => this.syncSocket(), 1500); }
    };
    this.ws = sock;
  },

  async stop() {
    this.micOff();
    const ctx = this.ctx; this.ctx = null; this.feed = null;
    clearInterval(this.watch); this.checkSilent();
    this.syncSocket();
    if (ctx) await ctx.close();
  },

  setAgc(on) {
    store.set("agc", on);
    if (this.node && this.node.port) this.node.port.postMessage({ agc: on });
  },

  setVolume(v) { if (this.gain) this.gain.gain.value = (v / 100) ** 2 * 2.5; store.set("vol", +v); },

  async micOn() {
    if (!window.isSecureContext || !navigator.mediaDevices) {
      toast("Browsers only allow the microphone over https. Start the server with --https.", "warn");
      return false;
    }
    if (!this.ctx) { await this.start(); setListen(true); }
    this.micStream = await micLevel.open();
    this.resume();
    const src = this.ctx.createMediaStreamSource(this.micStream);
    this.mic = new AudioWorkletNode(this.ctx, "mic-capture");
    // Speech band only: rumble, wind and handling noise below, and nothing above
    // what SSB carries (also the anti-alias for the 16 kHz the radio gets).
    const hp = new BiquadFilterNode(this.ctx, { type: "highpass", frequency: 150, Q: 0.707 });
    const lp = new BiquadFilterNode(this.ctx, { type: "lowpass", frequency: 2900, Q: 0.707 });
    const sink = this.ctx.createGain(); sink.gain.value = 0;
    src.connect(hp).connect(lp).connect(this.mic).connect(sink).connect(this.ctx.destination);
    this.micFrames = 0; this.micSent = 0;
    this.mic.port.onmessage = (e) => {
      if (!(e.data instanceof ArrayBuffer)) { micLevel.report(e.data.lvl); return; }
      this.micFrames++;
      if (this.tone) return;                           // the test tone goes out instead
      if (pttHeld && S.tx && this.ws && this.ws.readyState === 1) { this.ws.send(e.data); this.micSent++; }
    };
    const t = this.micStream.getAudioTracks()[0];
    micLevel.attach(t, this.mic);
    const st = t && t.getSettings ? t.getSettings() : {};
    pageLog(`mic on: "${t ? t.label : "no track"}" ${t ? t.readyState : ""}${t && t.muted ? " MUTED" : ""}, ` +
      `gain ${micLevel.gainDb} dB, AGC ${st.autoGainControl}, echo cancel ${st.echoCancellation}, ` +
      `noise suppr ${st.noiseSuppression}, ` +
      `audio ${this.ctx.state} ${this.ctx.sampleRate} Hz, socket ${this.ws ? this.ws.readyState : "none"}`);
    return true;
  },

  // Test tone: a steady 1 kHz at -12 dBFS sent while PTT is held, instead of
  // the mic, so power and ALC hold still while the level is set (mac-shack,
  // 2026-10-18: with speech it was "hard to tell").
  async toneOn() {
    if (!this.ctx) { await this.start(); setListen(true); }
    this.resume();
    const osc = this.ctx.createOscillator(); osc.frequency.value = 1000;
    const g = this.ctx.createGain(); g.gain.value = 0.25;
    const node = new AudioWorkletNode(this.ctx, "mic-capture", { processorOptions: { raw: true } });
    const sink = this.ctx.createGain(); sink.gain.value = 0;
    osc.connect(g).connect(node).connect(sink).connect(this.ctx.destination);
    osc.start();
    this.micFrames = 0; this.micSent = 0;
    node.port.onmessage = (e) => {
      this.micFrames++;
      if (pttHeld && S.tx && this.ws && this.ws.readyState === 1) { this.ws.send(e.data); this.micSent++; }
    };
    this.tone = { osc, node };
    pageLog("test tone on: 1 kHz, -12 dBFS");
  },

  toneOff() {
    if (!this.tone) return;
    this.tone.osc.stop(); this.tone.node.disconnect();
    this.tone = null;
  },

  // A suspended audio engine runs no worklet: the mic captures nothing and PTT
  // goes out silent (mac-shack, 2026-10-18: "audio suspended", 0 frames). Browsers
  // suspend a context made without a gesture, and can again later; resuming
  // needs a gesture, so the Mic click and every PTT press call this.
  resume() {
    if (this.ctx && this.ctx.state !== "running") {
      this.ctx.resume().catch((e) => pageLog(`audio resume failed: ${e.name}: ${e.message}`));
    }
  },

  // What the mic did while PTT was held (mac-shack, 2026-10-18: the server got
  // no audio and could not tell whether the browser captured or sent any).
  micReport() {
    if (!this.mic && !this.tone) return;
    const t = this.micStream && this.micStream.getAudioTracks()[0];
    pageLog(`voice${this.tone ? " (test tone)" : ""}: mic frames ${this.micFrames}, sent ${this.micSent}; track ${t ? t.readyState : "none"}` +
      `${t && t.muted ? " MUTED" : ""}; audio ${this.ctx ? this.ctx.state : "none"}; socket ` +
      `${this.ws ? this.ws.readyState : "none"}; S.tx ${!!S.tx}`);
    if (!this.tone) micLevel.txDone();
    this.micFrames = 0; this.micSent = 0;
  },

  micOff() {
    if (this.micStream) this.micStream.getTracks().forEach((t) => t.stop());
    if (this.mic) this.mic.disconnect();
    this.mic = null; this.micStream = null;
    micLevel.attach(null, null);
  },
};

// ============================================================ mic level

// The page's mic, per device. Each mic (its browser label: a PC's headset jack,
// Apple EarPods, the built-in mic) keeps its own gain, so speech arrives at the
// level the TX level was set for with the test tone: about TARGET dBFS RMS, its
// peaks held at CEIL (the tone's peak) by the limiter in worklet.js. The
// browser's own auto gain is off: it rides up in pauses and swings the level
// under the radio's ALC. Echo cancellation only for a built-in mic, which can
// hear the speaker; on a headset it only garbles. Mic check sets the gain from
// 5 s of normal speech; every page transmission ends with a verdict.
const micLevel = {
  TARGET: -24, CEIL: -12, MIN: -20, MAX: 30, CHECK_S: 5,
  GATE: -50,                 // dBFS after gain: quieter is a pause, not speech
  gainDb: 0, label: "", node: null, track: null, lvl: null, checking: null, tx: null,

  db: (x) => (x > 0 ? 20 * Math.log10(x) : -120),
  profiles() { return store.get("micProfiles", {}); },
  profile(label) { return this.profiles()[label || "default"] || null; },
  saveProfile(label, p) {
    const all = this.profiles(); all[label || "default"] = { ...(all[label || "default"] || {}), ...p };
    store.set("micProfiles", all);
  },
  builtIn: (label) => /built-?in|internal|macbook|imac|mac mini|studio display|webcam|camera|array/i.test(label || ""),
  bluetooth: (label) => /airpods|bluetooth|hands-?free|\bhfp\b|\bbt\b/i.test(label || ""),

  // getUserMedia for the chosen mic, falling back to the default if it is gone.
  async open() {
    const want = store.get("micDevice", "");
    let id;
    if (want && navigator.mediaDevices.enumerateDevices) {
      const devs = (await navigator.mediaDevices.enumerateDevices()).filter((d) => d.kind === "audioinput");
      const d = devs.find((x) => x.label === want);
      id = d && d.deviceId;
      if (!d && devs.some((x) => x.label)) toast(`"${want}" isn't connected: using the default mic.`, "warn");
    }
    const ec = this.builtIn(want);
    const c = (deviceId) => ({ audio: { ...(deviceId ? { deviceId: { exact: deviceId } } : {}),
      echoCancellation: ec, noiseSuppression: true, autoGainControl: false, channelCount: 1 } });
    try { return await navigator.mediaDevices.getUserMedia(c(id)); }
    catch (e) {
      if (!id) throw e;
      pageLog(`mic: "${want}" failed (${e.name}), using the default`);
      return navigator.mediaDevices.getUserMedia(c(undefined));
    }
  },

  attach(track, node) {
    this.track = track; this.node = node; this.lvl = null; this.checking = null; this.tx = null;
    if (track) {
      this.label = track.label || "default";
      const p = this.profile(this.label);
      this.gainDb = p ? p.gainDb : 0;
      this.send();
      track.onended = () => {
        toast(`The mic "${this.label}" went away (unplugged?). Mic is off.`, "warn");
        audio.micOff(); on($("#btn-mic"), false); renderTx();
      };
      if (this.bluetooth(this.label))
        toast("A Bluetooth mic sends narrow phone-call audio and adds delay. A wired mic sounds clearer on the air.", "warn");
      if (this.builtIn(this.label) && CFG.audio)
        toast("Built-in mic: it hears the room and the speaker. A headset mic is clearer.", "info");
      this.devices();
      if (!(p && p.checked)) this.note(`"${this.label}" hasn't been checked: the first PTT press runs Mic check (talk for ${this.CHECK_S} s).`, "warn");
    }
    this.render();
  },

  async devices() {
    const sel = $("#mic-dev");
    if (!navigator.mediaDevices.enumerateDevices) return;
    const devs = (await navigator.mediaDevices.enumerateDevices()).filter((d) => d.kind === "audioinput" && d.label);
    const seen = new Set();
    sel.replaceChildren(...devs.filter((d) => !seen.has(d.label) && seen.add(d.label)).map((d) => {
      const o = document.createElement("option");
      o.value = d.label;
      const p = this.profile(d.label);
      o.textContent = d.label.replace(/\s*\([0-9a-f]{4}:[0-9a-f]{4}\)$/i, "") + (p && p.checked ? "" : " (not checked)");
      return o;
    }));
    sel.value = this.label;
  },

  async choose(label) {
    store.set("micDevice", label);
    if (!audio.mic) return;
    audio.micOff();
    try { if (await audio.micOn()) on($("#btn-mic"), true); }
    catch (e) { toast(`Microphone: ${e.message}`, "warn"); on($("#btn-mic"), false); }
    renderTx();
  },

  send() { if (this.node) this.node.port.postMessage({ gainDb: this.gainDb }); },

  step(d) {
    this.gainDb = clamp(this.gainDb + d, this.MIN, this.MAX);
    this.saveProfile(this.label, { gainDb: this.gainDb });
    this.send(); this.render();
  },

  // One 100 ms report from the worklet: the mic's own RMS and peak (before
  // gain) and the limiter's deepest gain (1 = not limiting).
  report(l) {
    const r = { rms: this.db(l.rms) + this.gainDb, peak: this.db(l.peak) + this.gainDb, gr: -this.db(l.lim) };
    this.lvl = r;
    if (this.checking && this.checking.length < this.CHECK_S * 10) this.checking.push(r);
    if (this.tx && pttHeld && S.tx && this.tx.length < 3000) this.tx.push(r);   // 5 min cap
  },

  // Speech level of a run of reports: power mean over the speech, not the pauses.
  analyse(reps) {
    const speech = reps.filter((r) => r.rms > this.GATE);
    const quiet = reps.filter((r) => r.rms <= this.GATE).map((r) => r.rms).sort((a, b) => a - b);
    if (!speech.length) return { speechS: 0 };
    const p = speech.reduce((a, r) => a + 10 ** (r.rms / 10), 0) / speech.length;
    return {
      speechS: speech.length / 10, rms: 10 * Math.log10(p),
      peak: Math.max(...speech.map((r) => r.peak)),
      limiting: speech.filter((r) => r.gr > 3).length / speech.length,
      floor: quiet.length ? quiet[quiet.length >> 1] : null,
    };
  },

  // The page's mic is in use, not the test tone, and this mic has never had
  // a Mic check: PTT checks it before it may key.
  needsCheck() {
    if (!this.node || audio.tone) return false;
    const p = this.profile(this.label);
    return !(p && p.checked);
  },

  // beforeTx: started by a PTT press on an unchecked mic (the press did not key).
  async check(beforeTx = false) {
    if (!this.node || this.checking) return;
    const btn = $("#mic-check");
    btn.disabled = true;
    this.checking = [];
    this.note(beforeTx
      ? `"${this.label}" hasn't been checked, so that press didn't transmit. Talk now, as you would on the air, for ${this.CHECK_S} seconds…`
      : `Talk now, as you would on the air, for ${this.CHECK_S} seconds…`);
    renderTx();
    await new Promise((r) => setTimeout(r, this.CHECK_S * 1000 + 200));
    const reps = this.checking || []; this.checking = null;
    btn.disabled = false;
    renderTx();
    const a = this.analyse(reps);
    if (a.speechS < 1) {
      this.note(`Heard almost nothing from "${this.label}". Is it the right mic, unmuted, and close to your mouth?` +
        (beforeTx ? " PTT stays on Mic check until it hears you." : ""), "warn");
      pageLog(`mic check "${this.label}": no speech (${a.speechS} s)${beforeTx ? " (before TX)" : ""}`);
      return;
    }
    const was = this.gainDb;
    this.gainDb = clamp(Math.round(was + this.TARGET - a.rms), this.MIN, this.MAX) + 0;   // + 0: never -0
    this.saveProfile(this.label, { gainDb: this.gainDb, checked: new Date().toISOString().slice(0, 10) });
    this.send(); this.devices();
    const pinned = this.gainDb === this.MAX ? " That is the most gain there is: this mic is very quiet, move it closer." :
      this.gainDb === this.MIN ? " That is the least gain there is: this mic is very hot." : "";
    const noisy = a.floor != null && a.rms - a.floor < 20
      ? ` Background noise is only ${Math.round(a.rms - a.floor)} dB under your voice: quieter room or closer mic.` : "";
    this.note(`Checked: gain ${was} → ${this.gainDb} dB for "${this.label}".${pinned}${noisy}` +
      (beforeTx ? " Press PTT again to transmit." : ""), pinned || noisy ? "warn" : "");
    pageLog(`mic check "${this.label}": speech ${a.rms.toFixed(1)} dBFS at ${was} dB, gain now ${this.gainDb} dB` +
      `${a.floor != null ? `, floor ${a.floor.toFixed(0)}` : ""}${beforeTx ? " (before TX)" : ""}`);
    this.render(); renderTx();
  },

  txStart() { this.tx = this.node ? [] : null; },

  // After a page transmission with the mic: was it heard clearly? A quiet or
  // hot over with enough speech to judge (TRIM_MIN_S) moves this mic's gain
  // toward TARGET, at most TRIM_MAX dB an over, so a mic that drifted (moved,
  // swapped, a different room) corrects itself over the next transmissions
  // instead of only being told about it.
  TRIM_MIN_S: 1.5, TRIM_MAX: 10,
  trim(a) {
    if (a.speechS < this.TRIM_MIN_S) return 0;
    let d = 0;
    if (a.rms < this.TARGET - 8) d = this.TARGET - a.rms;
    else if (a.limiting > 0.3) d = Math.min(this.TARGET - a.rms, -3);   // peaky speech near TARGET: still come down
    return Math.round(clamp(d, -this.TRIM_MAX, this.TRIM_MAX)) + 0;
  },

  txDone() {
    const reps = this.tx; this.tx = null;
    if (!reps || reps.length < 5) return;
    const a = this.analyse(reps);
    const was = this.gainDb;
    const d = this.trim(a);
    if (d) {
      this.gainDb = clamp(was + d, this.MIN, this.MAX);
      this.saveProfile(this.label, { gainDb: this.gainDb });
      this.send(); this.render();
    }
    const moved = this.gainDb !== was ? ` Gain ${d < 0 ? "lowered" : "raised"} ${was} → ${this.gainDb} dB for the next one.` : "";
    let msg, warn = true;
    if (a.speechS < 0.5) msg = "Last transmission: almost no speech reached the radio. Check the mic, or run Mic check.";
    else if (a.rms < this.TARGET - 8) msg = `Last transmission was quiet (${Math.round(a.rms)} dBFS).` + (moved || " Raise the mic gain or run Mic check.");
    else if (a.limiting > 0.3) msg = `Last transmission was hot: limited ${Math.round(a.limiting * 100)}% of the time.` + (moved || " Lower the mic gain or back off the mic.");
    else { msg = `Last transmission: good level (${Math.round(a.rms)} dBFS).`; warn = false; }
    this.note(msg, warn ? "warn" : "");
    pageLog(`voice level "${this.label}": speech ${a.speechS} s at ${a.rms != null ? a.rms.toFixed(1) : "-"} dBFS, ` +
      `limiting ${Math.round((a.limiting || 0) * 100)}%, gain ${was} dB` + (this.gainDb !== was ? `, auto gain now ${this.gainDb} dB` : ""));
  },

  note(msg, cls = "") {
    const n = $("#mic-note");
    n.textContent = msg; n.className = `stat txl-note ${cls}`;
  },

  render() {
    $("#micl").hidden = !this.node;
    $("#micg-val").textContent = `${this.gainDb > 0 ? "+" : ""}${this.gainDb} dB`;
    $("#micg-down").disabled = this.gainDb <= this.MIN;
    $("#micg-up").disabled = this.gainDb >= this.MAX;
  },

  // Every animation frame: the meter, -60..0 dBFS, the target band marked.
  draw() {
    if (!this.node) return;
    const l = this.lvl, pct = (d) => clamp((d + 60) / 60 * 100, 0, 100);
    const bar = $("#mic-meter i"), pk = $("#mic-meter b");
    if (!l) { bar.style.width = "0"; pk.style.left = "0"; return; }
    bar.style.width = `${pct(l.rms)}%`;
    pk.style.left = `${pct(Math.min(l.peak, this.CEIL))}%`;
    bar.className = l.gr > 6 ? "hot" : l.rms > this.GATE && l.rms < this.TARGET - 8 ? "low" : "";
  },
};

// Waterfall from receive audio, for radios that don't send their own spectrum.
// Shows the ~3 kHz passband mapped onto RF using the dial frequency and mode.
const audioSpectrum = {
  N: 1024, RATE: 16000, MAX_HZ: 3000, CW_PITCH: 600,
  buf: new Float32Array(1024), fill: 0,
  init() {
    this.win = Float32Array.from({ length: this.N }, (_, i) => 0.5 - 0.5 * Math.cos((2 * Math.PI * i) / (this.N - 1)));
    this.re = new Float32Array(this.N); this.im = new Float32Array(this.N);
    this.bins = Math.round((this.MAX_HZ * this.N) / this.RATE);
    this.span = (this.bins * this.RATE) / this.N;
    this.out = new Uint8Array(this.bins);
    this.db = new Float32Array(this.bins);
    this.ref = null;
  },
  push(s) {
    for (let i = 0; i < s.length; i++) {
      this.buf[this.fill++] = s[i] / 32768;
      if (this.fill === this.N) { this.frame(); this.fill = 0; }   // ~16 lines/s
    }
  },
  frame() {
    const { N, re, im } = this;
    for (let i = 0; i < N; i++) { re[i] = this.buf[i] * this.win[i]; im[i] = 0; }
    fft(re, im);
    for (let k = 0; k < this.bins; k++) this.db[k] = 10 * Math.log10(re[k] * re[k] + im[k] * im[k] + 1e-12);
    // Scale against the audio's own noise floor, so a quiet radio looks like a loud one.
    const floor = Array.from(this.db).sort((a, b) => a - b)[(this.bins * 0.25) | 0];
    this.ref = this.ref === null ? floor : this.ref + (floor - this.ref) * 0.05;
    for (let k = 0; k < this.bins; k++) this.out[k] = clamp(40 + (this.db[k] - this.ref) * 2.5, 0, 160);
    // Audio tone -> RF: upper-sideband modes read upwards, lower-sideband reversed.
    const f = S.freq, span = this.span, line = this.out.slice();
    if (S.mode === "LSB") scope.pushLine(f - span, f, line.reverse());
    else if (S.mode === "CW") scope.pushLine(f - this.CW_PITCH, f - this.CW_PITCH + span, line);
    else if (S.mode === "CW-R") scope.pushLine(f + this.CW_PITCH - span, f + this.CW_PITCH, line.reverse());
    else scope.pushLine(f, f + span, line);
  },
};

// In-place radix-2 FFT.
function fft(re, im) {
  const n = re.length;
  for (let i = 1, j = 0; i < n; i++) {
    let bit = n >> 1;
    for (; j & bit; bit >>= 1) j ^= bit;
    j ^= bit;
    if (i < j) { [re[i], re[j]] = [re[j], re[i]]; [im[i], im[j]] = [im[j], im[i]]; }
  }
  for (let len = 2; len <= n; len <<= 1) {
    const ang = (-2 * Math.PI) / len, wr = Math.cos(ang), wi = Math.sin(ang);
    for (let i = 0; i < n; i += len) {
      let cr = 1, ci = 0;
      for (let k = 0; k < len / 2; k++) {
        const a = i + k, b = a + len / 2;
        const tr = re[b] * cr - im[b] * ci, ti = re[b] * ci + im[b] * cr;
        re[b] = re[a] - tr; im[b] = im[a] - ti; re[a] += tr; im[a] += ti;
        [cr, ci] = [cr * wr - ci * wi, cr * wi + ci * wr];
      }
    }
  }
}
audioSpectrum.init();

function makeRing(outRate) {
  const cap = 32000, buf = new Float32Array(cap), step = 16000 / outRate;
  let r = 0, n = 0, pos = 0, playing = false;
  return {
    push(s) {
      for (let i = 0; i < s.length; i++) {
        if (n === cap) { r = (r + 1) % cap; n--; }
        buf[(r + n) % cap] = s[i] / 32768; n++;
      }
      if (n > 8000) { const d = n - 3200; r = (r + d) % cap; n -= d; }
    },
    pull(out) {
      if (!playing && n < 3200) { out.fill(0); return; }
      playing = true;
      for (let i = 0; i < out.length; i++) {
        if (n < 2) { playing = false; out.fill(0, i); return; }
        const a = buf[r], b = buf[(r + 1) % cap];
        out[i] = a + (b - a) * pos; pos += step;
        while (pos >= 1) { pos -= 1; r = (r + 1) % cap; n--; }
      }
    },
  };
}

function setListen(onState) {
  on($("#btn-listen"), onState);
  $("#btn-listen span").textContent = onState ? "Listening" : "Listen";
  frameChanged();
}

// ============================================================ transmit

let armed = false, pttHeld = false, pttKeepalive = null, txSince = 0;
let txStopped = null;  // STOP TX latched on the server: {at, by}, or null
let wlArmed = false;   // a Winlink session owns the radio: the page's PTT waits

// Outside the amateur bands a radio won't transmit (the IC-7300 keyed nothing
// on 14.369 MHz, which looked like a dead mic: mac-shack, 2026-10-18).
function outOfBand() {
  const f = S.freq || 0;
  return !!f && !bandOf(f) && !(f >= 222e6 && f <= 225e6);
}

// G90: the page's audio reaches the transmitter only with DATA on (USB-D).
function needsData() {
  return !!(CAPS.tx_audio_needs_data && (audio.mic || audio.tone) && (CAPS.data_modes || []).includes(S.mode) && !S.data);
}

function pttDown() {
  if (!armed || pttHeld || !CFG.tx_allowed || wlArmed || needsData() || outOfBand()) return;
  // A mic never checked goes on the air at whatever level it happens to have
  // (linux-station, 2026-12-02: a "Default" mic at gain 0 arrived 16 dB hot, limited
  // ~80% of every over, and nobody came back). The press runs Mic check
  // instead of keying; the next press transmits.
  if (micLevel.checking) return;
  if (micLevel.needsCheck()) { micLevel.check(true); return; }
  pttHeld = true;
  audio.resume();                          // a gesture: the one moment a browser lets it run
  $("#ptt").classList.add("active");
  // mic: whether this page sends audio. Only then does the server switch the
  // radio to USB audio and the voice level; otherwise the radio's own mic.
  const mic = !!audio.mic || !!audio.tone;
  if (!mic && CFG.audio) toast("Mic is off: this page sends no audio, the radio's own mic is used. Turn Mic on to talk from here.", "warn");
  send({ t: "set", k: "tx", v: true, mic });
  if (audio.mic && !audio.tone) micLevel.txStart();
  // Dead-man keep-alive: the server unkeys if these stop.
  pttKeepalive = setInterval(() => send({ t: "set", k: "tx", v: true, mic }), 500);
}

function pttUp() {
  if (!pttHeld) return;
  pttHeld = false;
  setTimeout(() => audio.micReport(), 300);   // after the last frames went out
  clearInterval(pttKeepalive);
  $("#ptt").classList.remove("active");
  send({ t: "set", k: "tx", v: false });
}

function setArmed(v) {
  armed = v && CFG.tx_allowed;
  if (!armed) pttUp();
  const b = $("#btn-arm");
  on(b, armed); b.setAttribute("aria-checked", armed);
  b.querySelector("b").textContent = armed ? "ARMED" : "SAFE";
  render();
}

// The radio page's STOP TX names its own radio (2026-12-12, UX build PR 4):
// beside the station's "STOP TX · All HF" it read the same, and it stops
// only this radio. Text and accessible name change together.
function stopLabel() {
  const rig = (typeof CFG === "object" && CFG && CFG.name) || "this radio";
  const t = `${txStopped ? "TX STOPPED" : "STOP TX"} · ${rig}`;
  const b = $("#tx-stop");
  b.textContent = t;
  b.setAttribute("aria-label", txStopped ? `Transmit stopped on the ${rig}` : `Stop transmit on the ${rig}`);
}

// STOP TX: one press, no confirm, from any view. The server latches it (a
// reload, or another page, sees it); Resume asks first, as it allows keying.
const txStop = {
  show(stopped) {
    txStopped = stopped;
    document.body.classList.toggle("tx-stopped", !!stopped);
    $("#tx-stop-banner").hidden = !stopped;
    stopLabel();
    if (stopped) {
      pttUp();
      const at = new Date(stopped.at * 1000);
      $("#tx-stop-detail").textContent = `at ${at.toLocaleTimeString()} by ${stopped.by}. Nothing on this radio keys or tunes until Resume.`;
    }
    renderTx();
  },
};
$("#tx-stop").addEventListener("click", () => {
  pttUp();
  send({ t: "tx_stop" });
  if (!ws || ws.readyState !== 1) toast("Not connected to the station: STOP TX did not reach it. Switch the radio off.", "warn");
});
$("#b-hold").addEventListener("click", () => send({ t: "hold_release" }));
$("#tx-resume").addEventListener("click", () => {
  if (confirm("Resume transmit? Nothing is re-armed; Winlink must be started again.")) send({ t: "tx_resume" });
});

function renderTx() {
  const ptt = $("#ptt");
  ptt.disabled = !armed || !CFG.tx_allowed || !S.connected || wlArmed || txStopped || needsData() || outOfBand();
  $("#btn-arm").disabled = !CFG.tx_allowed;
  $("#ptt-sub").textContent = !CFG.tx_allowed ? "receive-only station"
    : txStopped ? "transmit stopped · Resume TX first"
    : wlArmed ? "Winlink session armed · waits until it ends"
    : outOfBand() ? "outside the amateur bands · tune into a band"
    : needsData() ? `turn DATA on · plain ${S.mode} sends no audio from here`
    : !armed ? "arm TX to transmit" : S.tx ? "on air"
    : micLevel.checking ? "mic check · keep talking"
    : micLevel.needsCheck() ? "mic not checked · press to check it first"
    : "hold · or hold space";
  if (S.tx && !txSince) txSince = performance.now();
  if (!S.tx) txSince = 0;
}

function tickTx() {
  if (txSince) {
    const s = (performance.now() - txSince) / 1000;
    $("#tx-timer").textContent = `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, "0")}`;
    $("#ptt-ring").style.width = `${clamp(s / (CFG.tx_timeout || 180), 0, 1) * 100}%`;
  } else {
    $("#tx-timer").textContent = "";
    $("#ptt-ring").style.width = "0";
  }
}

// ============================================================ transmit level

// The codec's transmit level per band, for Winlink (while armed), Voice
// (while this page's PTT is held) and JS8 (while the station's JS8 tab is
// armed: jf8call has no level of its own). Steps apply live when that use holds the
// codec on this band; Save writes the band's level into the host file.
const txLevel = {
  cfg: null, use: null, snap: {}, band: null,
  LABEL: { winlink: "Winlink", voice: "Voice", js8: "JS8" },

  config(c) {
    this.cfg = c && c.uses && c.uses.length ? c : null;
    $("#txl").hidden = !this.cfg || !CFG.tx_allowed;
    if (!this.cfg) return;
    const seg = $("#txl-use");
    seg.replaceChildren();
    for (const u of this.cfg.uses) {
      const b = document.createElement("button");
      b.className = "chip"; b.dataset.use = u; b.textContent = this.LABEL[u] || u;
      b.onclick = () => { this.use = u; store.set("txlUse", u); this.render(); };
      seg.append(b);
    }
    const saved = store.get("txlUse", null);
    this.use = this.cfg.uses.includes(saved) ? saved : this.cfg.uses[0];
    $("#txl-save").hidden = !this.cfg.save;
    this.refresh();
  },

  refresh() {
    if (!this.cfg) return;
    this.band = (bandOf(S.freq) || {}).n || null;
    for (const u of this.cfg.uses) send({ t: "codec_get", use: u });
  },

  bandMaybeChanged() {
    if (this.cfg && ((bandOf(S.freq) || {}).n || null) !== this.band) this.refresh();
  },

  event(m) { this.snap[m.use] = m; this.render(); },

  step(db) {
    if (locked) { nudgeLock(); return; }
    send({ t: "codec_step", use: this.use, db });
  },

  render() {
    if (!this.cfg) return;
    document.querySelectorAll("#txl-use .chip").forEach((c) => on(c, c.dataset.use === this.use));
    const s = this.snap[this.use], val = $("#txl-val");
    if (!s) { val.textContent = "…"; return; }
    val.textContent = `${s.band || "default"} ${s.db} dB`;
    val.classList.toggle("live", !!s.live);
    val.classList.toggle("unsaved", !!s.unsaved);
    // In words, not only colour and a dot: phones show no tooltips (review 2026-10-18).
    const notes = [];
    if (s.live) notes.push("on the air now");
    if (!s.own) notes.push(`${s.band || "this band"} uses the default`);
    if (s.unsaved) notes.push(s.save ? "not saved: a restart loses it" : "lost on restart (saving is off)");
    if (s.saved_db != null && s.db > s.saved_db) notes.push(`above the saved ${s.saved_db} dB: watch power and ALC`);
    if (s.min_db != null && s.db <= s.min_db) notes.push(`floor ${s.min_db} dB`);
    if (s.db >= s.max_db) notes.push(`ceiling ${s.max_db} dB`);
    const note = $("#txl-note");
    note.textContent = notes.join(" · ");
    note.classList.toggle("warn", s.saved_db != null && s.db > s.saved_db);
    val.title = (s.live ? "In use now. " : "") + (s.unsaved ? "Not saved: lost on restart. " : "")
      + (s.own ? "" : "This band uses the default level. ")
      + (s.min_db != null ? `Floor ${s.min_db} dB.` : "");
    $("#txl-down").disabled = s.min_db != null && s.db <= s.min_db;
    $("#txl-up").disabled = s.db >= s.max_db;
    $("#txl-save").disabled = !s.save || !s.unsaved;
  },
};

// ============================================================ build controls


// The stack itself is common.js's bandStackTarget (one stored stack for this
// page and the station's rig bar; UX plan PR 1d, 2026-11-19).
function bandStack(target) {
  if (locked) { nudgeLock(); return; }
  const mem = bandStackTarget(target, S);
  if (!mem) return;
  tune(mem.f);
  if (mem.m !== S.mode) setRadio("mode", mem.m);
}

// Rebuild everything that depends on which radio is connected.
function applyCaps() {
  document.title = `${CAPS.name} Remote`;
  $(".brand-name").textContent = CAPS.name;
  buildFreq();

  const bands = $("#bands");
  // Every control that can change band says what that does (UX plan PR 1d, 2026-11-19).
  const note = bandChangeNote(CFG.auto_tune);
  bands.replaceChildren(...BANDS.filter((b) => b.hi > CAPS.freq[0] && b.lo < CAPS.freq[1])
    .map((b) => {
      const c = chip(b.label || b.n + "m", b.n, bandStack);
      c.title = `${b.label || b.n + " m"}: where this band was last left. ${note}`;
      return c;
    }));
  $("#btn-ab").title = `Select VFO A / B. ${note}`;
  $("#btn-swap").title = `Swap VFO A and B. ${note}`;
  freqTitle();
  const modes = $("#modes");
  modes.replaceChildren(...MODE_ORDER.filter((m) => CAPS.modes.includes(m))
    .map((m) => chip(m, m, (v) => setRadio("mode", v))));
  if (CAPS.data_modes.length) modes.append(chip("DATA", "DATA", () => setRadio("data", !S.data)));
  $("#filters").replaceChildren(...Array.from({ length: CAPS.filters }, (_, i) =>
    chip(`FIL${i + 1}`, i + 1, (v) => setRadio("filter", v))));
  $("#agcs").replaceChildren(...CAPS.agc.map(([v, l]) => chip(l, v, (x) => setRadio("agc", x))));
  $("#filters").parentElement.hidden = !CAPS.filters;
  $("#agcs").parentElement.hidden = !CAPS.agc.length;

  // Hide what this radio doesn't have. No radio scope but audio: draw from audio.
  const audioScope = !CAPS.scope && !!CFG.audio;
  $(".scope").hidden = !CAPS.scope && !audioScope;
  $(".scope").classList.toggle("audio-scope", audioScope);
  // A scope whose span the radio keeps (the X6200's): no span or centre/fixed here.
  $(".scope").classList.toggle("fixed-scope", !!CAPS.scope && !!CAPS.scope_fixed);
  wf3d.show();
  $(".scope-head .label").textContent = audioScope ? "Audio spectrum · passband" : "Spectrum";
  scopeEmptyText();
  audio.wantSpectrum = audioScope;
  audio.syncSocket();
  $(".sub-vfo").hidden = $("#btn-ab").hidden = $("#btn-swap").hidden = !has("vfo_b");
  // Split needs VFO B over CAT; the G90's own split would TX on a stale B.
  $("#btn-split").hidden = !(has("split") && has("vfo_b"));
  $("#btn-split").parentElement.hidden = !has("vfo_b") && !has("split");
  $("#power-btn").hidden = !has("power_on");
  let shown = 0;
  document.querySelectorAll(".knob").forEach((k) => { k.hidden = !CAPS.levels.includes(k.dataset.key); shown += !k.hidden; });
  $("#knobs").style.setProperty("--knob-cols", shown || 1);
  for (const m of ["po", "swr", "alc"]) $(`#m-${m}`).closest(".tm").hidden = !CAPS.meters.includes(m);
  $(".tx-meters").hidden = !["po", "swr", "alc"].some((m) => CAPS.meters.includes(m));
  $("#t-preamp").hidden = CAPS.preamp.length < 2;
  $("#t-nb").hidden = !has("nb");
  $("#t-nr").hidden = !has("nr");
  $("#t-tuner").hidden = $("#t-tune").hidden = !has("tuner");
}

function applyConfig(cfg) {
  CFG = cfg;
  txStop.show(cfg.tx_stopped || null);
  if (cfg.caps) CAPS = cfg.caps;
  applyCaps();
  $("#sim-badge").hidden = !CFG.sim;
  $("#rx-only-badge").hidden = CFG.tx_allowed;
  // An amplifier behind the radio: the radio's meters measure ITS output, the
  // amp's drive, and the match into the amp's input, not the antenna's.
  const amp = CFG.amp;
  $("#amp-badge").hidden = !amp;
  $("#amp-badge").textContent = amp ? `${amp.name} · ${amp.max_drive_watts} W drive cap` : "";
  $("#amp-badge").title = amp ? "PO and SWR here are the radio's: the amp's drive and its input match. "
    + "The antenna's SWR is on the amp's own panel." : "";
  $("#m-po").closest(".tm").querySelector(".label").textContent = amp ? "Drive" : "PO";
  $("#m-swr").closest(".tm").querySelector(".label").textContent = amp ? "SWR in" : "SWR";
  $("#btn-listen").disabled = !CFG.audio;
  $("#btn-mic").disabled = !CFG.audio || !CFG.tx_allowed;
  audioWhy();
  stopLabel();
  txLevel.config(CFG.codec);
  render(); renderMeters();
}

// Why Listen or Mic can't be used, from what is known without asking for
// anything (2026-12-12, UX build PR 3: they were greyed with no word on why).
// Never a permission prompt here: the microphone is asked for only by Mic.
function audioWhy() {
  const line = $("#audio-why"), listen = $("#btn-listen"), mic = $("#btn-mic");
  const both = !CFG.audio ? "Audio unavailable on this station" : "";
  const micWhy = both || (!CFG.tx_allowed ? "Receive only" : !window.isSecureContext ? "The microphone needs https" : "");
  const silent = audio.silent ? "No audio from the radio" : "";
  line.textContent = [silent, micWhy].filter(Boolean).join(" · ");
  line.hidden = !line.textContent;
  for (const [b, why] of [[listen, both || silent], [mic, micWhy]]) {
    if (why) b.setAttribute("aria-describedby", "audio-why"); else b.removeAttribute("aria-describedby");
  }
}

function buildControls() {
  const spans = $("#spans");
  for (const [v, l] of SPANS) spans.append(chip(l, v, (x) => setRadio("scope_span", x)));
  const steps = $("#steps");
  for (const [v, l] of STEPS) steps.append(chip(l, v, (x) => { step = x; store.set("step", x); render(); }));

  $("#btn-center").onclick = () => setRadio("scope_mode", "center");
  $("#btn-fixed").onclick = () => setRadio("scope_mode", "fixed");
  $("#btn-3d").onclick = () => wf3d.set(!wf3d.on());
  $("#btn-scope-more").onclick = () => {
    const b = $("#btn-scope-more"), open = b.getAttribute("aria-expanded") !== "true";
    b.setAttribute("aria-expanded", String(open));
    $("#scope-more").classList.toggle("open", open);
  };
  $("#btn-split").onclick = () => setRadio("split", !S.split);
  $("#btn-ab").onclick = () => setRadio("vfo", S.vfo === "A" ? "B" : "A");
  $("#btn-swap").onclick = () => send({ t: "swap" });
  $("#txl-down").onclick = () => txLevel.step(-1);
  $("#txl-up").onclick = () => txLevel.step(+1);
  $("#txl-save").onclick = () => send({ t: "codec_save", use: txLevel.use });
  $("#txl-tone").onclick = async () => {
    if (audio.tone) { audio.toneOff(); on($("#txl-tone"), false); renderTx(); return; }
    try {
      await audio.toneOn();
      on($("#txl-tone"), true);
      toast("Test tone on: PTT now sends a steady 1 kHz tone instead of the mic. Set the level by power and ALC, then turn it off.", "info");
    } catch (e) { toast(`Test tone: ${e.message}`, "warn"); }
    renderTx();
  };

  $("#t-preamp").onclick = () => setRadio("preamp", (S.preamp + 1) % CAPS.preamp.length);
  $("#t-att").onclick = () => setRadio("att", !S.att);
  $("#t-nb").onclick = () => setRadio("nb", !S.nb);
  $("#t-nr").onclick = () => setRadio("nr", !S.nr);
  $("#t-tuner").onclick = () => setRadio("tuner", S.tuner ? 0 : 1);
  $("#t-tune").onclick = () => { if (armed) setRadio("tuner", 2); };

  $("#power-btn").onclick = () => {
    if (S.connected) { if (confirm("Turn the radio off?")) send({ t: "power", v: false }); }
    else { send({ t: "power", v: true }); toast("Sent power-on to the radio"); }
  };

  $("#btn-listen").onclick = async () => {
    if (audio.ctx) { await audio.stop(); setListen(false); on($("#btn-mic"), false); }
    else {
      try { await audio.start(); setListen(true); }
      catch (e) { toast(`Audio failed: ${e.message}`, "warn"); audio.stop(); }
    }
  };
  $("#btn-mic").onclick = async () => {
    if (audio.mic) { audio.micOff(); on($("#btn-mic"), false); renderTx(); return; }
    try { if (await audio.micOn()) on($("#btn-mic"), true); }
    catch (e) {
      toast(`Microphone: ${e.message}`, "warn");
      pageLog(`mic failed: ${e.name}: ${e.message}`);
    }
    renderTx();
  };
  $("#mic-dev").onchange = (e) => micLevel.choose(e.target.value);
  $("#micg-down").onclick = () => micLevel.step(-1);
  $("#micg-up").onclick = () => micLevel.step(+1);
  $("#mic-check").onclick = () => micLevel.check();
  if (navigator.mediaDevices) navigator.mediaDevices.ondevicechange = () => { if (audio.mic) micLevel.devices(); };
  const agcBtn = $("#btn-agc");
  on(agcBtn, store.get("agc", true));
  agcBtn.onclick = () => { const v = !store.get("agc", true); audio.setAgc(v); on(agcBtn, v); };
  const vol = $("#vol");
  vol.value = store.get("vol", 70);
  vol.oninput = () => audio.setVolume(vol.value);

  $("#btn-lock").onclick = () => setLocked(!locked);
  $("#btn-arm").onclick = () => setArmed(!armed);
  const ptt = $("#ptt");
  ptt.addEventListener("pointerdown", (e) => { ptt.setPointerCapture(e.pointerId); pttDown(); });
  ptt.addEventListener("pointerup", pttUp);
  ptt.addEventListener("pointercancel", pttUp);
  ptt.addEventListener("lostpointercapture", pttUp);
  ptt.addEventListener("contextmenu", (e) => e.preventDefault());

  // Keyboard: ←/→ tune (shift ×10), [ ] step, space = PTT.
  // A focused control keeps its own keys: Space on a focused STOP TX was PTT
  // and, armed, keyed the radio instead of stopping it (2026-12-12 UX review).
  // So Space, L, the arrows and [ ] are the page's only when no control has
  // the keyboard; the control's native activation runs instead. The PTT
  // button is the one control whose own key is PTT.
  // A button, link, switch or tab has the keyboard only when the keyboard
  // put it there. A mouse click leaves the button focused too, and Space
  // after clicking TUNE would have tuned again (a carrier) and after ARM
  // disarmed, where it was PTT; so the control a pointer pressed is
  // remembered until it loses focus. Not :focus-visible: Chrome turns that
  // on at the keydown itself. Text entry and selects always keep their keys.
  const CTRL = "button, a[href], summary, [role=switch], [role=tab]";
  let pointerCtrl = null;
  document.addEventListener("pointerdown", (e) => {
    pointerCtrl = e.target instanceof Element ? e.target.closest(CTRL) : null;
  }, true);
  document.addEventListener("focusout", (e) => { if (e.target === pointerCtrl) pointerCtrl = null; }, true);
  const ownKeys = (e) => {
    const t = e.target;
    if (!(t instanceof Element) || (e.code === "Space" && t.closest("#ptt"))) return false;
    if (t.closest("input, textarea, select, [contenteditable]")) return true;
    const c = t.closest(CTRL);
    return !!c && c !== pointerCtrl;
  };
  window.addEventListener("keydown", (e) => {
    if (ownKeys(e) || window.rrShortcuts?.open()) return;     // the shortcuts card is open: nothing keys or tunes
    if (e.code === "Space") { e.preventDefault(); if (!e.repeat) pttDown(); return; }
    if (e.key === "l" || e.key === "L") { setLocked(!locked); return; }
    const mult = e.shiftKey ? 10 : 1;
    if (locked && e.key.startsWith("Arrow")) { nudgeLock(); return; }
    if (e.key === "ArrowRight" || e.key === "ArrowUp") { e.preventDefault(); tune(snap(S.freq) + step * mult); }
    else if (e.key === "ArrowLeft" || e.key === "ArrowDown") { e.preventDefault(); tune(snap(S.freq) - step * mult); }
    else if (e.key === "[" || e.key === "]") {
      const i = STEPS.findIndex(([v]) => v === step);
      step = STEPS[clamp(i + (e.key === "]" ? 1 : -1), 0, STEPS.length - 1)][0];
      store.set("step", step); render();
    }
  });
  window.addEventListener("keyup", (e) => { if (e.code === "Space") pttUp(); });
  window.addEventListener("blur", pttUp);
  document.addEventListener("visibilitychange", () => { if (document.hidden) pttUp(); });
}

// ============================================================ boot

// Shared gradient for knob caps.
document.body.insertAdjacentHTML("beforeend", `<svg width="0" height="0" style="position:absolute"><defs>
  <radialGradient id="knobcap" cx="40%" cy="30%" r="80%"><stop offset="0" stop-color="#2a323c"/><stop offset="1" stop-color="#0e1318"/></radialGradient>
</defs></svg>`);

Object.assign(S, { freq: 14_074_000, freq_b: 7_074_000, mode: "USB", filter: 1, vfo: "A", agc: 2, preamp: 0, scope_span: 25000, scope_mode: "center" });
applyCaps();
bindFreq();
buildControls();
setLocked(locked);
const knobs = [...document.querySelectorAll(".knob")].map((h) => new Knob(h));
document.querySelectorAll("#level-style .chip").forEach((c) => (c.onclick = () => setLevelStyle(c.dataset.v)));
setLevelStyle(levelStyle);
const scope = new Scope();
render();
renderMeters();
connect();

setInterval(() => {
  const d = new Date();
  $("#utc").textContent = `${d.toISOString().slice(11, 19)} UTC`;
}, 1000);

rafLoop(() => {
  drawSmeter();
  renderMeters();
  tickTx();
  $("#audio-level").style.width = `${clamp(audio.level * 400, 0, 100)}%`;
  micLevel.draw();
});

// ============================================================ the station's handle on this page

// window.rrFrame (UX plan 5.2, PR 1c, 2026-11-19): when this page is a frame
// of the station page, the station calls it directly (same origin, /r/<id>/).
// A direct call, not postMessage: the bar's click activates this same-origin
// frame too, and a synchronous call keeps the AudioContext inside that click
// on stricter browsers. Receive only, but for ptt(): nothing else here sends
// the radio server a message, so it never retunes or claims a Winlink session.
function frameChanged() {
  const f = window.rrFrame;
  if (!f || typeof f.onchange !== "function") return;
  try { f.onchange({ listening: f.listening(), locked }); } catch { /* the host's problem, not ours */ }
}

if (document.documentElement.classList.contains("embedded")) {
  // A running context within this long, or Listen gives up (audio.start does
  // not check: a context made outside a gesture stays suspended and silent).
  const RUNNING_MS = 1500;
  const running = () => !!audio.ctx && audio.ctx.state === "running";
  const untilRunning = (ctx) => new Promise((done) => {
    if (ctx.state === "running") { done(true); return; }
    const t = setTimeout(() => { ctx.removeEventListener("statechange", seen); done(ctx.state === "running"); }, RUNNING_MS);
    const seen = () => { if (ctx.state === "running") { clearTimeout(t); ctx.removeEventListener("statechange", seen); done(true); } };
    ctx.addEventListener("statechange", seen);
  });

  async function listenOn(started) {
    if (!started) {
      if (audio.ctx) return running();
      return false;
    }
    try {
      await started;
      if (await untilRunning(audio.ctx)) { setListen(true); return true; }
    } catch (e) { console.warn("listen from the station failed", e); }
    await audio.stop();
    setListen(false);
    on($("#btn-mic"), false);
    return false;
  }

  async function listenOff() {
    if (audio.ctx) { await audio.stop(); on($("#btn-mic"), false); }
    setListen(false);
    return false;
  }

  // Serialized: each call runs after the one before it settles, so rapid
  // toggles end in the last state asked for. When nothing is running, the
  // AudioContext is made and resumed synchronously, inside the caller's click.
  let queue = null;
  function listen(want) {
    want = !!want;
    const begin = () => {
      if (!want) return listenOff();
      if (!CFG.audio) return listenOn(null);
      // resume() directly, not audio.resume(): its failure path logs to the
      // radio server, and this path sends the server nothing.
      const wake = () => { const c = audio.ctx; if (c && c.state !== "running") c.resume().catch(() => {}); };
      if (audio.ctx) { wake(); return listenOn(Promise.resolve()); }
      const started = audio.start();     // makes the context before its first await
      wake();
      return listenOn(started);
    };
    const p = queue ? queue.then(begin, begin) : begin();
    const mine = p.then((v) => v, () => false);
    queue = mine;
    mine.then(() => { if (queue === mine) queue = null; });
    return mine;
  }

  // The Operate pane (UX plan PR 2b, 2026-11-19): this page in a narrow
  // column beside the Roster and the Map. Layout only (app.css html.pane):
  // the top row keeps STOP TX and the connection state, the arm switch and
  // PTT stay in one slim row (2026-12-01); Levels, the rest of the TX panel
  // and Filter/AGC wait behind "Controls", closed on each visit. Every
  // control is still here, one click away; nothing that stops TX is behind
  // it, and nothing is sent to the radio server.
  function setPane(want) {
    const root = document.documentElement;
    if (want === root.classList.contains("pane")) return;
    let b = $("#pane-controls");
    if (!b) {
      b = document.createElement("button");
      b.id = "pane-controls";
      b.type = "button";
      b.className = "chip chip-mini pane-controls";
      b.textContent = "Controls";
      b.title = "Levels, Listen and Mic, TX level, Filter and AGC";
      b.onclick = () => paneOpen(!root.classList.contains("pane-open"));
      $(".topbar").insertBefore(b, $("#rtt"));
      const x = document.createElement("button");
      x.id = "pane-hide";
      x.type = "button";
      x.className = "chip chip-mini pane-controls";
      x.textContent = "✕";
      x.title = "Hide the radio pane here (Panels brings it back)";
      x.setAttribute("aria-label", "Hide the radio pane");
      x.onclick = () => window.rrFrame.onhidepane?.();
      $(".topbar").insertBefore(x, b);
    }
    paneOpen(false);
    root.classList.toggle("pane", want);
  }
  function paneOpen(open) {
    document.documentElement.classList.toggle("pane-open", open);
    const b = $("#pane-controls");
    if (b) { b.setAttribute("aria-expanded", String(open)); on(b, open); }
  }

  window.rrFrame = {
    v: 1,
    // shown:false (a hidden frame): no audio-spectrum socket unless listening,
    // and the scope and meter loops stop. pane: html.pane, the station's
    // Operate pane (PR 2b): app.css's .pane rules and the Controls disclosure.
    // hide (2026-12-22): the parts of the pane the operator turned off in
    // Operate's Panels menu, of `parts`; closable: whether the pane has its ✕.
    // The dial, STOP TX, the arm switch and PTT are not parts.
    parts: ["radio.meters", "radio.scope", "radio.bandmode"],
    onhidepane: null,
    setHost({ shown, pane, hide, closable } = {}) {
      if (typeof shown === "boolean") {
        audio.hostHidden = !shown;
        audio.syncSocket();
        pauseLoops(!shown);
      }
      if (typeof pane === "boolean") setPane(pane);
      for (const p of this.parts) document.documentElement.classList.toggle(`no-${p.slice(6)}`, !!hide?.includes(p));
      const x = $("#pane-hide");
      if (x) x.hidden = !closable;
    },
    listen,
    listening: running,
    // Space held on the station page, outside this frame (2026-12-14): the
    // radio pane keys exactly as a press of its own PTT would, and only when
    // that button is enabled (armed, connected, no STOP TX, no Winlink, in
    // band); pttDown keeps every one of its own refusals. The station can't
    // arm: nothing keys unless the operator armed TX on this page.
    // The one exception to "receive only" above.
    ptt(down) {
      if (!down) { pttUp(); return; }
      if (!$("#ptt").disabled) pttDown();
    },
    // PR 4a (2026-11-19): the station's spots for this radio, drawn as labels
    // on the scope. Nothing goes to the radio server from here.
    spots(list) { scope.setSpots(list); },
    onchange: null,
    // PR 4c (2026-11-19): the host sets a function; a click on a label calls
    // it with the label's key, and the station tunes (or refuses).
    onspot: null,
  };
}
