"""VARA Chat (vara_chat.py, addons/varachat.py): chat mode over xara.

server.py --sim behind station.py with tests/fake_pat.py as Pat and
tests/fake_xara.py (FAKE_XARA_SCRIPT=chat) as xara. fake_xara keys through
the radio's VARA lane and exits on a refused key, as xara does, so every
key it makes here proves the lane was armed. Nothing transmits.

Unit:
  - options: defaults, minutes in range, a bad value names the field
  - clean() drops control characters
  - the add-on loads in the messaging group and is in the catalog and manifest
Station:
  - hello: chat mode off, available (xara on the radio, Winlink on)
  - between links the VARA lane refuses a key
  - mode on: Pat restarted; xara told VERSION, MYCALL (Pat's call), LISTEN OFF;
    a Winlink VARA HF connect is refused, saying chat has xara
  - a call on a phone frequency (14.200) is refused and nothing is armed
  - a call on 14.105: armed, connected, a line out and its echo back in,
    disconnect: our QRT, the lane disarmed, the link idle
  - a call nobody answers ends "no answer", disarmed
  - a listen window: the caller connects, LISTEN OFF after it; disconnect
  - STOP TX mid-session aborts the link; Resume
  - a callsign that is not one, and our own call, are refused
  - mode off: LISTEN OFF, xara's sockets closed; VARA HF is Pat's again
    (the connect is no longer refused for chat)

    python3 tests/vara_chat_test.py
"""
import json
import os
import shlex
import socket
import subprocess
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tests"))
import testkit  # noqa: E402
import vara_chat  # noqa: E402
import winlink_test_lib as lib  # noqa: E402
from addons import Addons  # noqa: E402
from ranch_radio import catalog, manifest  # noqa: E402

fails = 0
lib.APPS, lib.LANE, lib.PATP, lib.WEB = (testkit.free_port() for _ in range(4))
VLANE, XPORT = testkit.free_port(), testkit.free_port()
while XPORT + 1 in (lib.APPS, lib.LANE, lib.PATP, lib.WEB, VLANE):
    XPORT = testkit.free_port()


def check(name, got, want):
    global fails
    ok = got == want
    fails += not ok
    print(f"{'ok  ' if ok else 'FAIL'}  {name:66} got {got!r}" + ("" if ok else f" want {want!r}"))


# --- unit -------------------------------------------------------------------

check("options: defaults", vara_chat.options({}), (vara_chat.SESSION_MAX_S, vara_chat.IDLE_MAX_S))
check("options: minutes", vara_chat.options({"session_max_min": 30, "idle_max_min": 5}), (1800.0, 300.0))
for bad in ({"session_max_min": 0}, {"session_max_min": 61}, {"idle_max_min": "5"}, {"idle_max_min": True}):
    try:
        vara_chat.options(bad)
        check(f"options: {bad} refused", "accepted", "ValueError")
    except ValueError as e:
        check(f"options: {bad} refused, naming the field", list(bad)[0] in str(e), True)
check("clean: control characters dropped", vara_chat.clean("hi\x07 there\x1b[31m"), "hi there[31m")


class Host:
    def notice(self, *a):
        pass

    def _broadcast(self, payload):
        pass

    async def _send(self, ws, payload):
        pass


reg = Addons(Host(), {"varachat": {"enabled": True}}, state_path=None)
d = {x["name"]: x for x in reg.describe()}["varachat"]
check("add-on: loads, on, messaging, no error", (d["label"], d["group"], d["on"], d["error"]),
      ("VARA Chat", "messaging", True, None))
check("add-on: in the catalog", any(m["name"] == "varachat" for m in catalog.MODULES), True)
check("add-on: in the manifest, needing vara", manifest.MANIFESTS["varachat"].get("requires"), ["vara"])
bad = Addons(Host(), {"varachat": {"session_max_min": 999}}, state_path=None)
check("add-on: a bad option shows as not loaded", "session_max_min" in (bad.items["varachat"]["error"] or ""), True)


# --- harness ----------------------------------------------------------------

class Page(lib.WebPage):
    """The station's page, keeping addon events too."""

    async def _read(self):
        async for msg in self.ws:
            if msg.type.name == "TEXT":
                m = json.loads(msg.data)
                if m.get("t") in ("winlink", "notice", "addon"):
                    self.events.append(m)

    def chat(self, do, **kw):
        self.send({"t": "addon", "addon": "varachat", "do": do, **kw})

    def state(self, pred, timeout=15):
        return self.wait(lambda e: e.get("t") == "addon" and e.get("addon") == "varachat"
                         and e.get("event") == "state" and pred(e), timeout)

    def line(self, pred, timeout=15):
        return self.wait(lambda e: e.get("t") == "addon" and e.get("event") == "line" and pred(e["line"]), timeout)

    def notice(self, text, timeout=10):
        return self.wait(lambda e: e.get("t") == "notice" and text in e.get("msg", ""), timeout)


