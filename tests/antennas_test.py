"""The antenna switch (antennas.py, 2026-12-16): which antenna each radio's
mechanical coax switch is on, as the operator says; every flip timestamped;
every JTDX QSO stamped MY_ANTENNA; the model's advice. Fakes only: no radio,
no JTDX, no destination is real, and nothing keys.

  config      refusals name the field (list, ids, labels, bands, radios,
              logsync_radio, advice_file, unknown keys, a radio the host lacks);
              one radio needs no logsync_radio
  render      the example host renders the block into station.json; a bad
              block is refused before anything renders
  state       missing -> unknown, quietly; corrupt, not an object, or naming
              an antenna the switch no longer reaches -> unknown, with a note;
              a set persists (a fresh State reads it back), a re-set is no
              flip; a radio or antenna the block doesn't allow is refused
  flip log    one line per flip (UTC, radio, from, to; "unknown" first);
              past the cap it rotates to .1 and starts again
  stamp       the label when known, the band is the antenna's and the QSO
              started after the flip; nothing (with why) when unknown, off
              band, switched mid-QSO, or no logsync_radio with several radios
  by_band     refusals name the field; a settled band change assumes the
              band's antenna, timed at the change and marked auto; a band only
              passed through, a restart, a repeat and a band with no rule move
              nothing; a set by hand stands until the next band change
  rigs        a QSO whose MY_RIG is another radio's never gets this one's antenna
  (logsync's record() stamping, and what each destination is handed, is
  logsync_test's: importing logsync here would tie this test to every
  logsync file, tests/affected_test.py)
  station     antenna_set is operator-only (a read-only page is refused and
              nothing changes); a good set reaches every page; a bad one is
              a notice; hello carries the view; no block -> no key, no stamp
              callback; a broken block -> the station still starts
  advice      the fixture loads (12 sectors per kind); missing, unreadable,
              oversize or misshapen -> None with a reason, never a raise
  patterns    the compass's block loads beside the advice; deep nulls clamp;
              each misshapen field costs the compass (its why said), never the
              advice; the view leaves them off the socket and says compass;
              compass() hands the page patterns, antennas and the switch, or why
              (the routes and the page: tests/compass_page_test.py)

    python3 tests/antennas_test.py
"""
import os as _os
_os.environ["RANCH_RADIO_OFFLINE"] = "1"      # no test reaches the internet (logsync_refdata)
for _k in ("CC_OBS_TOKENS_FILE",):
    _os.environ.pop(_k, None)

import asyncio
import datetime as dt
import json
import os
import sys
import tempfile
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

HOME = Path(tempfile.mkdtemp(prefix="antennas-test-home-"))
os.environ["HOME"] = str(HOME)                 # every ~ below is this scratch home, never the real one

import antennas as A  # noqa: E402
import testkit  # noqa: E402

FIX = ROOT / "tests/fixtures/antenna-advice.json"
fails = 0


def check(name, got, want):
    global fails
    ok = got == want
    fails += not ok
    print(f"{'ok  ' if ok else 'FAIL'} {name}" + ("" if ok else f"\n     got:  {got!r}\n     want: {want!r}"), flush=True)


def refuses(block, radio_ids=None):
    try:
        A.Config(block, radio_ids)
    except ValueError as e:
        return str(e)
    return None


LIST = [{"id": "efhw", "label": "80 m EFHW", "bands": ["80m", "40m", "30m", "20m", "17m", "15m", "12m", "10m"]},
        {"id": "fan", "label": "40/20 m fan dipole", "bands": ["40m", "20m"]}]


def block(**kw):
    b = {"list": json.loads(json.dumps(LIST)), "radios": {"r1": ["efhw", "fan"]}}
    b.update(kw)
    return b


# ================================================================ config

