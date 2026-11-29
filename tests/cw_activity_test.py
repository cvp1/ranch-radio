"""CW activity from the scope (cw_activity.py) against synthetic IC-7300
scope lines (tests/cw_scope_synth.py). Offline; numpy for the synthesis
only (cw_activity is stdlib).

  Found, as keyed CW
  - two CW signals among a carrier, an FT8 tone and a voice signal, on a
    50 kHz span: both, within one scope point of where they are; none of
    the others
  - a signal only 9 above the floor; 35 WPM at 30 lines a second; 12 WPM at
    10 lines a second
  - the dial moving under it (centre mode): one entry, at its own frequency
  - a station keyed again and again: its busy time and spells
  Not found
  - outside the CW end of the band (live, a phone signal at a 250 kHz span
    keyed like CW); band noise alone; a steady carrier; an FT8 tone (on 12.6 s of 15);
    a 2.4 kHz voice signal
  - a signal last keyed longer ago than forget_s: dropped
  Shape
  - keyed ones first; at most max_entries; bad options refused, named;
    a short or empty line is ignored

    python3 tests/cw_activity_test.py
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

import cw_activity as A  # noqa: E402
import cw_scope_synth as Z  # noqa: E402

fails = 0


def check(name, got, want):
    global fails
    ok = got == want
    print(("PASS " if ok else "FAIL ") + name + ("" if ok else f": got {got!r}, want {want!r}"))
    if not ok:
        fails += 1


def go(seconds, signals, center=14_035_000, act=None, **kw):
    a = act or A.Activity()
    for line in Z.lines(seconds, center, signals=signals, **kw):
        a.feed(*line)
    return a.entries()


def cw(text, wpm, hz, level=30, every=None, t0=0.0, seed=1):
    return {"kind": "cw", "key": Z.Key(text, wpm, t0=t0, every=every, seed=seed), "hz": hz, "level": level}


CQ = "CQ CQ DE N9ABC N9ABC K"
POINT = 50_000 / (Z.POINTS - 1)            # one scope point on a 50 kHz span: 105 Hz

band = [
    cw(CQ, 22, 14_030_000, level=35, every=8.0),
    cw("N9ABC DE N0CALL 599 TU", 30, 14_041_200, level=20, every=5.0, seed=2),
    {"kind": "carrier", "hz": 14_020_000, "level": 40},
    {"kind": "ft8", "hz": 14_035_500, "level": 30, "period": 15, "on_s": 12.64},
    {"kind": "ssb", "hz": 14_045_000, "width": 2400, "level": 30},
]
e = go(40, band)
keyed = sorted(x["hz"] for x in e if x["keyed"])
check("busy band: two keyed CW signals", len(keyed), 2)
check("busy band: each within one scope point of where it is",
      len(keyed) == 2 and abs(keyed[0] - 14_030_000) <= POINT and abs(keyed[1] - 14_041_200) <= POINT, True)
check("busy band: nothing else listed (carrier, FT8, voice)", len(e), 2)

for label, sig, kw in (
        ("9 over the floor", cw(CQ, 20, 14_036_000, level=9, every=6), {}),
        ("35 WPM at 30 lines/s", cw(CQ, 35, 14_036_000, every=4), {"fps": 30}),
        ("12 WPM at 10 lines/s", cw(CQ, 12, 14_036_000, every=9), {"fps": 10})):
    e = go(25, [sig], **kw)
    check(f"{label}: found, keyed", [(x["keyed"], abs(x["hz"] - 14_036_000) <= POINT) for x in e], [(True, True)])

e = go(30, [cw(CQ, 22, 14_032_000, every=6)], dial=lambda t: 14_030_000 + 300 * t)
check("dial moving under it: one entry at its own frequency",
      [(x["keyed"], abs(x["hz"] - 14_032_000) <= POINT) for x in e], [(True, True)])

e = go(64, [cw("CQ DE N9ABC K", 25, 14_032_000, every=12.0)])
check("a CQ every 12 s: keyed, busy most of the last minute, in several spells",
      [(x["keyed"], x["busy_s"] >= 20, x["spells"] >= 3) for x in e], [(True, True, True)])

check("band noise alone: nothing", go(30, []), [])
check("a steady carrier: nothing", go(30, [{"kind": "carrier", "hz": 14_036_000, "level": 40}]), [])
check("an FT8 tone: nothing", go(46, [{"kind": "ft8", "hz": 14_036_000, "level": 30, "period": 15, "on_s": 12.64}],
                                span_hz=10_000), [])
check("a voice signal: nothing", go(30, [{"kind": "ssb", "hz": 14_036_000, "width": 2400, "level": 30}]), [])

# The live case (2026-11-29, 40 m, a 250 kHz span: 527 Hz a scope point):
# a phone signal is a few points wide and its syllables key it, so outside
# the CW end of the band nothing is listed; inside, CW is.
wide40 = [cw(CQ, 22, 7_030_000, every=6), {"kind": "ssb", "hz": 7_197_000, "width": 2400, "level": 35}]
e = go(30, wide40, center=7_125_000, span_hz=250_000)
check("250 kHz span on 40 m: the CW at 7.030 listed, the phone at 7.197 not",
      [(x["keyed"], abs(x["hz"] - 7_030_000) <= 527) for x in e], [(True, True)])
# No control here with segments="all": this synthetic phone flickers point
# by point (filtered as noise), where real phone at that span keyed as CW
# live; that run, not a synthetic signal shaped to agree, is the evidence.
e = go(30, wide40, center=7_125_000, span_hz=250_000, act=A.Activity(segments="all"))
check("  segments all: the CW still listed", any(x["keyed"] and abs(x["hz"] - 7_030_000) <= 527 for x in e), True)

act = A.Activity(forget_s=20)
go(40, [cw("CQ DE N9ABC K", 20, 14_036_000)], act=act)
check("keyed once, 35 s ago, forget_s 20: dropped", act.entries(), [])

act = A.Activity(max_entries=3)
many = [cw(CQ, 20 + i, 14_026_000 + 2000 * i, level=20 + 2 * i, every=6, seed=i + 1) for i in range(6)]
e = go(20, many, act=act)
check("at most max_entries, strongest first", ([x["db"] for x in e] == sorted((x["db"] for x in e), reverse=True), len(e)),
      (True, 3))

a = A.Activity()
a.feed(14_000_000, 14_050_000, b"\x10" * 8, 0.0)
a.feed(14_050_000, 14_000_000, b"\x10" * 475, 0.1)
check("a short line, a backwards span: ignored", (a.cells, a.entries()), ({}, []))

for kw, word in (({"res_hz": 1}, "res_hz"), ({"window_s": 0}, "window_s"), ({"duty": (0.9, 0.1)}, "duty"),
                 ({"segments": "ssb"}, "segments")):
    try:
        A.Activity(**kw)
        check(f"refused: {kw}", False, True)
    except ValueError as err:
        check(f"refused, named: {kw}", word in str(err), True)

print(f"\n{'FAILED: ' + str(fails) if fails else 'all passed'}")
sys.exit(1 if fails else 0)
