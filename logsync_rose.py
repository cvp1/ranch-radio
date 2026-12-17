"""The Rose tab's index: every QSO in the logbook sync's ledger as a compass
bearing and distance from where you were to the station you worked, with
the signal report it gave you. Stdlib only; nothing here talks to a network.

Bearing and distance run from the QSO's own MY_GRIDSQUARE (where you were
that day, so a portable QSO points the right way) to its GRIDSQUARE, great
circle (logsync_roster.distance_bearing). A QSO missing either grid, or with
both in the same square, can't be placed: it is counted, not drawn. AA00
(AA00AA) is no grid: some loggers write it for "unknown", and it would put
the station at the South Pole (a JA logged with AA00AA drew due south, 2026-12-16).

SNR is RST_RCVD where it is one: a data-mode QSO (FT8, FT4, JS8...) whose
report is a signed dB figure. A phone or CW report (59, 599) is an
operator's courtesy, not a measurement, so those QSOs add to a lobe's length
and never to its colour.

The page filters (band, mode, months) without asking the station again,
because a read-only page may send no add-on commands (station.READONLY_OK):
so the index is pre-aggregated into cells, one per band, mode, sector,
calendar month (UTC) and distance ring, and the page adds up the cells its
filter keeps.

    view() -> {qsos, unplaced, bands, modes, months, rings, cells}
    rings: RING_EDGES, the km where each ring ends (the last ring is open)
    cells: [[band_i, mode_i, sector, month_i, ring, n, snr_sum, snr_n, km_max, far_call], ...]

Rings follow how HF gets there, not round numbers: under 1,000 km (short
skip, regional), one F2 hop (to 4,000), two hops (to 8,000), long haul (to
13,000), and beyond (toward the antipode, ~20,000). On a log of ~8,000 QSOs
the rings add about a third to the index (64 -> 88 KB, 2026-12-16).

Sectors are the 16 points of the compass, 0 = N, each 22.5 degrees wide and
centred on its point (N is 348.75 to 11.25).
"""
import bisect
import re
import sqlite3

from logsync_cty import mode_group
from logsync_needs import _fields, op_mode
from logsync_roster import distance_bearing

SECTORS = 16
POINTS = ("N", "NNE", "NE", "ENE", "E", "ESE", "SE", "SSE", "S", "SSW", "SW", "WSW", "W", "WNW", "NW", "NNW")
SNR_RANGE = (-40, 40)            # a digital report outside this is a typo or an RST, not a dB figure
_SNR = re.compile(r"[+-]?\d{1,2}")
_GRID = re.compile(r"[A-Ra-r]{2}[0-9]{2}([A-Xa-x]{2})?")
WANT = {"GRIDSQUARE", "MY_GRIDSQUARE", "RST_RCVD"}
RING_EDGES = (1000, 4000, 8000, 13000)    # km; ring i ends at RING_EDGES[i], the last is open


def sector(bearing):
    """0..15 for a bearing in degrees, N centred on 0."""
    return int(((bearing + 180 / SECTORS) % 360) // (360 / SECTORS))


def ring(km):
    """0..len(RING_EDGES) for a distance in km; an edge starts the next ring."""
    return bisect.bisect_right(RING_EDGES, km)


def snr_of(rst, mode, submode=""):
    """The dB report a data-mode QSO carries, or None (phone, CW, no report)."""
    if mode_group(mode, submode) != "DATA":
        return None
    r = (rst or "").strip()
    if not _SNR.fullmatch(r):
        return None
    v = int(r)
    return v if SNR_RANGE[0] <= v <= SNR_RANGE[1] else None


def grid(g):
    """A 4- or 6-character grid as distance_bearing takes it, else ""."""
    g = (g or "").strip()[:6]
    if len(g) == 5:
        g = g[:4]
    return g if _GRID.fullmatch(g) and g[:4].upper() != "AA00" else ""


class RoseIndex:
    def __init__(self):
        self.qsos = 0
        self.unplaced = 0
        self._cells = {}         # (band, mode, sector, month, ring) -> [n, snr_sum, snr_n, km_max, far_call]

    def add(self, call, band, mode, submode, ts, adif):
        self.qsos += 1
        f = _fields(adif or "", WANT)
        km, deg = distance_bearing(grid(f.get("MY_GRIDSQUARE")), grid(f.get("GRIDSQUARE")))
        month = f"{(ts or '')[:4]}-{(ts or '')[4:6]}"
        if km is None or km < 1 or not re.fullmatch(r"\d{4}-\d{2}", month):
            self.unplaced += 1
            return
        k = ((band or "?").lower(), op_mode(mode, submode), sector(deg), month, ring(km))
        c = self._cells.setdefault(k, [0, 0, 0, 0, ""])
        c[0] += 1
        s = snr_of(f.get("RST_RCVD"), mode, submode)
        if s is not None:
            c[1] += s
            c[2] += 1
        if km > c[3]:
            c[3], c[4] = km, (call or "").upper()[:16]

    @classmethod
    def from_ledger(cls, path):
        r = cls()
        db = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=10)
        try:
            for call, band, mode, sub, ts, adif in db.execute("SELECT call, band, mode, submode, ts, adif FROM qso"):
                r.add(call, band, mode, sub, ts, adif)
        finally:
            db.close()
        return r

    def view(self):
        """The page's whole index (see the module docstring), small enough to
        send on every rebuild: a few thousand cells for a log of thousands."""
        bands = sorted({k[0] for k in self._cells})
        modes = sorted({k[1] for k in self._cells})
        months = sorted({k[3] for k in self._cells})
        bi, mi, ti = ({v: i for i, v in enumerate(xs)} for xs in (bands, modes, months))
        cells = [[bi[b], mi[m], s, ti[t], r, *v] for (b, m, s, t, r), v in sorted(self._cells.items())]
        return {"qsos": self.qsos, "unplaced": self.unplaced, "bands": bands, "modes": modes,
                "months": months, "rings": list(RING_EDGES), "cells": cells}

    def summary(self):
        return {"qsos": self.qsos, "unplaced": self.unplaced, "cells": len(self._cells)}
