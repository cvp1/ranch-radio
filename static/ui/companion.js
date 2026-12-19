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
  Object.assign(globalThis.RRUI ??= {}, { companionRoute, companionWords });
})();
