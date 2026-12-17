"""The Rose tab's heard layer: where your signal is heard, from PSKReporter,
kept so the rose covers more than PSKReporter's last hour. Stdlib only;
nothing here talks to a network.

The Propagation add-on already asks PSKReporter who heard your callsign,
every 10 minutes over its window (an hour by default), and hands the
stations on (Propagation.heard_by: one row per receiver and band, its newest
report). The Rose add-on gives each answer to HeardStore.add, which counts
every report it hasn't seen into cells: the worked layer's shape
(logsync_rose.RoseIndex.view), so the page draws both with one view.

    HeardStore(path).add(receivers, locator, now) -> reports newly counted
    HeardStore(path).view(now) -> {spots, unplaced, first, bands, modes,
                                   months, rings, cells}
    cells: [[band_i, mode_i, sector, period_i, ring, n, snr_sum, snr_n, km_max, far_call], ...]

A spot is one receiver's report of you on one band at one time
(receiverCallsign, band, flowStartSeconds); polls overlap, so a report seen
before is skipped (SEEN_KEEP_S covers the overlap). Bearing and distance run
from your locator as the reports give it (the commonest senderLocator) to
the receiver's, through grid_geo, the worked layer's geometry. A receiver
with no locator, or in your own square, is counted unplaced.

Periods: the last HOURS_KEEP hours by UTC hour ("2026-12-17T15", so the
page's "24 h" window is a true last 24 hours, not a UTC day that empties
at 17:00 in Arizona: 2026-12-17), then by UTC day ("2026-12-17") for
DAYS_KEEP days, then by month ("2026-11"); months over MONTHS_KEEP go.
The page compares period keys as strings, so a month window ("since
2026-11") keeps every kind, a day window ("since 2026-12-11") days and
hours, and an hour window ("since 2026-12-16T16") only hours.
That bounds the store to a few thousand cells whatever the spot rate (an
FT8 station is heard by hundreds of receivers an hour), where keeping raw
spots would grow by tens of thousands a day. PSKReporter keeps the reports
themselves; this is the station's own tally of them.

What the rose shows is who listened, not only where the band went: a lobe
toward Europe is partly that Europe runs more receivers.
"""
import datetime as dt
import os
import re
import sqlite3
import time

from grid_geo import RING_EDGES, place

SEEN_KEEP_S = 6 * 3600         # a report is skipped while it could still come back in a poll
HOURS_KEEP = 48                # by hour this long, then by day
DAYS_KEEP = 31                 # by day this long, then by month
MONTHS_KEEP = 25               # months older than this go
SNR_RANGE = (-40, 40)
ROWS_MAX = 2000                # one poll's receivers at most (Propagation keeps 600)
_CALL = re.compile(r"[A-Z0-9/]{3,16}")

SCHEMA = """
CREATE TABLE IF NOT EXISTS seen (call TEXT, band TEXT, t INTEGER, PRIMARY KEY (call, band, t));
CREATE TABLE IF NOT EXISTS cell (period TEXT, band TEXT, mode TEXT, sector INTEGER, ring INTEGER,
    n INTEGER, snr_sum INTEGER, snr_n INTEGER, km_max INTEGER, far TEXT,
    PRIMARY KEY (period, band, mode, sector, ring));
CREATE TABLE IF NOT EXISTS meta (k TEXT PRIMARY KEY, v INTEGER);
"""


def _hour(t):
    return dt.datetime.fromtimestamp(t, dt.timezone.utc).strftime("%Y-%m-%dT%H")


def _day(t):
    return dt.datetime.fromtimestamp(t, dt.timezone.utc).strftime("%Y-%m-%d")


def _month_cut(now, months):
    d = dt.datetime.fromtimestamp(now, dt.timezone.utc)
    y, m = divmod(d.year * 12 + d.month - 1 - months, 12)
    return f"{y:04d}-{m + 1:02d}"


def _mode(m):
    m = (m or "").strip().upper()[:8]
    return m or "?"


