"use strict";

// Companion's decisions (2026-12-19): where CAT clients land. Pure: no DOM,
// no storage. station.js gives it the radio list, the stored focus choice and
// what the current station socket's hello said about the shared port.
//
// Two different things, kept apart because an app beside Nexus needs both:
//   fixed   the focus radio's own rigctl port: an app pointed there always
//           reaches that radio, whatever the focus is
//   shared  the station's shared rigctl port (Linux): a NEW client lands on
//           the radio the station put there (the one connected longest), not
//           on the focus radio. Changing focus moves no client, old or new.
//
//   radios       [{id, present, shared, rigctl, remote}] (station.py Radio.info)
//   preferredId  the operator's focus choice, or null
//   sharedPort   what the current hello said: 0 (no shared port on this
//                host), a port, or anything else (an old station that does
//                not say, a bad value): unknown
//   synced       a current station hello is in; without one nothing here is
//                current, so nothing is claimed
//
// -> {focusId, fallback, fixed, remote, shared, targetId, different}
//   fixed      the focus radio's own port, or null (unknown, a peer's radio)
//   remote     the peer station's name when the focus radio is a peer's
//   shared     0 (disabled), a port, or null (unknown)
//   targetId   the one radio the shared port goes to, or null (none, or more
//              than one claims it: the destination is not known)
//   different  the shared port goes to another radio than the focus one
(() => {
  function companionRoute({ radios = [], preferredId = null, sharedPort, synced = false } = {}) {
    const { focusId, fallback } = globalThis.RRUI.radioContext({ radios, preferredId });
    const focus = synced ? radios.find(r => r.present && r.id === focusId) : null;
    const port = p => Number.isInteger(p) && p > 0 && p <= 65535 ? p : null;
    const shared = synced ? (sharedPort === 0 ? 0 : port(sharedPort)) : null;
    const owners = shared ? radios.filter(r => r.present && !r.remote && r.shared === true) : [];
    const targetId = owners.length === 1 ? owners[0].id : null;
    return { focusId, fallback, fixed: focus && !focus.remote ? port(focus.rigctl) : null,
      remote: focus?.remote || null, shared, targetId,
      different: !!(focus && targetId && focusId !== targetId) };
  }
  // What Companion says about the route, in words (the readings its tests
  // pin). names: id -> the radio's name as the station lists it.
  //   fixed   the focus radio's own port, a peer's, or why it is not known
  //   shared  the shared port's destination for new clients, or why not
  //   focus   which radio the station acts on, and a kept choice not honoured
  // Nothing here says a client is connected, or which one: the station
  // cannot see that, and an app on a port it was given keeps that port.
  function companionWords(route, names = {}, preferredId = null, synced = false) {
    const n = (id) => names[id] || id;
    const focus = route.focusId ? n(route.focusId) : null;
    const fixed = !focus ? "No radio to act on"
      : route.remote ? `On ${route.remote} station, no local fixed port`
      : !synced ? "Fixed port unknown"
      : route.fixed ? `Fixed ${focus} ${route.fixed}` : `Fixed ${focus}: no port listed`;
    const shared = route.shared === 0 ? "Shared CAT disabled"
      : route.shared == null ? "Shared destination unknown"
      : !route.targetId ? `Shared ${route.shared} · Port known, destination unknown`
      : `Shared ${route.shared} → ${n(route.targetId)} for new clients${route.different ? " · Different radio" : ""}`;
    const kept = route.fallback && preferredId ? `Temporary focus ${focus || "none"} · preferred ${n(preferredId)} retained` : "";
    return { focus, fixed, shared, kept };
  }
  // The Heard rose for Companion (slice 03): PSKReporter's reports of this
  // station's signal (the Rose add-on's heard layer), on one band, every
  // mode, the current UTC hour and the 23 before it. null when it can't be
  // drawn honestly: no band (never broadened to All), no helper, or an index
  // that is not the shape the Rose tab sends (a count that is not a finite,
  // non-negative number included).
  function companionRose({ heard, band, now } = {}) {
    const view = globalThis.RRUI?.roseView;
    if (!view || !band || band === "All" || !Array.isArray(heard?.cells) ||
        !Array.isArray(heard.bands) || !Array.isArray(heard.months)) return null;
    for (const c of heard.cells) {
      if (!Array.isArray(c) || !(Number.isFinite(c[5]) && c[5] >= 0) || !Number.isInteger(c[2])) return null;
    }
    return view({ snap: heard, band, mode: "All", hours: 24, now });
  }

  const POINTS = ["N", "NNE", "NE", "ENE", "E", "ESE", "SE", "SSE", "S", "SSW", "SW", "WSW", "W", "WNW", "NW", "NNW"];

  // What Companion says about where the station was heard. Every state is a
  // different sentence: off, unavailable, waiting, and none in the window are
  // not the same fact.
  //   src     {state: "absent" | "off" | "error" | "loading" | "ok", why,
  //            heard, reason, stale}: the Rose add-on as the station sees it
  //   band    the focus radio's band ("20m") or null
  //   view    companionRose's result for it, or null
  // -> {state, title, peak, total, source, caveat, sectors: [{i, point, n, max}]}
  //   state   "ok" | "none" (no reports in the window) | "off" | "unavailable" | "waiting" | "no-band"
  function companionHeard({ src = {}, band = null, view = null } = {}) {
    const b = band ? band.replace(/m$/, " m").replace(/cm$/, " cm") : "";
    const out = { state: "unavailable", title: `${b ? `${b} · ` : ""}Heard you · 24 h`, peak: "", total: 0,
      source: "PSKReporter · station-wide", caveat: "", sectors: [] };
    if (src.state === "off") return { ...out, state: "off", peak: "Rose is off" };
    if (src.state === "absent" || src.state === "error") {
      return { ...out, peak: "Reports unavailable", caveat: src.why || "" };
    }
    if (src.state === "loading" || src.stale) return { ...out, state: "waiting", peak: "Waiting for reports" };
    if (!src.heard) {
      return src.reason ? { ...out, peak: "Reports unavailable", caveat: src.reason } : { ...out, state: "waiting", peak: "Waiting for reports" };
    }
    if (!band) return { ...out, state: "no-band", peak: "No band to report on", caveat: "The focus radio's band is not known now." };
    if (!view) return { ...out, peak: "Reports unavailable", caveat: "The reports index could not be read." };
    const caveat = src.reason || "";
    if (!view.total) return { ...out, state: "none", peak: `No reports on ${b} in 24 h`, caveat };
    const max = view.peak;
    const tops = view.sectors.map((s, i) => [i, s.n]).filter(([, n]) => n === max).map(([i]) => POINTS[i]);
    const unit = (n) => `report${n === 1 ? "" : "s"}`;
    const peak = tops.length === 1 ? `${tops[0]} · ${max} of ${view.total} ${unit(view.total)}`
      : `${tops.join(", ")} · ${max} each of ${view.total} ${unit(view.total)}`;
    return { ...out, state: "ok", peak, total: view.total, caveat,
      sectors: view.sectors.map((s, i) => ({ i, point: POINTS[i], n: s.n, max: s.n > 0 && s.n === max })).filter((s) => s.n > 0) };
  }

  // One lobe of the 16-sector rose in a 200-unit box centred on 0,0: north
  // up, clockwise, its length the share of the busiest lobe (88 at the
  // peak). "" when there is nothing to draw (an empty sector, a bad count).
  function lobePoints(index, count, peak) {
    if (!(peak > 0 && count > 0 && count <= peak)) return "";
    const point = (j, radius) => {
      const a = j * Math.PI / 8;
      return [Math.round(radius * Math.sin(a) * 10) / 10, Math.round(-radius * Math.cos(a) * 10) / 10].join(",");
    };
    const r = 88 * count / peak;
    return ["0,0", point(index - 0.40, r), point(index, r), point(index + 0.40, r)].join(" ");
  }
  Object.assign(globalThis.RRUI ??= {}, { companionRoute, companionWords, companionRose, companionHeard, lobePoints });
})();
