"""The Rose tab's index (logsync_rose.py):

  - sector: N centred on 0, each point 22.5 degrees wide, edges on the half
  - bearings from known paths land in the right sector (due N, S, E, W of EM12)
  - SNR: a data-mode QSO's signed dB report counts; phone and CW reports
    (59, 599), a data report outside -40..+40, and a blank one don't
  - grids: 4 or 6 characters (a 5th character falls back to 4); junk, and
    the AA00 placeholder some loggers write for "unknown", is ""
  - a QSO is placed from its own MY_GRIDSQUARE: the same far station worked
    from two places lands in two directions
  - a QSO with no grid at one end, or both in the same square, is counted
    as unplaced, not drawn; one with no usable date likewise
  - cells add up: count, SNR sum and count, farthest distance and its call;
    keyed by band, operating mode (FT4 from MFSK), sector and month
  - rings: an edge starts the next ring; the last is open; a JA from Texas
    lands in the long-haul ring, New England in one hop
  - view() indexes bands, modes and months, carries the ring edges, and
    points each cell at them
  - from_ledger reads the columns the sync's ledger has (logsync_ledger.SCHEMA's
    qso table, restated here: importing the ledger would pull logsync_config's
    edge onto this test; affected_test), read-only

    python3 tests/logsync_rose_test.py
"""
import os
import sqlite3
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import logsync_rose as R  # noqa: E402

fails = 0


def check(name, got, want):
    global fails
    ok = got == want
    fails += not ok
    print(f"{'ok  ' if ok else 'FAIL'} {name}" + ("" if ok else f"\n     got:  {got!r}\n     want: {want!r}"))


def adif(**f):
    return "".join(f"<{k.upper()}:{len(v)}>{v}" for k, v in f.items())


check("sector: N either side of 0", [R.sector(0), R.sector(11.24), R.sector(359), R.sector(348.76)], [0, 0, 0, 0])
check("sector: the edges go clockwise, each sector's start in it", [R.sector(11.25), R.sector(90), R.sector(180), R.sector(348.74), R.sector(348.75)],
      [1, 4, 8, 15, 0])
check("sixteen points, N first", (len(R.POINTS), R.POINTS[0], R.POINTS[4], R.POINTS[8], R.POINTS[12]), (16, "N", "E", "S", "W"))

r = R.RoseIndex()
for call, g in (("N9ABC", "EN12"), ("N9ABD", "EL12"), ("N9ABE", "FM12"), ("N9ABF", "DM12")):
    r.add(call, "20m", "FT8", "", "20261201120000", adif(my_gridsquare="EM12", gridsquare=g, rst_rcvd="-05"))
check("known paths from EM12: N, S, E, W", sorted(k[2] for k in r._cells), [0, 4, 8, 12])

check("SNR: FT8, FT4 (MFSK) and JS8 dB reports", [R.snr_of("-12", "FT8"), R.snr_of("+03", "MFSK", "FT4"), R.snr_of("0", "JS8")], [-12, 3, 0])
check("SNR: none from phone, CW, a 599, out of range or blank",
      [R.snr_of("59", "SSB"), R.snr_of("599", "CW"), R.snr_of("599", "RTTY"), R.snr_of("-45", "FT8"), R.snr_of("", "FT8"), R.snr_of(None, "FT8")],
      [None] * 6)

check("grids: 4 and 6 kept, 5 falls back to 4, junk is empty",
      [R.grid("EM12"), R.grid("em12xm"), R.grid("EM12x"), R.grid("ZZ99"), R.grid(""), R.grid(None), R.grid("AA00AA"), R.grid("aa00")],
      ["EM12", "em12xm", "EM12", "", "", "", "", ""])

check("rings: edges start the next ring, the last is open",
      [R.ring(1), R.ring(999), R.ring(1000), R.ring(3999), R.ring(4000), R.ring(12999), R.ring(13000), R.ring(20000)],
      [0, 0, 1, 1, 2, 3, 4, 4])
r = R.RoseIndex()
r.add("N9ABC", "20m", "FT8", "", "20261201120000", adif(my_gridsquare="EM12", gridsquare="FN31"))
r.add("N9ABD", "20m", "FT8", "", "20261201120000", adif(my_gridsquare="EM12", gridsquare="PM95"))
check("rings: New England one hop from Texas, Japan long haul", sorted(k[4] for k in r._cells), [1, 3])