c = A.Config(block(advice_file=str(FIX)), {"r1"})
check("a good block: two antennas, one radio", ([a["id"] for a in c.list], c.radios), (["efhw", "fan"], {"r1": ["efhw", "fan"]}))
check("  one radio: it is the logsync radio", c.logsync_radio, "r1")
check("  advice_file kept absolute", c.advice_file, str(FIX))
check("~ in advice_file expands", A.Config(block(advice_file="~/x.json")).advice_file, str(HOME / "x.json"))
for name, b, want in [
    ("not an object", [], "antennas must be an object"),
    ("unknown key", block(extra=1), "antennas: unknown key(s) extra"),
    ("no list", {"radios": {"r1": ["efhw"]}}, "antennas.list"),
    ("an id with a space", block(list=[{"id": "my ant", "label": "x", "bands": ["20m"]}]), "antennas.list[0].id"),
    ("a duplicate id", block(list=[LIST[0], LIST[0]]), "antennas.list[1].id"),
    ("a label with a newline", block(list=[{"id": "a", "label": "x\ny", "bands": ["20m"]}]), "antennas.list[0].label"),
    ("a non-ASCII label", block(list=[{"id": "a", "label": "80 m Ω", "bands": ["20m"]}]), "antennas.list[0].label"),
    ("a band that isn't one", block(list=[{"id": "a", "label": "x", "bands": ["20M"]}]), "antennas.list[0].bands"),
    ("an unknown antenna key", block(list=[{"id": "a", "label": "x", "bands": ["20m"], "gain": 2}]), "antennas.list[0]: unknown"),
    ("no radios", block(radios={}), "antennas.radios"),
    ("a radio naming an antenna not listed", block(radios={"r1": ["efhw", "yagi"]}), "antennas.radios.r1: ['yagi']"),
    ("logsync_radio not a switch radio", block(logsync_radio="r9"), "antennas.logsync_radio"),
    ("by_band for a radio with no switch", block(by_band={"r9": {"*": "efhw"}}), "antennas.by_band.r9"),
    ("by_band on a band that isn't one", block(by_band={"r1": {"20M": "fan"}}), "antennas.by_band.r1.20M"),
    ("by_band naming an antenna the switch lacks", block(by_band={"r1": {"20m": "yagi"}}), "antennas.by_band.r1.20m"),
    ("by_band naming an antenna off its bands", block(by_band={"r1": {"30m": "fan"}}), "antennas.by_band.r1.30m"),
    ("rigs that isn't text", block(rigs={"r1": 7}), "antennas.rigs"),
    ("two rigs with one name", block(rigs={"r1": "X", "r2": "x"}), "antennas.rigs: two"),
    ("a relative advice_file", block(advice_file="out/a.json"), "antennas.advice_file"),
]:
    why = refuses(b)
    check(f"refused: {name} (names {want!r})", bool(why) and why.startswith(want), True)
check("refused: a radio this host file doesn't have", (refuses(block(), {"g90"}) or "").startswith("antennas.radios.r1: no radio"), True)
two = A.Config(block(radios={"r1": ["efhw"], "r2": ["fan"]}))
check("two radios, no logsync_radio: none (nothing is stamped)", two.logsync_radio, None)

# ================================================================ render

from ranch_radio import render  # noqa: E402

h = render.load(ROOT / "examples/hosts/mac-shack.json")
sj = render.station_json(h)
check("render: the example's block reaches station.json", sj.get("antennas", {}).get("logsync_radio"), "ic7300")
check("render: a host without the block has no key", "antennas" in render.station_json(render.load(ROOT / "examples/hosts/linux-station.json")), False)
bad = dict(h, antennas=block(radios={"g90": ["efhw"]}))
try:
    render.validate(bad)
    why = None
except render.HostError as e:
    why = str(e)
check("render: a switch on a radio this host lacks is refused, naming it", "antennas.radios.g90" in (why or ""), True)

# ================================================================ state

sd = HOME / "state1"
st = A.State(c, sd)
check("no state file: unknown, and no note", (st.current("r1"), st.note), ((None, None), None))
check("  the view says unknown", st.view()["r1"]["current"], None)
os.makedirs(sd, exist_ok=True)
(sd / A.STATE_FILE).write_text("{not json")
st = A.State(c, sd)
check("corrupt state: unknown, with a note", (st.current("r1")[0], "unreadable" in (st.note or "")), (None, True))
(sd / A.STATE_FILE).write_text("[1, 2]")
st = A.State(c, sd)
check("state not an object: unknown, with a note", (st.current("r1")[0], bool(st.note)), (None, True))
(sd / A.STATE_FILE).write_text(json.dumps({"r1": {"antenna": "yagi", "since": 1.0}}))
st = A.State(c, sd)
check("state naming an antenna the switch doesn't reach: unknown, said", (st.current("r1")[0], "yagi" in (st.note or "")), (None, True))
(sd / A.STATE_FILE).write_text(json.dumps({"r1": {"antenna": "fan", "since": "yesterday"}}))
check("state with a bad since: unknown", A.State(c, sd).current("r1")[0], None)

clock = [1_800_000_000.0]
sd = HOME / "state2"
st = A.State(c, sd, clock=lambda: clock[0])
check("set: from unknown to the fan", st.set("r1", "fan"), (None, "fan"))
check("  persists: a fresh State reads it back", A.State(c, sd).current("r1"), ("fan", clock[0]))
check("  the view has since in UTC", st.view()["r1"]["since"], "2027-01-15T08:00:00Z")
check("  the note is cleared", st.note, None)
clock[0] += 60
check("set to the one already on: no flip", st.set("r1", "fan"), ("fan", "fan"))
st.set("r1", "efhw")
lines = (sd / A.FLIP_LOG).read_text().splitlines()
check("flip log: one line per flip, unknown first", [ln.split("\t")[1:] for ln in lines],
      [["r1", "unknown", "fan"], ["r1", "fan", "efhw"]])
