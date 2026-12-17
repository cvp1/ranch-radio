"""The Rose add-on (addons/rose.py):

  - a good block loads, on, in the tools group, with no error, starts, stops
  - in the module catalog and the manifest
  - without the logbook sync: the snapshot says why, and tick sends nothing
  - before the rose index is built: not ready
  - with it: the index's view whole (qsos, unplaced, bands, modes, months, cells)
  - tick pushes the index once (again only when the sync replaces it)
  - an index that raises does not stop the loop (it logs and goes on)

    python3 tests/rose_addon_test.py
"""
import asyncio
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from addons import Addons  # noqa: E402
from addons import rose as RO  # noqa: E402
from ranch_radio import catalog, manifest  # noqa: E402

fails = 0


def check(name, got, want):
    global fails
    ok = got == want
    fails += not ok
    print(f"{'ok  ' if ok else 'FAIL'} {name}" + ("" if ok else f"\n     got:  {got!r}\n     want: {want!r}"))


class Host:
    def __init__(self):
        self.sent = []
        self.logsync = None

    def notice(self, *a):
        pass

    def _broadcast(self, payload):
        self.sent.append(json.loads(payload))

    async def _send(self, ws, payload):
        pass


class Sync:
    """The logbook sync as the add-on sees it: its rose index."""
    def __init__(self):
        self.rose = None


class Index:
    """The sync's rose index as the add-on sees it: view() and nothing else.
    A fake, not logsync_rose: the add-on never imports it, and importing it
    here would make every needs/roster change select this test (affected_test)."""
    def __init__(self, qsos):
        self.qsos = qsos

    def view(self):
        return {"qsos": self.qsos, "unplaced": 0, "bands": ["20m"], "modes": ["FT8"], "months": ["2026-12"],
                "rings": [1000, 4000, 8000, 13000], "cells": [[0, 0, 2, 0, 1, self.qsos, -8, 1, 2000, "N9ABC"]] if self.qsos else []}


class Broken:
    def view(self):
        raise RuntimeError("index broke")


reg = Addons(Host(), {"rose": {"enabled": True}}, state_path=None)
d = {x["name"]: x for x in reg.describe()}["rose"]
check("loads, on, in its group, no error", (d["label"], d["group"], d["on"], d["error"]), ("Rose", "tools", True, None))
async def start_stop():                       # one loop: start's tick task must be stopped on the loop that made it
    await reg.start()
    up = reg.items["rose"]["running"]
    await reg.stop()
    return up, reg.items["rose"]["running"]
check("starts, then stops", asyncio.run(start_stop()), (True, False))
check("in the catalog (ranch_radio/catalog.py)", "rose" in catalog.by_name(), True)
check("in the manifest, an add-on in the addons block (ranch_radio/manifest.py)",
      (manifest.MANIFESTS.get("rose") or {}).get("block"), ("addons", "rose"))

host = Host()
a = RO.Rose(host, {})
check("no logbook sync: the snapshot says why", a.snapshot(), {"error": RO.NO_SYNC})
a.tick()
check("no logbook sync: tick sends nothing", host.sent, [])

sync = Sync()
host.logsync = sync
check("index not built yet: not ready", a.snapshot(), {"ready": False})
a.tick()
check("index not built yet: tick sends nothing", host.sent, [])

sync.rose = Index(1)
s = a.snapshot()
check("ready, with the index's view whole", (s["ready"], {k: s[k] for k in ("qsos", "unplaced", "bands", "modes", "months")}, len(s["cells"])),
      (True, {"qsos": 1, "unplaced": 0, "bands": ["20m"], "modes": ["FT8"], "months": ["2026-12"]}, 1))

a.tick()
check("first tick: the index, once", [p.get("ready") for p in host.sent], [True])
host.sent.clear()
a.tick()
check("nothing changed: tick sends nothing", host.sent, [])
sync.rose = Index(0)                         # the sync rebuilt its index
a.tick()
check("a rebuilt index: sent again", [(p.get("ready"), p.get("qsos")) for p in host.sent], [(True, 0)])


async def loop_survives():
    sync.rose = Broken()
    RO.TICK_S = 0.01
    t = asyncio.ensure_future(a._tick_loop())
    await asyncio.sleep(0.05)
    alive = not t.done()
    t.cancel()
    await asyncio.gather(t, return_exceptions=True)
    return alive
check("an index that raises does not stop the loop", asyncio.run(loop_survives()), True)

print(f"\n{'all passed' if not fails else f'{fails} FAILED'}")
sys.exit(1 if fails else 0)
