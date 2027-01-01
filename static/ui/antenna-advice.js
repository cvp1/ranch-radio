"use strict";

// The rig bar's antenna chip and its panel (2026-12-16): which antenna a
// radio's mechanical coax switch is on, as the operator last said, and what
// the model recommends for the radio's band, by compass sector and path
// kind. Pure: no DOM. station.js passes the station's antennas view
// (antennas.py view(): list, radios, note, advice, advice_error), the radio
// and its band ("40m"; null when the radio isn't on an HF band).
//
// -> null when this radio has no switch configured (nothing is drawn), else
//   {radio, current, label, unknown, since, auto, follows, note, options: [{id, label, on, works}],
//    bandOk, sole, band,
//    advice: {state, why, confidence, note, generated, kinds: [{kind, desc,
//             sectors: [{from, to, pick, pickLabel, margin, differs, only}]}], differs,
//             notModeled: [label]}}
//   notModeled  this switch's antennas with no gain in the band (the fan on 30 m)
//   only      the sector's pick is the one antenna modeled there: no comparison
//   auto      the station assumed it from the band (by_band), nobody said so
//   follows   this radio has a by_band rule: a set by hand lasts until the next band change
//   unknown   no antenna known for this radio: the chip says so loudly
//   bandOk    the current antenna lists this band (false: the QSO isn't stamped with it)
//   sole      the label of the only antenna here that lists this band, else null: QSOs on it are
//             stamped with that one whatever the switch's record says (antennas.py stamp())
//   advice.state  "ok" | "none" (no file, unreadable: why says) | "no-band"
//             (not on an HF band) | "band-not-modeled"
//   differs   a sector whose pick is a named antenna other than the current
//             one ("either" never differs; neither does anything while unknown)
(() => {
  const KINDS = ["dx", "regional"];

  function antennaAdvice({ antennas = null, radio = null, band = null } = {}) {
    if (!antennas || typeof antennas !== "object" || antennas.error) return null;
    const sw = antennas.radios?.[radio];
    if (!sw) return null;
    const byId = Object.fromEntries((antennas.list || []).map((a) => [a.id, a]));
    const current = sw.current && byId[sw.current] ? sw.current : null;
    const cur = current ? byId[current] : null;
    const options = (sw.options || []).filter((id) => byId[id]).map((id) => ({
      id, label: byId[id].label, on: id === current, works: !!band && byId[id].bands.includes(band) }));
    const out = {
      radio, current, label: cur ? cur.label : "unknown", unknown: !current, since: sw.since || null,
      auto: !!(current && sw.auto), follows: !!sw.follows,
      note: antennas.note || null, options, band: band || null,
      bandOk: !!(cur && band && cur.bands.includes(band)),
      sole: options.filter((o) => o.works).length === 1 ? options.find((o) => o.works).label : null,
      advice: { state: "none", why: "", confidence: "", note: "", generated: "", kinds: [], differs: 0, notModeled: [] },
    };
    const adv = antennas.advice;
    const a = out.advice;
    if (!adv) { a.why = antennas.advice_error || "no advice file"; return out; }
    a.confidence = adv.confidence || "";
    a.note = adv.confidence_note || "";
    a.generated = adv.generated || "";
    if (!band) { a.state = "no-band"; a.why = "the radio is not on an HF band"; return out; }
    const b = adv.bands?.[band];
    if (!b) { a.state = "band-not-modeled"; a.why = `the model has no ${band}`; return out; }
    a.state = "ok";
    const names = adv.antennas || {};
    // An antenna on this switch with no gain anywhere in the band (the fan on
    // 30 m): the pick there is the only antenna modeled, not a comparison.
    const modeled = new Set();
    for (const kind of KINDS) for (const s of (Array.isArray(b[kind]) ? b[kind] : [])) {
      for (const id of Object.keys(s.gain_dbi || {})) modeled.add(id);
    }
    const hasGains = modeled.size > 0;  // an older file without gain_dbi: no claim either way
    a.notModeled = hasGains ? options.filter((o) => !modeled.has(o.id)).map((o) => o.label) : [];
    for (const kind of KINDS) {
      const row = Array.isArray(b[kind]) ? b[kind] : [];
      const sectors = row.map((s) => {
        const named = s.pick && s.pick !== "either";
        const only = hasGains && Object.keys(s.gain_dbi || {}).length === 1;
        const differs = !!(current && named && !only && s.pick !== current);
        if (differs) a.differs++;
        return { from: s.from, to: s.to, pick: s.pick,
          pickLabel: s.pick === "either" ? "either" : (names[s.pick] || byId[s.pick]?.label || s.pick),
          margin: typeof s.margin_db === "number" ? s.margin_db : null, differs, only };
      });
      a.kinds.push({ kind, desc: adv.path_kinds?.[kind] || "", sectors });
    }
    return out;
  }

  (globalThis.RRUI ??= {}).antennaAdvice = antennaAdvice;
})();