class HeardStore:
    def __init__(self, path):
        self.path = os.path.expanduser(path)

    def _db(self):
        os.makedirs(os.path.dirname(self.path) or ".", exist_ok=True)
        db = sqlite3.connect(self.path, timeout=10)
        db.executescript(SCHEMA)
        return db

    def add(self, receivers, locator, now=None):
        """Count the reports not seen before; returns how many. Without your
        own locator nothing can be placed, so nothing is counted (or marked
        seen): the next poll, with one, still can."""
        now = time.time() if now is None else now
        if not locator:
            return 0
        added = 0
        db = self._db()
        try:
            with db:
                for r in (receivers or [])[:ROWS_MAX]:
                    call = str(r.get("call") or "").upper()
                    band = str(r.get("band") or "").lower()
                    try:
                        t = int(r.get("t") or 0)
                    except (TypeError, ValueError):
                        continue
                    if not _CALL.fullmatch(call) or not band or not t or t < now - SEEN_KEEP_S or t > now + 600:
                        continue
                    if db.execute("INSERT OR IGNORE INTO seen VALUES (?,?,?)", (call, band, t)).rowcount == 0:
                        continue
                    added += 1
                    self._bump(db, "spots")
                    at = place(locator, r.get("grid"))
                    if at is None:
                        self._bump(db, "unplaced")
                        continue
                    sec, rg, km = at
                    snr = r.get("snr")
                    ok = isinstance(snr, int) and not isinstance(snr, bool) and SNR_RANGE[0] <= snr <= SNR_RANGE[1]
                    key = (_hour(t), band, _mode(r.get("mode")), sec, rg)
                    self._merge(db, key, 1, snr if ok else 0, 1 if ok else 0, km, call)
                    if not db.execute("SELECT 1 FROM meta WHERE k='first'").fetchone():
                        db.execute("INSERT INTO meta VALUES ('first', ?)", (t,))
                db.execute("DELETE FROM seen WHERE t < ?", (int(now - SEEN_KEEP_S),))
                self._fold(db, now)
        finally:
            db.close()
        return added

    @staticmethod
    def _bump(db, k):
        db.execute("INSERT INTO meta VALUES (?, 1) ON CONFLICT(k) DO UPDATE SET v = v + 1", (k,))

    @staticmethod
    def _merge(db, key, n, snr_sum, snr_n, km, far):
        old = db.execute("SELECT km_max, far FROM cell WHERE period=? AND band=? AND mode=? AND sector=? AND ring=?",
                         key).fetchone()
        if old is None:
            db.execute("INSERT INTO cell VALUES (?,?,?,?,?,?,?,?,?,?)", (*key, n, snr_sum, snr_n, km, far))
            return
        km_max, far_old = (km, far) if km > old[0] else old
        db.execute("UPDATE cell SET n=n+?, snr_sum=snr_sum+?, snr_n=snr_n+?, km_max=?, far=? "
                   "WHERE period=? AND band=? AND mode=? AND sector=? AND ring=?",
                   (n, snr_sum, snr_n, km_max, far_old, *key))

    def _fold(self, db, now):
        """Hours past HOURS_KEEP into their days, days past DAYS_KEEP into
        their months; months past MONTHS_KEEP out."""
        for size, cut, to in ((13, _hour(now - HOURS_KEEP * 3600), 10), (10, _day(now - DAYS_KEEP * 86400), 7)):
            old = db.execute("SELECT period, band, mode, sector, ring, n, snr_sum, snr_n, km_max, far FROM cell "
                             "WHERE length(period) = ? AND period < ?", (size, cut)).fetchall()
            for p, *rest in old:
                db.execute("DELETE FROM cell WHERE period=? AND band=? AND mode=? AND sector=? AND ring=?", (p, *rest[:4]))
                self._merge(db, (p[:to], *rest[:4]), *rest[4:])
        db.execute("DELETE FROM cell WHERE period < ?", (_month_cut(now, MONTHS_KEEP),))

    def view(self, now=None):
        """The page's whole heard layer, in the worked layer's shape."""
        if not os.path.exists(self.path):
            return {"spots": 0, "unplaced": 0, "first": None, "bands": [], "modes": [], "months": [],
                    "rings": list(RING_EDGES), "cells": []}
        db = self._db()
        try:
            rows = db.execute("SELECT period, band, mode, sector, ring, n, snr_sum, snr_n, km_max, far FROM cell "
                              "ORDER BY period, band, mode, sector, ring").fetchall()
            meta = dict(db.execute("SELECT k, v FROM meta").fetchall())
        finally:
            db.close()
        bands = sorted({r[1] for r in rows})
        modes = sorted({r[2] for r in rows})
        periods = sorted({r[0] for r in rows})
        bi, mi, pi = ({v: i for i, v in enumerate(xs)} for xs in (bands, modes, periods))
        cells = [[bi[b], mi[m], s, pi[p], g, n, ss, sn, km, far] for p, b, m, s, g, n, ss, sn, km, far in rows]
        return {"spots": meta.get("spots", 0), "unplaced": meta.get("unplaced", 0), "first": meta.get("first"),
                "bands": bands, "modes": modes, "months": periods, "rings": list(RING_EDGES), "cells": cells}