def start():
    cfg = tempfile.NamedTemporaryFile(prefix="patcfg-", suffix=".json", delete=False).name
    testkit.pat_config(cfg, varahf={"addr": f"localhost:{XPORT}", "bandwidth": 2300, "rig": "ic7300",
                                    "ptt_ctrl": False},
                       hamlib_rigs={"ic7300": {"address": f"localhost:{lib.LANE}", "network": "tcp"}})
    logf = tempfile.NamedTemporaryFile(prefix="fakepat-", suffix=".jsonl", delete=False).name
    xlog = tempfile.NamedTemporaryFile(prefix="xara-", suffix=".log", delete=False).name
    state = os.path.join(tempfile.mkdtemp(prefix="vchat-"), "addons.json")
    adds = tempfile.NamedTemporaryFile(prefix="addons-", suffix=".json", delete=False, mode="w")
    json.dump({"varachat": {"enabled": True}}, adds)
    adds.close()
    pat = f"{shlex.quote(sys.executable)} tests/fake_pat.py --config {shlex.quote(cfg)}"
    p, _ = lib.start({"FAKE_PAT_LOG": logf}, "--winlink-pat", pat, "--winlink-pat-config", cfg,
                     "--addons-state", state, "--addons", adds.name,
                     "--winlink-vara-log", xlog, "--winlink-vara-rigctl-port", str(VLANE),
                     "--winlink-vara-port", str(XPORT))
    testkit.wait_for(lambda: _listening(VLANE), 10)
    return p, xlog