check("  stamped in UTC", lines[1].split("\t")[0], "2027-01-15T08:01:00Z")
for bad_radio, bad_ant in (("r9", "fan"), ("r1", "yagi")):
    try:
        st.set(bad_radio, bad_ant)
        why = None
    except ValueError as e:
        why = str(e)
    check(f"set refused: {bad_radio}/{bad_ant}", bool(why), True)
check("  nothing changed", A.State(c, sd).current("r1")[0], "efhw")

sd = HOME / "state3"
st = A.State(c, sd, clock=lambda: clock[0], cap=5)
for i in range(12):
    clock[0] += 1
    st.set("r1", "fan" if i % 2 == 0 else "efhw")
cur, old = (sd / A.FLIP_LOG).read_text().splitlines(), (sd / (A.FLIP_LOG + ".1")).read_text().splitlines()
check("flip log cap: rotated, the live log under the cap", (len(cur), len(old)), (2, 5))
check("  one old generation kept, no .2", (sd / (A.FLIP_LOG + ".2")).exists(), False)
st2 = A.State(c, sd, clock=lambda: clock[0], cap=5)
st2.set("r1", "efhw" if st2.current("r1")[0] == "fan" else "fan")
check("  a fresh State counts the existing lines", len((sd / A.FLIP_LOG).read_text().splitlines()), 3)

# ================================================================ stamp

clock[0] = 1_800_000_000.0
sd = HOME / "state4"
st = A.State(c, sd, clock=lambda: clock[0])


def qso(t, band="40m"):
    return {"CALL": "N9ABC", "QSO_DATE": t.strftime("%Y%m%d"), "TIME_ON": t.strftime("%H%M%S"), "BAND": band}


T_AFTER = dt.datetime.fromtimestamp(clock[0] + 120, dt.timezone.utc)
T_BEFORE = dt.datetime.fromtimestamp(clock[0] - 120, dt.timezone.utc)
check("stamp: unknown -> nothing, said", A.stamp(c, st, qso(T_AFTER), "40m"), (None, "the r1's antenna is unknown"))
st.set("r1", "fan")
check("stamp: the fan on 40 m -> its label", A.stamp(c, st, qso(T_AFTER), "40m"), ("40/20 m fan dipole", None))
check("stamp: recorded on the fan, on 30 m (only the EFHW's) -> the EFHW", A.stamp(c, st, qso(T_AFTER, "30m"), "30m"), ("80 m EFHW", None))
check("  the same when the record changed after the QSO started", A.stamp(c, st, qso(T_BEFORE, "30m"), "30m"), ("80 m EFHW", None))
check("  the record is left alone: 40 m is the fan's again",
      (st.current("r1")[0], A.stamp(c, st, qso(T_AFTER), "40m")[0]), ("fan", "40/20 m fan dipole"))
trio = A.Config(block(list=LIST + [{"id": "vert", "label": "Vertical", "bands": ["30m"]}], radios={"r1": ["efhw", "fan", "vert"]}))
st3 = A.State(trio, HOME / "state-trio", clock=lambda: clock[0])
st3.set("r1", "fan")
label, why = A.stamp(trio, st3, qso(T_AFTER, "30m"), "30m")
check("stamp: a band two other antennas list -> nothing", (label, "30m is not one of fan's bands" in why), (None, True))
label, why = A.stamp(trio, st3, qso(T_AFTER, "6m"), "6m")
check("stamp: a band no antenna lists -> nothing", (label, "6m is not one of fan's bands" in why), (None, True))
label, why = A.stamp(c, st, qso(T_BEFORE), "40m")
check("stamp: switched after the QSO started -> nothing", (label, "after the QSO started" in why), (None, True))
check("stamp: no time -> nothing", A.stamp(c, st, {"CALL": "N9ABC"}, "40m")[0], None)
check("stamp: no band -> nothing", A.stamp(c, st, qso(T_AFTER), "")[0], None)
st2 = A.State(two, HOME / "state5")
check("stamp: several radios and no logsync_radio -> nothing", A.stamp(two, st2, qso(T_AFTER), "40m")[0], None)
check("stamp: a QSO's own radio wins over logsync_radio", A.stamp(two, st2, qso(T_AFTER), "40m", radio="r2"),
      (None, "the r2's antenna is unknown"))

# ================================================================ by_band and rigs

bb = A.Config(block(by_band={"r1": {"20m": "fan", "*": "efhw"}}, rigs={"x6": "OpenX6X00"}), {"r1", "x6"})
check("usual: the band's own, else *", [bb.usual("r1", b) for b in ("20m", "17m", "40m")], ["fan", "efhw", "efhw"])
check("  * never names an antenna off its bands", bb.usual("r1", "160m"), None)
check("  no rule, nothing", c.usual("r1", "20m"), None)
check("refused: rigs naming a radio this host lacks", (refuses(block(rigs={"x6": "Z"}), {"r1"}) or "").startswith("antennas.rigs.x6"), True)
sd = HOME / "state6"
now = [1_800_000_000.0]
st = A.State(bb, sd, clock=lambda: now[0])
st.set("r1", "efhw")
fo = A.Follow(bb, st, clock=lambda: now[0], settle=5)


