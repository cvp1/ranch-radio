"use strict";

// The BBS panel: the BBS's node and its link, the send queue and the hour's
// packets, who has mail (counts only: the page never shows a mail's words),
// the bulletins (post and delete, as "station"), and what was asked of it
// lately. The server side is addons/bbs.py (bbs_core.py does the work).
// Text from the air (names, bulletins, activity) goes through esc().
// Uses common.js (esc, toast).

(() => {
  let body = null, snap = {}, api = null;

  const ago = (t) => {
    const s = Math.max(0, Math.round(Date.now() / 1000 - t));
    return s < 60 ? `${s}s` : s < 3600 ? `${Math.round(s / 60)}m` : s < 86400 ? `${Math.round(s / 3600)}h` : `${Math.round(s / 86400)}d`;
  };

  function render() {
    if (!body) return;
    const sum = snap.summary || { boxes: [], bulletins: [], boards: [] };
    const me = snap.me ? `${esc(snap.me.short || "")} ${esc(snap.me.id || "")}` : esc(snap.port || "");
    const link = snap.connected ? "connected" : `not connected${snap.error ? ": " + esc(snap.error) : ""}`;
    const mail = sum.mail ? ` · mail ${esc(sum.mail)}` : "";
    const boxes = sum.boxes.length
      ? sum.boxes.map((b) => `<tr><td>${esc(b.name)}</td><td>${b.unread}</td><td>${b.total}</td></tr>`).join("")
      : `<tr><td colspan="3" class="muted">No mail waiting.</td></tr>`;
    const bulletins = sum.bulletins.length
      ? sum.bulletins.map((b) => `<li><b>#${b.id}</b> ${esc(b.board)} · ${esc(b.from)} · ${ago(b.t)}
          <button class="chip chip-mini bbs-del" data-id="${b.id}" title="Delete bulletin ${b.id}">Delete</button>
          <div class="bbs-text">${esc(b.text)}</div></li>`).join("")
      : `<li class="muted">No bulletins.</li>`;
    const act = (snap.activity || []).slice(0, 20)
      .map((a) => `<li><span class="muted">${ago(a.t)}</span> ${esc(a.line)}</li>`).join("") || `<li class="muted">Nothing yet.</li>`;
    body.innerHTML = `<div class="bbs">
        <div class="stat">Node ${me} · ${link} · queue ${snap.queue || 0} · ${snap.hour || 0}/${snap.hour_max || 0} packets this hour${mail}</div>
        <section><h4>Mailboxes</h4>
          <table class="bbs-boxes"><thead><tr><th>Who</th><th>Unread</th><th>Total</th></tr></thead><tbody>${boxes}</tbody></table></section>
        <section><h4>Bulletins</h4>
          <div class="bbs-post">
            <select class="bbs-board">${sum.boards.map((b) => `<option>${esc(b)}</option>`).join("")}</select>
            <input class="bbs-new" maxlength="400" placeholder="Post a bulletin as station">
            <button class="chip chip-mini bbs-go">Post</button>
          </div>
          <ul class="bbs-list">${bulletins}</ul></section>
        <section><h4>Lately</h4><ul class="bbs-act">${act}</ul></section>
      </div>`;
    body.querySelector(".bbs-go").addEventListener("click", () => {
      const text = body.querySelector(".bbs-new").value.trim();
      if (!text) return;
      api.send("post", { board: body.querySelector(".bbs-board").value, text });
    });
    body.querySelectorAll(".bbs-del").forEach((el) => el.addEventListener("click", () => {
      api.send("delete", { id: Number(el.dataset.id) });
    }));
  }

  addons.register("bbs", {
    mount(b, a) { body = b; api = a; render(); },
    hello(s) { snap = s || {}; render(); },
    event(m) {
      if (m.status) Object.assign(snap, m.status);
      if (m.me) snap.me = m.me;
      if (m.summary) snap.summary = m.summary;
      if (m.queue !== undefined) snap.queue = m.queue;
      if (m.hour !== undefined) snap.hour = m.hour;
      if (m.activity) snap.activity = [m.activity, ...(snap.activity || [])].slice(0, 40);
      render();
    },
    off() { snap = {}; render(); },
    tab() {
      const unread = ((snap.summary || {}).boxes || []).reduce((n, b) => n + b.unread, 0);
      return { dot: snap.connected ? "ok" : "off", badge: unread || undefined,
               title: snap.connected ? `BBS: ${unread} unread waiting` : "BBS: node not connected" };
    },
    card() {
      const unread = ((snap.summary || {}).boxes || []).reduce((n, b) => n + b.unread, 0);
      return { state: snap.connected ? "on" : "off",
               lines: [snap.connected ? `${unread} unread waiting` : "node not connected"] };
    },
  });
})();