def xara(xlog, env=None):
    ev = tempfile.NamedTemporaryFile(prefix="xaraev-", suffix=".jsonl", delete=False).name
    e = dict(os.environ, FAKE_XARA_EVENTS=ev, FAKE_XARA_SCRIPT="chat", FAKE_XARA_CW_S="0.3", **(env or {}))
    p = subprocess.Popen([sys.executable, "tests/fake_xara.py", "--call", "N0CALL", "--hf", "2300",
                          "--radio", "--ptt", f"rigctld:127.0.0.1:{VLANE}", "--addr", "127.0.0.1",
                          "--port", str(XPORT), "--log", xlog], cwd=ROOT, env=e,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    p.events = ev
    if not testkit.wait_for(lambda: _listening(XPORT) and _listening(XPORT + 1), 5):
        p.kill()
        raise SystemExit("fake xara did not start")
    return p


def _listening(port):
    try:
        socket.create_connection(("127.0.0.1", port), timeout=0.2).close()
        return True
    except OSError:
        return False


def events(p, route=None):
    try:
        with open(p.events) as f:
            ev = [json.loads(line) for line in f if line.strip()]
    except OSError:
        return []
    return [e for e in ev if route is None or e["route"] == route]


def cmds(p):
    return [e["line"] for e in events(p, "cmd")]


def rig(line):
    with socket.create_connection(("127.0.0.1", lib.APPS), timeout=3) as s:
        f = s.makefile("r")
        s.sendall((line + "\n").encode())
        return f.readline().strip()


def lane_key():
    """A key on the VARA lane: RPRT 0 only while armed (then unkeyed at once)."""
    with socket.create_connection(("127.0.0.1", VLANE), timeout=3) as s:
        f = s.makefile("r")
        s.sendall(b"T 1\n")
        v = f.readline().strip()
        if v == "RPRT 0":
            s.sendall(b"T 0\n")
            f.readline()
        return v


def idle(page):
    return page.state(lambda e: e.get("link") is None and e.get("mode") == "on", 40)


# --- station ----------------------------------------------------------------

server, xlog = start()
x = xara(xlog)
try:
    page = Page(lib.WEB)
    snap = (page.hello.get("addons") or {})
    vc = next((a for a in (snap if isinstance(snap, list) else snap.get("list", []))
               if isinstance(a, dict) and a.get("name") == "varachat"), None)
    check("hello: the VARA Chat add-on is there", bool(vc) or "varachat" in json.dumps(page.hello), True)
    check("between links the VARA lane refuses a key", lane_key() != "RPRT 0", True)

    page.chat("mode_on")
    on = page.state(lambda e: e.get("mode") == "on", 30)
    check("mode on", bool(on), True)
    check("mode on: Pat's call", on and on.get("mycall"), "N9ABC")
    check("mode on: xara told VERSION, MYCALL, LISTEN OFF",
          cmds(x)[:3], ["VERSION", "MYCALL N9ABC", "LISTEN OFF"])

    page.send({"t": "winlink_connect", "url": "varahf:///N0CALL?freq=14105"})
    n = page.notice("VARA chat has xara")
    check("chat on: a Winlink VARA HF connect is refused", bool(n), True)

    rig("F 14200000")
    testkit.wait_for(lambda: False, 1.5)
    page.chat("connect", call="N0CALL")
    n = page.notice("VARA Chat:")
    check("a call on 14.200 (phone) is refused", bool(n) and "14200" in n["msg"], True)
    check("...and nothing was armed", lane_key() != "RPRT 0", True)

    rig("F 14105000")
    testkit.wait_for(lambda: False, 1.5)
    page.chat("connect", call="N0CALL")
    c = page.state(lambda e: e.get("link") == "connected", 20)
    check("a call on 14.105: connected", c and c.get("peer"), "N0CALL")
    check("...xara got CONNECT N9ABC N0CALL", "CONNECT N9ABC N0CALL" in cmds(x), True)
    page.chat("send", text="hello from the test")
    rx = page.line(lambda ln: ln["kind"] == "rx" and "hello from the test" in ln["text"])
    check("a line goes out and its echo comes back", rx and rx["line"]["text"], "N0CALL: hello from the test")
    check("...keyed through the armed lane (xara still running)", x.poll(), None)
    page.events.clear()
    page.chat("disconnect")
    check("disconnect: back to idle", bool(idle(page)), True)
    check("disconnect: DISCONNECT sent", "DISCONNECT" in cmds(x), True)
    check("disconnect: the lane is disarmed", lane_key() != "RPRT 0", True)
    check("disconnect: xara never had a key refused", x.poll(), None)

    x.kill()
    x.wait(5)
    page.state(lambda e: e.get("mode") == "off", 15)
    x = xara(xlog, {"FAKE_XARA_NOANSWER": "N0XYZ", "FAKE_XARA_INBOUND_S": "1"})
    page.chat("mode_on")
    check("xara restarted: mode on again", bool(page.state(lambda e: e.get("mode") == "on", 30)), True)
    page.events.clear()
    page.chat("connect", call="N0XYZ")
    e = page.line(lambda ln: ln["kind"] == "sys" and "no answer" in ln["text"], 20)
    check("a call nobody answers ends 'no answer'", bool(e), True)
    check("...and the lane is disarmed", bool(idle(page)) and lane_key() != "RPRT 0", True)

    page.events.clear()
    page.chat("listen", minutes=5)
    c = page.state(lambda e: e.get("link") == "connected", 20)
    check("a listen window: the caller connects", c and c.get("peer"), "N0CALL")
    check("...LISTEN ON, then LISTEN OFF once connected", cmds(x)[-2:] == ["LISTEN ON", "LISTEN OFF"]
          or ("LISTEN ON" in cmds(x) and cmds(x)[-1] == "LISTEN OFF"), True)

    rpage = lib.WebPage(lib.RWEB)
    page.events.clear()
    rpage.send({"t": "tx_stop", "v": True})
    e = page.line(lambda ln: ln["kind"] == "sys" and "ended" in ln["text"], 20)
    check("STOP TX mid-session aborts the link", bool(e), True)
    check("...ABORT sent", "ABORT" in cmds(x), True)
    check("...idle again", bool(idle(page)), True)
    page.chat("listen", minutes=5)
    check("STOP TX latched: a new listen window is refused", bool(page.notice("STOP TX")), True)
    rpage.send({"t": "tx_stop", "v": False})
    rpage.close()

    page.chat("connect", call="hello")
    check("not a callsign: refused", bool(page.notice("is not a callsign")), True)
    page.chat("connect", call="N9ABC-2")
    check("our own call: refused", bool(page.notice("own call")), True)

    page.events.clear()
    page.chat("mode_off")
    check("mode off", bool(page.state(lambda e: e.get("mode") == "off", 15)), True)
    check("mode off: LISTEN OFF last", cmds(x)[-1], "LISTEN OFF")
    check("mode off: xara's command socket closed", testkit.wait_for(lambda: events(x, "cmd_closed"), 5), True)
    page.events.clear()
    page.send({"t": "winlink_connect", "url": "varahf:///N0CALL?freq=14105"})
    n = page.wait(lambda e: e.get("t") == "notice", 10)
    check("mode off: VARA HF is Pat's again (not refused for chat)",
          bool(n) and "VARA chat" not in n.get("msg", ""), True)
    page.close()
except Exception:
    import traceback
    traceback.print_exc()
    fails += 1
finally:
    for p in (x,):
        if p.poll() is None:
            p.kill()
    out = lib.stop(server)
check("mode on: Pat was restarted to let go of xara", "restarting Pat (VARA chat takes xara)" in out, True)

if fails:
    print("\n--- logs ---\n" + (out or "")[-6000:])
print(f"\n{'FAIL' if fails else 'ok'}: {fails} failure(s)")
sys.exit(1 if fails else 0)