def settle(band, wait=6):
    began = fo.see("r1", band)
    now[0] += wait
    return began, fo.due("r1")


check("follow: the first band seen is no change", settle("20m"), (False, None))
check("  the operator's antenna stands", st.current("r1")[0], "efhw")
check("follow: 17 m, already on its antenna: no flip", settle("17m"), (True, None))
t0 = now[0]
check("follow: back to 20 m assumes the fan", settle("20m"), (True, ("efhw", "fan", "20m")))
check("  timed at the band change, marked auto", (st.current("r1"), st.view()["r1"]["auto"]), (("fan", t0), True))
check("  a fresh State keeps the mark", A.State(bb, sd).view()["r1"]["auto"], True)
check("  the flip log says auto, a hand flip doesn't", [len(x.split("\t")) for x in (sd / A.FLIP_LOG).read_text().splitlines()], [4, 5])
label, _ = A.stamp(bb, st, {**qso(dt.datetime.fromtimestamp(t0 + 1, dt.timezone.utc), "20m")}, "20m")
check("  a QSO begun a second later is stamped", label, "40/20 m fan dipole")
fo.see("r1", "17m")
now[0] += 2
check("follow: a band only passed through moves nothing", (fo.due("r1"), fo.see("r1", "20m"), fo.due("r1")), (None, False, None))
now[0] += 10
check("  not later either", (fo.due("r1"), st.current("r1")[0]), (None, "fan"))
st.set("r1", "efhw")
fo.by_hand("r1")
check("by hand on 20 m: the EFHW stands while on the band", (settle("20m"), st.current("r1")[0], st.view()["r1"]["auto"]), ((False, None), "efhw", False))
settle("40m")
check("  the next change back to 20 m follows the band again", settle("20m")[1], ("efhw", "fan", "20m"))
fo.see("r1", "17m")
now[0] += 1
fo.by_hand("r1")
now[0] += 10
check("by hand during a band change: theirs wins", (fo.due("r1"), st.current("r1")[0]), (None, "fan"))
check("follow: off the HF bands, or a radio with no rule: nothing", (fo.see("r1", ""), fo.see("r9", "20m")), (False, False))
check("rigs: a QSO made on a radio with no switch gets no antenna",
      A.stamp(bb, st, {**qso(dt.datetime.fromtimestamp(now[0] + 9, dt.timezone.utc), "20m"), "MY_RIG": "openx6x00"}, "20m"),
      (None, "it was on the x6, which has no antenna switch here"))
check("  one with any other MY_RIG is still the logsync radio's",
      A.stamp(bb, st, {**qso(dt.datetime.fromtimestamp(now[0] + 9, dt.timezone.utc), "20m"), "MY_RIG": "NET rigctl"}, "20m")[0], "40/20 m fan dipole")

# ================================================================ advice

adv, why = A.load_advice(str(FIX))
check("advice: the fixture loads", (why, sorted(adv["bands"])), (None, ["20m", "30m", "40m"]))
check("  12 sectors per kind", [len(adv["bands"]["40m"][k]) for k in A.PATH_KINDS], [12, 12])
check("  a sector", adv["bands"]["40m"]["dx"][3], {"from": 90, "to": 120, "pick": "fan", "margin_db": 2.9,
                                                    "gain_dbi": adv["bands"]["40m"]["dx"][3]["gain_dbi"]})
check("  one antenna modeled: margin None", adv["bands"]["30m"]["dx"][0]["margin_db"], None)
check("  the confidence note", "not yet confirmed on air" in adv["confidence_note"], True)
check("advice: missing", A.load_advice(str(HOME / "nope.json")), (None, "the advice file is not there"))
(HOME / "bad.json").write_text("{")
check("advice: unreadable", A.load_advice(str(HOME / "bad.json"))[1], "the advice file can't be read (JSONDecodeError)")
raw = json.loads(FIX.read_text())
raw["bands"]["40m"]["dx"] = raw["bands"]["40m"]["dx"][:11]
(HOME / "short.json").write_text(json.dumps(raw))
check("advice: 11 sectors is misshapen", "12 sectors" in (A.load_advice(str(HOME / "short.json"))[1] or ""), True)
(HOME / "big.json").write_text(" " * (A.ADVICE_MAX_BYTES + 1))
check("advice: oversize not read", "not read" in (A.load_advice(str(HOME / "big.json"))[1] or ""), True)
check("advice: no path", A.load_advice(None)[0], None)
v = A.view(c, st, A.Advice(str(FIX)))
check("view: list, radios, advice", (len(v["list"]), v["radios"]["r1"]["current"], v["advice_error"]), (2, "fan", None))
v = A.view(c, st, A.Advice(str(HOME / "nope.json")))
check("view: a missing file says so, the rest stands", (v["advice"], v["advice_error"], v["radios"]["r1"]["current"]),
      (None, "the advice file is not there", "fan"))

