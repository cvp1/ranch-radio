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
it leans toward the stations you chased.

The Heard source is the other half: where your signal is *heard*, from
PSKReporter. The Propagation add-on already asks it who heard your callsign
(every 10 minutes, its "pskreporter": {"call"}); each new answer is counted
into this add-on's store (rose_heard.HeardStore, a small SQLite file), so the
rose covers days and months, not only PSKReporter's last hour. It starts
empty and grows while the station runs. Without the Propagation add-on's
callsign the Heard source says what to set up.

Everything comes from the logbook sync (logsync.py): its rose index
(logsync_rose), rebuilt in a thread with the needs index when the ledger
grows and never here. The page filters on its own, so a read-only page
gets every view. Read-only: nothing is written, sent or put on the air.
Without the logbook sync the tab says so.

Options (the host file's addons block):

    "rose": {"enabled": true,
             "heard": {"store": "~/.local/state/radio-remote/rose-heard.db"}}

"heard": false switches the Heard source off (nothing is stored).
"""
import asyncio
import logging

import rose_heard

from . import Addon

log = logging.getLogger("addons.rose")
TICK_S = 30                      # how often a rebuilt index, or a new PSKReporter answer, is looked for
NO_SYNC = "the logbook sync isn't running on this station, so there are no QSOs to place"
NO_PSK = ('To see where you are heard, switch on the Propagation add-on and give it your callsign '
          '("pskreporter": {"call": "N0CALL"}): the reports come from PSKReporter.')
HEARD_OFF = 'The Heard source is off on this station (the rose add-on\'s "heard": false).'
STORE = "~/.local/state/radio-remote/rose-heard.db"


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
        h = opts.get("heard", True)
        path = (h.get("store") if isinstance(h, dict) else None) or STORE
        self.store = rose_heard.HeardStore(str(path)) if h is not False else None
        self.heard = None                # the store's view, as the pages have it
        self._psk_seen = None            # the PSKReporter answer last counted (its checked time)

    async def start(self):
        if self.store is not None:
            try:
                self.heard = await asyncio.to_thread(self.store.view)
            except Exception as e:           # a broken store must not stop the worked layer
                log.warning("rose: heard store: %s", type(e).__name__)
        self._tasks = [asyncio.ensure_future(self._tick_loop())]

    async def stop(self):
        for t in self._tasks:
            t.cancel()
        await asyncio.gather(*self._tasks, return_exceptions=True)
        self._tasks = []
        self._sent = None
        self._psk_seen = None

    def _sync(self):
        return getattr(self.host, "logsync", None)

    def _index(self):
        ls = self._sync()
        return getattr(ls, "rose", None) if ls is not None else None

    def _heard_by(self):
        """The Propagation add-on's PSKReporter answer (heard_by), or None."""
        reg = getattr(self.host, "addons", None)
        prop = reg.get("propagation") if reg and reg.is_on("propagation") else None
        return prop.heard_by() if prop is not None and hasattr(prop, "heard_by") else None

    def _heard_part(self):
        if self.store is None:
            return {"heard": None, "heard_why": HEARD_OFF}
        hb = self._heard_by()
        why = None if hb else NO_PSK
        if hb and hb.get("error"):
            why = f"{hb['error']}; the rose shows what was counted before."
        return {"heard": self.heard, "heard_why": why, "heard_call": hb.get("call") if hb else None}

    def snapshot(self):
        heard = self._heard_part()
        if self._sync() is None:
            return {"error": NO_SYNC, "ready": False, **heard}
        r = self._index()
        if r is None:
            return {"error": None, "ready": False, **heard}
        return {"error": None, "ready": True, **r.view(), **heard}

    async def heard_tick(self):
        """Count a new PSKReporter answer into the store, once, and push the
        heard layer; nothing while the answer hasn't changed."""
        if self.store is None:
            return
        hb = self._heard_by()
        if not hb or hb.get("error") or not hb.get("checked") or hb["checked"] == self._psk_seen:
            return
        self._psk_seen = hb["checked"]
        n = await asyncio.to_thread(self.store.add, hb.get("receivers") or [], hb.get("locator") or "")
        if n or self.heard is None:
            self.heard = await asyncio.to_thread(self.store.view)
            self.emit(self._heard_part())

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
            try:
                await self.heard_tick()
            except Exception as e:           # nor a broken store or neighbour
                log.warning("rose: heard: %s", type(e).__name__)
            await asyncio.sleep(TICK_S)


ADDON = Rose
