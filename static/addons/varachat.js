"use strict";

// The VARA Chat panel (addons/varachat.py, vara_chat.py): chat mode on/off,
// a call or a listen window, the conversation, and a line to send. Chat mode
// takes xara from Pat; Pat's VARA HF is refused until it is off again. Text
// from the air goes through esc(). Uses common.js (esc, toast).

(() => {
  let body = null, snap = {}, api = null, timer = null;
  let draft = "", callDraft = "";          // kept across re-renders

  const LINK = { arming: "arming the radio", calling: "calling", listening: "listening for a call",
    connected: "connected to", ending: "ending the link (station ID)" };
  const mmss = (s) => { s = Math.max(0, Math.round(s)); return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`; };
  const hhmm = (ts) => new Date(ts * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });

  function stateLine(s) {
    if (!s.mode || s.mode === "off") return s.ready ? `<span class="vc-warn">Not available here: ${esc(s.ready)}.</span>`
      : "Chat mode is off. VARA HF belongs to Winlink (Pat).";
    if (s.mode !== "on") return `Chat mode is ${esc(s.mode)}…`;
    let link = "No link.";
    if (s.link) {
      const now = Date.now() / 1000;
      const left = s.link === "listening" && s.until ? `, ${mmss(s.until - now)} left`
        : s.link === "connected" && s.since ? `, ${mmss(s.session_max_s - (now - s.since))} left` : "";
      link = `${esc(LINK[s.link] || s.link)}${s.peer ? ` <b>${esc(s.peer)}</b>` : ""}${left}` +
        `${s.ptt ? ' <span class="vc-tx-on">TX</span>' : ""}${s.buffer ? ` · ${Number(s.buffer)} bytes to send` : ""}.`;
    }
    return `Chat mode on: ${esc(s.radio || "")}, ${esc(s.mycall || "")}. Pat's VARA HF is paused. ${link}`;
  }

  function lineHtml(l) {
    const who = l.kind === "tx" ? esc(snap.mycall || "me") : l.kind === "rx" ? esc(l.from || "") : "";
    return `<div class="vc-line vc-${esc(l.kind)}"><span class="vc-ts">${hhmm(l.ts)}</span> ` +
      (who ? `<span class="vc-who">${who}</span> ` : "") + `${esc(l.text)}</div>`;
  }

  function controls(s) {
    const on = s.mode === "on" || s.mode === "starting";
    const modeBtn = `<button class="chip vc-mode" ${!on && s.ready ? "disabled" : ""}>${on ? "Chat mode off" : "Chat mode on"}</button>`;
    if (s.mode !== "on") return `<div class="vc-row">${modeBtn}</div>`;
    if (!s.link) {
      return `<div class="vc-row">
          <input type="text" class="vc-call" placeholder="Callsign" maxlength="12" autocapitalize="characters" value="${esc(callDraft)}">
          <button class="chip vc-connect">Call</button>
          <span class="vc-sep">or</span>
          <select class="vc-min">${[5, 10, 15, 30].map((m) => `<option value="${m}"${m === 10 ? " selected" : ""}>${m} min</option>`).join("")}</select>
          <button class="chip vc-listen">Listen</button>
          ${modeBtn}
        </div>
        <div class="vc-hint stat">Tune the radio first: chat uses its frequency, inside your license's HF data sub-bands.</div>`;
    }
    const stop = `<button class="chip vc-disc">${s.link === "connected" ? "Disconnect" : s.link === "listening" ? "Stop listening" : "Abort"}</button>`;
    if (s.link === "connected") {
      return `<div class="vc-row">
          <input type="text" class="vc-text" placeholder="Type a line, Enter sends" maxlength="1000" value="${esc(draft)}">
          <button class="chip vc-send">Send</button>${stop}</div>`;
    }
    return `<div class="vc-row">${s.link === "ending" ? "" : stop}</div>`;
  }

  function render() {
    if (!body) return;
    const s = snap || {};
    const focus = document.activeElement && document.activeElement.classList.contains("vc-text");
    body.innerHTML = `<div class="varachat">
        <div class="vc-state stat">${stateLine(s)}</div>
        <div class="vc-lines">${(s.lines || []).map(lineHtml).join("") || '<div class="stat">Nothing yet.</div>'}</div>
        ${controls(s)}</div>`;
    const lines = body.querySelector(".vc-lines");
    lines.scrollTop = lines.scrollHeight;
    const on = s.mode === "on" || s.mode === "starting";
    const q = (c) => body.querySelector(c);
    if (q(".vc-mode")) q(".vc-mode").onclick = () => api.send(on ? "mode_off" : "mode_on");
    const call = q(".vc-call");
    if (call) {
      call.oninput = () => { callDraft = call.value.toUpperCase(); };
      const go = () => { if (callDraft.trim()) api.send("connect", { call: callDraft.trim() }); };
      q(".vc-connect").onclick = go;
      call.onkeydown = (e) => { if (e.key === "Enter") go(); };
    }
    if (q(".vc-listen")) q(".vc-listen").onclick = () => api.send("listen", { minutes: Number(q(".vc-min").value) });
    if (q(".vc-disc")) q(".vc-disc").onclick = () => api.send("disconnect");
    const text = q(".vc-text");
    if (text) {
      text.oninput = () => { draft = text.value; };
      const send = () => {
        if (!draft.trim()) return;
        api.send("send", { text: draft });
        draft = "";
        text.value = "";
      };
      q(".vc-send").onclick = send;
      text.onkeydown = (e) => { if (e.key === "Enter") send(); };
      if (focus) { text.focus(); text.setSelectionRange(draft.length, draft.length); }
    }
  }

  function tick() {
    // The countdowns only: the state line, not the inputs (no lost typing).
    const el = body && body.querySelector(".vc-state");
    if (el && snap.link) el.innerHTML = stateLine(snap);
  }

  function event(m) {
    if (m.event === "state") {
      const was = snap.link;
      Object.assign(snap, m);
      delete snap.event;
      if (was !== snap.link && snap.link === "connected") toast(`VARA Chat: connected to ${snap.peer}`);
    } else if (m.event === "line") {
      snap.lines = (snap.lines || []).concat([m.line]).slice(-500);
    }
    render();
  }

  addons.register("varachat", {
    mount(b, a) {
      body = b; api = a; render();
      if (!timer) timer = setInterval(tick, 1000);
    },
    hello(s) { snap = s || {}; render(); },
    event,
    off() { snap = {}; render(); },
    tab() {
      return { dot: snap.mode === "on" ? "ok" : "", badge: snap.link === "connected" ? "on air" : "",
        title: "Keyboard chat over VARA HF" };
    },
    card() {
      return { state: snap.mode === "on" ? "on" : "off", lines: [stateLine(snap).replace(/<[^>]+>/g, "")] };
    },
  });
})();