# ================================================================ the compass's patterns

def patterns(**over):
    """A small patterns block: every 10 degrees, two elevations, 20 m and 40 m."""
    row = lambda g: [g] * 36  # noqa: E731
    p = {"step_deg": 10, "elevations_deg": [10, 60],
         "bands": {"20m": {"efhw": {"10": row(1.5), "60": row(-3.0)}, "fan": {"10": row(-2.0), "60": row(4.0)}},
                   "40m": {"efhw": {"10": row(0.5), "60": row(-9.0)}, "fan": {"10": row(-1.0), "60": row(6.0)}}},
         "places": [{"name": "Slovenia", "bearing_deg": 35, "km": 9721}, {"name": "Japan", "bearing_deg": 310, "km": 9900}],
         "feed": {"fan": "150 ft LMR-400"}, "note": "Pattern gain; feed loss not subtracted."}
    p.update(over)
    return p


def with_patterns(name, p):
    raw = json.loads(FIX.read_text())
    raw["patterns"] = p
    (HOME / name).write_text(json.dumps(raw))
    return str(HOME / name)


adv, why = A.load_advice(with_patterns("pat.json", patterns()))
check("patterns: load beside the advice", (why, adv["patterns_error"], sorted(adv["patterns"]["bands"]),
                                           len(adv["patterns"]["bands"]["20m"]["fan"]["60"])),
      (None, None, ["20m", "40m"], 36))
check("  places and feed kept", ([p["name"] for p in adv["patterns"]["places"]], adv["patterns"]["feed"]),
      (["Slovenia", "Japan"], {"fan": "150 ft LMR-400"}))
deep = patterns()
deep["bands"]["20m"]["efhw"]["10"] = [-250.0] + [1.0] * 35
check("patterns: a gain past -99 dBi is clamped, not refused",
      A.load_advice(with_patterns("deep.json", deep))[0]["patterns"]["bands"]["20m"]["efhw"]["10"][0], -99.0)
for label, p, want in (
        ("a step that doesn't divide 360", patterns(step_deg=7), "step_deg"),
        ("a short row", patterns(bands={"20m": {"efhw": {"10": [1.0] * 35, "60": [1.0] * 36}}}), "36 numbers"),
        ("an elevation missing", patterns(bands={"20m": {"efhw": {"10": [1.0] * 36}}}), "one list per elevation"),
        ("a non-number gain", patterns(bands={"20m": {"efhw": {"10": ["x"] * 36, "60": [1.0] * 36}}}), "36 numbers"),
        ("an elevation past 90", patterns(elevations_deg=[10, 95]), "elevations_deg"),
        ("a bad antenna id", patterns(bands={"20m": {"EFHW!": {"10": [1.0] * 36, "60": [1.0] * 36}}}), "antenna id"),
        ("a place with no bearing", patterns(places=[{"name": "X"}]), "places[0]"),
        ("not an object", "nope", "not an object")):
    a, why = A.load_advice(with_patterns("badpat.json", p))
    check(f"patterns: {label} -> no compass, the advice stands",
          (why, a["patterns"], want in (a["patterns_error"] or ""), len(a["bands"])), (None, None, True, 3))
check("patterns: none in the file -> None, no error", (A.load_advice(str(FIX))[0]["patterns"],
                                                       A.load_advice(str(FIX))[0]["patterns_error"]), (None, None))
pat_adv = A.Advice(with_patterns("pat.json", patterns()))
v = A.view(c, st, pat_adv)
check("view: the patterns stay off the socket, compass says there is one",
      ("patterns" in v["advice"], "patterns_error" in v["advice"], v["compass"], len(v["advice"]["bands"])), (False, False, True, 3))
check("view: no patterns -> compass False", A.view(c, st, A.Advice(str(FIX)))["compass"], False)
d, why = A.compass(c, st, pat_adv)
check("compass(): patterns, antennas, what the switch is on",
      (why, sorted(d["patterns"]["bands"]), [a["id"] for a in d["list"]], d["radios"]["r1"]["current"], d["names"]["fan"]),
      (None, ["20m", "40m"], ["efhw", "fan"], "fan", "40/20 m fan dipole"))
check("compass(): no patterns -> why", A.compass(c, st, A.Advice(str(FIX))),
      (None, "the advice file has no patterns (re-export it from the model)"))
check("compass(): misshapen patterns -> their why",
      "not in the expected shape" in (A.compass(c, st, A.Advice(with_patterns("badpat2.json", patterns(step_deg=7))))[1] or ""), True)
check("compass(): no file -> its why", A.compass(c, st, A.Advice(str(HOME / "nope.json"))),
      (None, "the advice file is not there"))

# ---------------------------------------------------------------- the measured layer (heard_file)


