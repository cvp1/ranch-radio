#!/usr/bin/env python3
"""A connected but silent mesh link is restarted, again with a growing wait
while it stays silent, and /healthz tells the truth throughout (mesh.py
SILENT_RESTART_S, silent_wait; addons/mesh.py degraded).

Seen live 2026-11-30 on a Bluetooth link to a LongFast node: connected,
40 minutes without a packet passed on while the radio was still hearing
nodes; restarting the bridge alone brought it back. And 2026-12-28: the one
restart came before the radio was fixed, and nothing reconnected afterwards.

Without a server:
  - silent_restart_due: not before SILENT_RESTART_S, due after it; not when
    disconnected or the bridge is gone; again in the same spell, each wait
    counted from the reconnect and growing to SILENT_RESTART_MAX_S; a packet
    ends the spell, so the next starts at the first wait again
  - degraded counts from the spell's start after a restart (quiet_since),
    not from the reconnect, and keeps its line while a restart reconnects
Then station.py with one tests/fake_mesh_bridge.py node that passes no packet
on (FAKE_MESH_QUIET) until the radio "comes back" (FAKE_MESH_QUIET_UNTIL):
  - /healthz turns not ok on the original silence, though the restart
    reconnected the node
  - the bridge is restarted again while still silent, and /healthz never
    reads ok in between
  - once the radio is back, a later restart recovers the link with nobody's
    help

    python3 tests/mesh_silent_restart_test.py
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import urllib.request
from types import SimpleNamespace

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tests"))
import testkit  # noqa: E402
import mesh  # noqa: E402
from addons import mesh as mesh_addon  # noqa: E402

fails = 0


def check(name, got, want):
    global fails
    ok = got == want
    print(("ok   " if ok else "FAIL ") + name + ("" if ok else f": got {got!r}, want {want!r}"))
    fails += not ok


# --- the rule, without a server
R = mesh.SILENT_RESTART_S
check("restart comes before the health line", R < mesh_addon.SILENT_S, True)
args = SimpleNamespace(mesh_python="py", mesh_bridge="b.py", mesh_port="ble:X", mesh_key=[], mesh_log=None)
e = mesh.MeshEngine(None, args)
e.proc = SimpleNamespace(returncode=None)
e.connected, e.changed, e.last_rx = True, 1000.0, None
check("not due before the limit", e.silent_restart_due(1000 + R - 1), False)
check("due after the limit", e.silent_restart_due(1000 + R), True)
e.connected = False
check("not when disconnected", e.silent_restart_due(1000 + R), False)
e.connected, e.proc = True, SimpleNamespace(returncode=1)
check("not when the bridge is gone", e.silent_restart_due(1000 + R), False)
e.proc = SimpleNamespace(returncode=None)
e.quiet_since = 1000.0
e.changed = 1000 + R + 5               # the restart reconnected
e.silent_restarts = 1
check("the reconnect gets a wait of its own", e.silent_restart_due(e.changed + R - 1), False)
check("still silent after it: due again", e.silent_restart_due(e.changed + R), True)
waits = []
for e.silent_restarts in range(6):
    waits.append(e.silent_wait() / R)
check("the waits grow to the cap", waits, [1, 1, 2, 3, 3, 3])
check("due after the grown wait, not before",
      [e.silent_restart_due(e.changed + mesh.SILENT_RESTART_MAX_S + d) for d in (-1, 0)], [False, True])
e._health_soon = e._send = lambda *a: None
e._on_bridge({"ev": "rx", "from": "!0000beef", "port": "TEXT_MESSAGE_APP"})
check("a packet ends the spell", (e.quiet_since, e.silent_restarts), (None, 0))
check("  the next starts at the first wait", [e.silent_restart_due(e.last_rx + R + d) for d in (-1, 0)], [False, True])

a = mesh_addon.MeshAddon(SimpleNamespace(), {"port": "ble:X", "label": "LF"})
a.engine = SimpleNamespace(connected=True, changed=10_000.0, last_rx=None, quiet_since=10_000.0 - 1500, error=None)
got = a.degraded(now=10_000.0 + 400)
check("after a restart, health counts from the spell's start", got, ["mesh LF connected but no packets for 31 min"])
a.engine.connected, a.engine.changed = False, 10_000.0 + 395
check("  and the line stays while a restart reconnects", a.degraded(now=10_000.0 + 400), got)
a.engine.connected, a.engine.changed = True, 10_000.0
a.engine.quiet_since = None
check("without one, from the reconnect", a.degraded(now=10_000.0 + 400), [])

# --- a station with a silent node
WEB = testkit.free_port()
TMP = tempfile.mkdtemp(prefix="meshsilent-")
STARTS = os.path.join(TMP, "starts")
BACK = os.path.join(TMP, "radio-is-back")
open(STARTS, "w").close()
cfg = {"name": "Test Station", "radios": [],
       "mesh": {"port": os.path.join(TMP, "port-lf"), "label": "LF", "python": sys.executable,
                "bridge": "tests/fake_mesh_bridge.py", "log": ""},
       "addons_state": os.path.join(TMP, "addons.json")}
with open(os.path.join(TMP, "station.json"), "w") as f:
    json.dump(cfg, f)


def health():
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{WEB}/healthz", timeout=2) as r:
            return json.load(r)
    except (OSError, ValueError):
        return {}


def starts():
    return len(open(STARTS).read().split())


env = dict(os.environ, FAKE_MESH_QUIET="1", FAKE_MESH_QUIET_UNTIL=BACK, FAKE_MESH_STARTS=STARTS, MESH_RESTART_S="3",
           MESH_SILENT_RESTART_S="1.5", MESH_SILENT_RESTART_MAX_S="3", MESH_SILENT_CHECK_S="0.2", MESH_SILENT_S="4")
st = subprocess.Popen([sys.executable, "station.py", "--config", os.path.join(TMP, "station.json"), "--listen", str(WEB),
                       "--rigctl-port", "0"], cwd=ROOT, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
try:
    check("the station answers /healthz", testkit.wait_for(lambda: "ok" in health(), 30, 0.2), True)
    check("the silent link is restarted", testkit.wait_for(lambda: starts() >= 2, 20, 0.1), True)
    # The restart waits MESH_RESTART_S (3 s), so the first silence is already past
    # MESH_SILENT_S (4 s) when the node is back: the line must come at once, not
    # 4 s after the reconnect (which is what counting from the reconnect would do).
    check("still silent: /healthz says so at once, counted from the first silence",
          testkit.wait_for(lambda: health().get("ok") is False, 2.5, 0.1), True)
    check("  naming the node", [d.split(" for ")[0] for d in health().get("degraded", [])],
          ["mesh LF connected but no packets"])
    seen = []

    def third_start():
        seen.append(health().get("ok"))
        return starts() >= 3

    check("still silent: restarted again", testkit.wait_for(third_start, 30, 0.1), True)
    check("  /healthz never read ok meanwhile", True in seen, False)
    open(BACK, "w").close()              # the radio is fixed; the bridge still holds the dead link
    check("the radio is back: the link recovers by itself",
          testkit.wait_for(lambda: health().get("ok") is True, 40, 0.1), True)
finally:
    st.terminate()
    try:
        st.wait(10)
    except subprocess.TimeoutExpired:
        st.kill()
    shutil.rmtree(TMP, ignore_errors=True)

print("PASS mesh_silent_restart_test" if not fails else f"FAIL mesh_silent_restart_test: {fails} failed")
sys.exit(1 if fails else 0)
