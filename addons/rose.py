"""Rose add-on: where you're worked, by compass bearing, from your own logbook.

The Rose tab draws every QSO in the station's logbook as a lobe on a
16-point compass rose: a lobe's length is how many QSOs went that way, its
colour the average SNR the other stations gave you there (data modes only:
a phone or CW 59 is a courtesy, not a measurement). Beside the rose: the
QSOs by band, the farthest station in each direction, and how many QSOs
couldn't be placed (no grid at one end). Filters: band, mode, and the last
1, 3 or 12 calendar months or all of it.

The Range view cuts the same 16 directions by distance (regional, one F2
hop, two hops, long haul, beyond: logsync_rose.RING_EDGES), each cell
shaded by its QSO count, with QSOs per distance ring beside it.

Bearings run great circle from where you were (each QSO's MY_GRIDSQUARE,
so a portable QSO points the right way) to the station worked. A rose of
QSOs shows where you made contacts, which is also where you chose to call:
it leans toward the stations you chased. Where you are *heard*
(PSKReporter) is a separate layer, not in this tab yet.

Everything comes from the logbook sync (logsync.py): its rose index
(logsync_rose), rebuilt in a thread with the needs index when the ledger
grows and never here. The page filters on its own, so a read-only page
gets every view. Read-only: nothing is written, sent or put on the air.
Without the logbook sync the tab says so.

Options (the host file's addons block):

    "rose": {"enabled": true}
"""
import asyncio
import logging

from . import Addon

log = logging.getLogger("addons.rose")
TICK_S = 30                      # how often a rebuilt index is looked for
NO_SYNC = "the logbook sync isn't running on this station, so there are no QSOs to place"


class Rose(Addon):
    name = "rose"
    label = "Rose"
    title = "Where you're worked, by compass bearing"
    group = "tools"
    css = True

    def __init__(self, host, opts):
        super().__init__(host, opts)
        self._sent = None                # the rose index the pages have (the sync replaces it on a rebuild)
        self._tasks = []

    async def start(self):
        self._tasks = [asyncio.ensure_future(self._tick_loop())]

    async def stop(self):
        for t in self._tasks:
            t.cancel()
        await asyncio.gather(*self._tasks, return_exceptions=True)
        self._tasks = []
        self._sent = None

    def _sync(self):
        return getattr(self.host, "logsync", None)

    def _index(self):
        ls = self._sync()
        return getattr(ls, "rose", None) if ls is not None else None

    def snapshot(self):
        if self._sync() is None:
            return {"error": NO_SYNC}
        r = self._index()
        if r is None:
            return {"ready": False}
        return {"ready": True, **r.view()}

    def tick(self):
        """Push the whole index when the sync rebuilt it; nothing otherwise."""
        if self._sync() is None:
            return
        r = self._index()
        if r is not None and r is not self._sent:
            self._sent = r
            self.emit(self.snapshot())

    async def _tick_loop(self):
        while True:
            try:
                self.tick()
            except Exception as e:           # a broken index must not stop the tab
                log.warning("rose: %s", type(e).__name__)
            await asyncio.sleep(TICK_S)


ADDON = Rose