def heard_raw(**over):
    pt = {"g": "IO91", "b": 35.2, "km": 8612, "spotted": 3, "heard": 9, "worked": 1, "snr": -7}
    h = {"version": 1, "generated": "2026-12-21T19:30:00Z", "since": "2026-12-17T02:59:33Z", "note": "n",
         "bands": {"20m": {"loop": {"counts": {"spotted": 3, "heard": 9, "worked": 1},
                                    "squares": {"spotted": 1, "heard": 1, "worked": 1},
                                    "hours": {"spotted": 2, "heard": 3}, "points": [pt]}},
                   "2m": {"loop": {"counts": {}, "points": []}}}}       # not HF: dropped, not refused
    h.update(over)
    return h


def heard_file(name, raw):
    (HOME / name).write_text(raw if isinstance(raw, str) else json.dumps(raw))
    return str(HOME / name)


check("heard_file kept absolute, ~ expanded", (A.Config(block(heard_file="~/h.json")).heard_file, c.heard_file),
      (str(HOME / "h.json"), None))
check("a relative heard_file is refused", "antennas.heard_file" in (refuses(block(heard_file="out/h.json")) or ""), True)
hd, why = A.load_heard(heard_file("h.json", heard_raw()))
check("heard: loads; only HF bands; a point kept whole",
      (why, sorted(hd["bands"]), hd["bands"]["20m"]["loop"]["points"][0], hd["bands"]["20m"]["loop"]["hours"]),
      (None, ["20m"], {"g": "IO91", "b": 35.2, "km": 8612, "spotted": 3, "heard": 9, "worked": 1, "snr": -7},
       {"spotted": 2, "heard": 3}))
many = heard_raw()
many["bands"]["20m"]["loop"]["points"] = [dict(many["bands"]["20m"]["loop"]["points"][0]) for _ in range(A.HEARD_POINTS_MAX + 50)]
check("heard: points past the cap dropped (busiest first in the file)",
      len(A.load_heard(heard_file("many.json", many))[0]["bands"]["20m"]["loop"]["points"]), A.HEARD_POINTS_MAX)
for label, mut, want in (
        ("a 6-character grid", lambda h: h["bands"]["20m"]["loop"]["points"][0].update(g="IO91wm"), "points[0]"),
        ("a bearing past 360", lambda h: h["bands"]["20m"]["loop"]["points"][0].update(b=400), "points[0]"),
        ("a negative count", lambda h: h["bands"]["20m"]["loop"]["points"][0].update(spotted=-1), "points[0]"),
        ("a bad antenna id", lambda h: h["bands"]["20m"].update({"LOOP!": {"points": []}}), "antenna id"),
        ("the wrong version", lambda h: h.update(version=2), "version")):
    h = heard_raw(); mut(h)
    d0, why = A.load_heard(heard_file("bad.json", h))
    check(f"heard: {label} -> refused with why", (d0, want in (why or "")), (None, True))
check("heard: not JSON -> why", A.load_heard(heard_file("nj.json", "{nope")), (None, "the heard file can't be read (JSONDecodeError)"))
check("heard: no file -> why", A.load_heard(str(HOME / "nope.json")), (None, "the heard file is not there"))
# the test results riding in the heard file (trial)
def trial_raw(**over):
    r = {"n": 9, "typical": 2000, "far": 8000, "max": 12000}
    band = {"range": {"loop": {"spotted": {**r, "hours": 3, "sectors": [r] + [None] * 11, "days": [{"day": "2026-12-28", **r}]}, "heard": None}},
            "tests": [], "history": [], "correction": None}
    return heard_raw(trial={"version": 1, "generated": "g", "note": "n", "bands": {"20m": {**band, **over}, "2m": {}}})


hd, why = A.load_heard(heard_file("t.json", trial_raw()))
check("trial: loads; only HF bands; a sector without data is None",
      (why, hd["trial_error"], list(hd["trial"]["bands"]), hd["trial"]["bands"]["20m"]["range"]["loop"]["spotted"]["sectors"][:2]),
      (None, None, ["20m"], [{"n": 9, "typical": 2000, "far": 8000, "max": 12000}, None]))
check("trial: absent -> None, no error", [A.load_heard(heard_file("nt.json", heard_raw()))[0][k] for k in ("trial", "trial_error")], [None, None])
for label, over in (("a day that is no date", {"history": [{"day": "<i>", "n": 1, "model": 1, "corrected": 1}]}),
                    ("a number that is text", {"history": [{"day": "2026-12-28", "n": 1, "model": "6", "corrected": 1}]}),
                    ("too few sectors", {"correction": {"loop": []}}), ("tests missing", {"tests": None})):
    hd, why = A.load_heard(heard_file("tb.json", trial_raw(**over)))
    check(f"trial: {label} -> only the trial is lost, with why", (why, hd["trial"], bool(hd["trial_error"]), list(hd["bands"])), (None, None, True, ["20m"]))