r = R.RoseIndex()
r.add("N9ABC", "20m", "FT8", "", "20261201120000", adif(my_gridsquare="EM12", gridsquare="FN31"))
r.add("N9ABC", "20m", "FT8", "", "20261202120000", adif(my_gridsquare="FN20", gridsquare="FN31"))
check("portable: the same station worked from two grids points two ways", len({k[2] for k in r._cells}), 2)

r = R.RoseIndex()
r.add("N9ABC", "20m", "FT8", "", "20261201120000", adif(gridsquare="FN31"))                          # no MY_GRIDSQUARE
r.add("N9ABD", "20m", "FT8", "", "20261201120000", adif(my_gridsquare="EM12"))                       # no GRIDSQUARE
r.add("N9ABE", "20m", "FT8", "", "20261201120000", adif(my_gridsquare="EM12", gridsquare="EM12"))    # same square
r.add("N9ABF", "20m", "FT8", "", "", adif(my_gridsquare="EM12", gridsquare="FN31"))                  # no date
check("unplaced: counted, not drawn", (r.qsos, r.unplaced, r._cells), (4, 4, {}))

r = R.RoseIndex()
r.add("N9ABC", "20m", "FT8", "", "20261201120000", adif(my_gridsquare="EM12", gridsquare="FN31", rst_rcvd="-10"))
r.add("N9ABD", "20m", "FT8", "", "20261215120000", adif(my_gridsquare="EM12", gridsquare="FN42", rst_rcvd="-4"))
r.add("N9ABE", "20m", "SSB", "", "20261215120000", adif(my_gridsquare="EM12", gridsquare="FN31", rst_rcvd="59"))
r.add("N9ABF", "20M", "MFSK", "FT4", "20261101120000", adif(my_gridsquare="EM12", gridsquare="FN31", rst_rcvd="+02"))
ft8 = {k: v for k, v in r._cells.items() if k[1] == "FT8"}
(cell,) = ft8.values()
check("FT8 to New England in December: one cell, both QSOs, the farther one named",
      (cell[:3], cell[4], cell[3] > 2000), ([2, -14, 2], "N9ABD", True))
check("keys: band lower case, FT4 from MFSK, SSB apart, months apart",
      sorted((k[0], k[1], k[3]) for k in r._cells), [("20m", "FT4", "2026-11"), ("20m", "FT8", "2026-12"), ("20m", "SSB", "2026-12")])
check("SSB: counted, no SNR", [v[:3] for k, v in r._cells.items() if k[1] == "SSB"], [[1, 0, 0]])

v = r.view()
check("view: indexes and ring edges", (v["bands"], v["modes"], v["months"], v["rings"], v["qsos"], v["unplaced"]),
      (["20m"], ["FT4", "FT8", "SSB"], ["2026-11", "2026-12"], list(R.RING_EDGES), 4, 0))
check("view: each cell points at its band, mode and month",
      sorted((v["bands"][c[0]], v["modes"][c[1]], v["months"][c[3]], c[5]) for c in v["cells"]),
      [("20m", "FT4", "2026-11", 1), ("20m", "FT8", "2026-12", 2), ("20m", "SSB", "2026-12", 1)])

with tempfile.TemporaryDirectory() as d:
    path = os.path.join(d, "logsync.db")
    db = sqlite3.connect(path)
    db.execute("CREATE TABLE qso(id INTEGER PRIMARY KEY, key TEXT UNIQUE NOT NULL, call TEXT, band TEXT, "
               "mode TEXT, submode TEXT, ts TEXT, adif TEXT NOT NULL)")
    db.execute("INSERT INTO qso(key, call, band, mode, submode, ts, adif) VALUES (?,?,?,?,?,?,?)",
               ("k1", "N9ABC", "40m", "FT8", "", "20250301010000", adif(call="N9ABC", my_gridsquare="EM12", gridsquare="FM12", rst_rcvd="-7")))
    db.execute("INSERT INTO qso(key, call, band, mode, submode, ts, adif) VALUES (?,?,?,?,?,?,?)",
               ("k2", "N9ABD", "40m", "FT8", "", "20250301020000", adif(call="N9ABD", my_gridsquare="EM12")))
    db.commit()
    db.close()
    r = R.RoseIndex.from_ledger(path)
    check("from_ledger: the ledger's columns, one placed and one not", (r.summary(), list(r._cells)),
          ({"qsos": 2, "unplaced": 1, "cells": 1}, [("40m", "FT8", 4, "2025-03", 1)]))

print(f"\n{'all passed' if not fails else f'{fails} FAILED'}")
sys.exit(1 if fails else 0)
