"use strict";

// The VARA Chat panel (addons/varachat.py, vara_chat.py): chat mode on/off
// and what chat is doing. Chat mode takes xara from Pat; Pat's VARA HF is
// refused until it is off again. Text from the air goes through esc().
// Uses common.js (esc, toast).

(() => {
  let body = null, snap = {}, api = null;

  const LINK = { arming: "arming the radio", calling: "calling", listening: "listening for a call",
    connected: "connected", ending: "ending the link (station ID)" };

  function stateLine(s) {
    if (s.mode === "off") return s.ready ? `<span class="vc-warn">Not available here: ${esc(s.ready)}.</span>`
      : "Chat mode is off. VARA HF belongs to Winlink (Pat).";
    if (s.mode !== "on") return `Chat mode is ${esc(s.mode)}…`;
    const who = s.peer ? ` ${esc(s.peer)}` : "";
    return `Chat mode is on (${esc(s.radio || "")}, ${esc(s.mycall || "")}). Pat's VARA HF is paused. ` +
      (s.link ? `Link: ${esc(LINK[s.link] || s.link)}${who}.` : "No link.");
  }

  function render() {
    if (!body) return;
    const s = snap || {};
    const on = s.mode === "on" || s.mode === "starting";
    body.innerHTML = `<div class="varachat">
        <div class="vc-state stat">${stateLine(s)}</div>
        <div class="vc-row">
          <button class="chip vc-mode" ${s.mode === "off" && s.ready ? "disabled" : ""}>${on ? "Chat mode off" : "Chat mode on"}</button>
        </div></div>`;
    const b = body.querySelector(".vc-mode");
    if (b) b.onclick = () => api.send(on ? "mode_off" : "mode_on");
  }

  function event(m) {
    if (m.event === "state") { Object.assign(snap, m); delete snap.event; }
    else if (m.event === "line") snap.lines = (snap.lines || []).concat([m.line]).slice(-500);
    render();
  }

  addons.register("varachat", {
    mount(b, a) { body = b; api = a; render(); },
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