hw = A.Heard(heard_file("live.json", heard_raw()))
d, why = A.compass(c, st, pat_adv, hw)
check("compass(): the heard layer rides along", (why, d["heard_error"], d["heard"]["since"]), (None, None, "2026-12-17T02:59:33Z"))
heard_file("live.json", "{broken")
os.utime(HOME / "live.json", (1, 1))                   # a different mtime even within one clock tick
d, why = A.compass(c, st, pat_adv, hw)
check("compass(): a broken heard file (re-read on change) costs only the layer",
      (why, d["heard"], "can't be read" in d["heard_error"], bool(d["patterns"])), (None, None, True, True))
check("compass(): no heard_file -> heard None and why",
      (A.compass(c, st, pat_adv)[0]["heard"], A.compass(c, st, pat_adv)[0]["heard_error"]),
      (None, "no heard_file in the antennas block"))

# ================================================================ station: the command, operator-only

import station as S  # noqa: E402

ARGS = types.SimpleNamespace(token=None, rigctl_port=0)
RADIO = {"id": "r1", "name": "R1", "web": testkit.free_port(), "device": "/dev/null"}


class WS:
    def __init__(self, role="operator"):
        self.rr_role, self.closed, self.sent = role, False, []

    async def send_str(self, s):
        self.sent.append(json.loads(s))


async def station_case():
    out = {}
    stn = S.Station({"radios": [RADIO], "antennas": block(advice_file=str(FIX))}, ARGS)
    op, ro = WS(), WS("readonly")
    stn.clients |= {op, ro}
    v = stn.antennas_view()
    out["hello view"] = (v["radios"]["r1"]["current"], v["advice"] is not None)
    out["compass without patterns"] = stn.compass_data()
    with_p = S.Station({"radios": [RADIO], "antennas": block(advice_file=with_patterns("pat.json", patterns()))}, ARGS)
    d, why = with_p.compass_data()
    out["compass with patterns"] = (why, sorted(d["patterns"]["bands"]), with_p.antennas_view()["compass"])
    out["compass, no block"] = S.Station({"radios": [RADIO]}, ARGS).compass_data()
    await stn._command(ro, {"t": "antenna_set", "radio": "r1", "antenna": "fan"})
    await asyncio.sleep(0.05)
    out["read-only refused"] = (stn.antennas.state.current("r1")[0], [m.get("msg") for m in ro.sent if m["t"] == "notice"])
    out["read-only: not in READONLY_OK"] = "antenna_set" in S.Station.READONLY_OK
    await stn._command(op, {"t": "antenna_set", "radio": "r1", "antenna": "fan"})
    await asyncio.sleep(0.05)
    out["operator set"] = stn.antennas.state.current("r1")[0]
    out["every page heard"] = [[m["antennas"]["radios"]["r1"]["current"] for m in w.sent if m["t"] == "antennas"] for w in (op, ro)]
    op.sent.clear()
    await stn._command(op, {"t": "antenna_set", "radio": "r1", "antenna": "yagi"})
    await asyncio.sleep(0.05)
    out["bad antenna"] = (stn.antennas.state.current("r1")[0], [m["level"] for m in op.sent if m["t"] == "notice"])
    st2, _ = stn.antenna_stamp(qso(dt.datetime.now(dt.timezone.utc) + dt.timedelta(seconds=5)), "40m")
    out["stamp callback"] = st2
    # by_band through the station's own watch: a radio's word in, every page told.
    fs = S.Station({"radios": [RADIO], "antennas": block(by_band={"r1": {"20m": "fan", "*": "efhw"}})}, ARGS)
    page = WS()
    fs.clients |= {page}
    fs.antennas.follow.settle = 0.05
    fs.antennas.state.set("r1", "efhw")
    w = fs.watches["r1"]
    w._take_rig({"connected": True, "freq": 7074000})
    w._take_rig({"freq": 14074000})
    await asyncio.sleep(0.3)
    out["follow: 40 to 20 m"] = (fs.antennas.state.current("r1")[0], [m["antennas"]["radios"]["r1"]["auto"] for m in page.sent if m["t"] == "antennas"])
    w._take_rig({"connected": False})
    w._take_rig({"freq": 7074000})
    await asyncio.sleep(0.3)
    out["follow: a disconnected radio moves nothing"] = fs.antennas.state.current("r1")[0]
    # Two radios a log can't tell apart: the one that keyed during the QSO.
    R2 = {**RADIO, "id": "r2", "name": "R2", "web": RADIO["web"] + 1}
    two = S.Station({"radios": [RADIO, R2], "antennas": block(radios={"r1": ["efhw", "fan"], "r2": ["efhw", "fan"]}, logsync_radio="r1")}, ARGS)
    two.antennas.state.set("r1", "efhw")
    two.antennas.state.set("r2", "fan")
    q = qso(dt.datetime.now(dt.timezone.utc) + dt.timedelta(seconds=1))
    late = lambda: two.watches["r2"].__setattr__("keyed_at", two.watches["r2"].keyed_at + 5)
    out["alike: neither keyed"] = two.antenna_stamp(q, "40m")
    two.watches["r2"]._take_rig({"connected": True, "tx": False})
    out["alike: receiving is not keyed"] = two.watches["r2"].keyed_at
    two.watches["r2"]._take_rig({"tx": True})
    out["alike: keyed before it only"] = two.antenna_stamp(q, "40m")[0]
    late()
    out["alike: r2 keyed"] = two.antenna_stamp(q, "40m")
    two.watches["r1"].keyed_at = two.watches["r2"].keyed_at
    out["alike: both keyed"] = two.antenna_stamp(q, "40m")
    named = S.Station({"radios": [RADIO, R2], "antennas": block(radios={"r1": ["efhw", "fan"], "r2": ["efhw", "fan"]}, logsync_radio="r1", rigs={"r2": "OTHER"})}, ARGS)
    named.antennas.state.set("r1", "efhw")
    named.antennas.state.set("r2", "fan")
    out["one unnamed: as before"] = (named.antenna_stamp(q, "40m")[0], named.antenna_stamp({**q, "MY_RIG": "OTHER"}, "40m")[0])
    # Wired into logsync only with a block.
    seen = {}

    class FakeLS:
        def __init__(self, block, **kw):
            seen["kw"] = sorted(kw)
    real = S._logsync_module
    S._logsync_module = lambda: types.SimpleNamespace(LogSync=FakeLS, scrub=lambda s, cap=200: s)
    try:
        stn.make_logsync({})
        out["logsync gets the stamp"] = "antenna" in seen["kw"]
        bare = S.Station({"radios": [RADIO]}, ARGS)
        bare.make_logsync({})
        out["no block: no stamp kwarg"] = "antenna" in seen["kw"]
        out["no block: hello has None"] = bare.antennas_view()
        broken = S.Station({"radios": [RADIO], "antennas": {"list": []}}, ARGS)
        out["broken block: station up, error said"] = (broken.antennas, "antennas.list" in broken.antennas_view()["error"])
        w = WS()
        await bare._command(w, {"t": "antenna_set", "radio": "r1", "antenna": "fan"})
        await asyncio.sleep(0.05)
        out["no block: set is a notice"] = [m["level"] for m in w.sent if m["t"] == "notice"]
    finally:
        S._logsync_module = real
    return out


