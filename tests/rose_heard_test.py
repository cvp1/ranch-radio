"""The Rose tab's heard layer (rose_heard.py) and its geometry (grid_geo.py):

  - grid_geo.place: due N, S, E, W of EM12 land in their sectors and rings;
    same square, no grid and AA00 can't be placed
  - add: each report once (polls overlap); a report older than SEEN_KEEP_S,
    from the future, or with a bad call is skipped; without your locator
    nothing is counted, or marked seen
  - a receiver without a locator is counted unplaced
  - cells: count, SNR sum and count (an SNR outside -40..40, or none, counts
    toward the length only), farthest receiver and its call
  - periods: recent hours by hour; hours past HOURS_KEEP fold into their
    day, days past DAYS_KEEP into their month,
    the counts added; months past MONTHS_KEEP go
  - view: the worked layer's shape (bands, modes, periods, rings, cells),
    first-spot time; an absent store is empty, and stays absent

    python3 tests/rose_heard_test.py
"""
import calendar
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import grid_geo as G  # noqa: E402
import rose_heard as H  # noqa: E402

fails = 0


def check(name, got, want):
    global fails
    ok = got == want
    fails += not ok
    print(f"{'ok  ' if ok else 'FAIL'} {name}" + ("" if ok else f"\n     got:  {got!r}\n     want: {want!r}"))


# --- geometry
at = {d: G.place("EM12", g) for d, g in (("N", "EM15"), ("S", "EM10"), ("E", "EM32"), ("W", "DM92"))}
check("place: due N, S, E, W of EM12 by sector", {d: v[0] for d, v in at.items()}, {"N": 0, "S": 8, "E": 4, "W": 12})
check("place: a few hundred km is the regional ring", {d: v[1] for d, v in at.items()}, {"N": 0, "S": 0, "E": 0, "W": 0})
check("place: can't place", [G.place("EM12", "EM12"), G.place("EM12", ""), G.place("", "EM15"), G.place("EM12", "AA00AA")],
      [None, None, None, None])
check("place: a JA from EM12 is long haul", G.place("EM12", "PM95")[1], 3)

# --- the store
NOW = calendar.timegm((2026, 12, 17, 12, 0, 0))
tmp = Path(tempfile.mkdtemp())


def rx(call, grid, t, snr=-10, band="20m", mode="FT8"):
    return {"call": call, "grid": grid, "band": band, "mode": mode, "snr": snr, "t": t}


s = H.HeardStore(str(tmp / "a.db"))
check("an absent store: empty, and still absent", (s.view(NOW)["cells"], s.view(NOW)["spots"], os.path.exists(s.path)), ([], 0, False))
check("no locator: nothing counted", s.add([rx("N9ABC", "EM15", NOW - 60)], "", NOW), 0)
batch = [rx("N9ABC", "EM15", NOW - 60, -12), rx("N9ABD", "EM16", NOW - 120, 4), rx("N9ABE", "EM15", NOW - 180, 99),
         rx("N9ABF", "", NOW - 200), rx("N9ABG", "EM15", NOW - H.SEEN_KEEP_S - 10), rx("N9ABH", "EM15", NOW + 3600),
         rx("bad call!", "EM15", NOW - 60)]
check("add: three placed, one unplaced, the stale, future and bad skipped", s.add(batch, "EM12", NOW), 4)
check("add: the same reports again count nothing", s.add(batch, "EM12", NOW + 600), 0)
check("add: the same receiver, a newer report, counts", s.add([rx("N9ABC", "EM15", NOW - 30, -6)], "EM12", NOW + 600), 1)
v = s.view(NOW + 600)
check("view: spots, unplaced, first, bands, modes, periods, rings",
      (v["spots"], v["unplaced"], v["first"], v["bands"], v["modes"], v["months"], v["rings"]),
      (5, 1, NOW - 60, ["20m"], ["FT8"], ["2026-12-17T11"], list(G.RING_EDGES)))
c = v["cells"][0]
check("one cell north, regional: 4 spots, SNR sum and count (99 left out), the farthest",
      (len(v["cells"]), c[2], c[4], c[5], c[6], c[7], c[9]), (1, 0, 0, 4, -14, 3, "N9ABD"))

# --- periods
s2 = H.HeardStore(str(tmp / "b.db"))
old = NOW - 40 * 86400                       # 7 Nov: past DAYS_KEEP once it's counted
s2.add([rx("N9ABC", "EM15", old - 60)], "EM12", old)
s2.add([rx("N9ABD", "EM15", old - 30, -4)], "EM12", old)
check("before folding: by hour", s2.view(old)["months"], ["2026-11-07T11"])
mid = NOW - 3 * 86400                        # 14 Dec: past HOURS_KEEP, inside DAYS_KEEP
s2.add([rx("N9ABG", "EM15", mid - 60)], "EM12", mid)
s2.add([rx("N9ABE", "EM15", NOW - 60)], "EM12", NOW)
v2 = s2.view(NOW)
check("hours past HOURS_KEEP fold into their day, days past DAYS_KEEP into their month, counts added",
      (v2["months"], [(v2["months"][x[3]], x[5]) for x in v2["cells"]]), (["2026-11", "2026-12-14", "2026-12-17T11"], [("2026-11", 2), ("2026-12-14", 1), ("2026-12-17T11", 1)]))
later = NOW + (H.MONTHS_KEEP + 1) * 31 * 86400
s2.add([rx("N9ABF", "EM15", later - 60)], "EM12", later)
check("months past MONTHS_KEEP go", [p for p in s2.view(later)["months"] if p.startswith("2026")], [])

print(f"\n{'all passed' if not fails else f'{fails} FAILED'}")
sys.exit(1 if fails else 0)