r = asyncio.run(station_case())
check("station: hello view (unknown at first, advice loaded)", r["hello view"], (None, True))
check("station: compass_data without patterns says why", r["compass without patterns"],
      (None, "the advice file has no patterns (re-export it from the model)"))
check("station: compass_data with patterns", r["compass with patterns"], (None, ["20m", "40m"], True))
check("station: compass_data with no block", r["compass, no block"], (None, "no antennas block on this station"))
check("station: a read-only page is refused, nothing changes", r["read-only refused"], (None, ["Read-only: unlock to operate."]))
check("station: antenna_set is not in READONLY_OK", r["read-only: not in READONLY_OK"], False)
check("station: the operator's set lands", r["operator set"], "fan")
check("station: every page hears it", r["every page heard"], [["fan"], ["fan"]])
check("station: an antenna the switch doesn't reach is a warning, nothing changes", r["bad antenna"], ("fan", ["warn"]))
check("station: the stamp callback answers", r["stamp callback"], "40/20 m fan dipole")
check("station: 40 to 20 m assumes the fan, and every page hears auto", r["follow: 40 to 20 m"], ("fan", [True]))
check("station: a disconnected radio moves nothing", r["follow: a disconnected radio moves nothing"], "fan")
check("alike: neither radio keyed: unstamped, and says why", r["alike: neither keyed"], (None, "it could be on r1 or r2: neither seen keyed during it"))
check("alike: a receiving radio isn't keyed", r["alike: receiving is not keyed"], None)
check("alike: keyed only before the QSO doesn't count", r["alike: keyed before it only"], None)
check("alike: the radio that keyed during it, not logsync_radio", r["alike: r2 keyed"], ("40/20 m fan dipole", None))
check("alike: both keyed: unstamped", r["alike: both keyed"], (None, "it could be on r1 or r2: both seen keyed during it"))
check("one radio unnamed in rigs: stamped as before", r["one unnamed: as before"], ("80 m EFHW", "40/20 m fan dipole"))
check("station: logsync gets the stamp with a block", r["logsync gets the stamp"], True)
check("station: no block, no stamp kwarg", r["no block: no stamp kwarg"], False)
check("station: no block, hello has None", r["no block: hello has None"], None)
check("station: a broken block keeps the station up and says why", r["broken block: station up, error said"], (None, True))
check("station: no block, antenna_set is a notice", r["no block: set is a notice"], ["warn"])
check("the real home was never touched", str(Path("~").expanduser()), str(HOME))

print("\nPASS" if not fails else f"\n{fails} FAILED")
sys.exit(1 if fails else 0)
