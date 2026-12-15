"""Space = PTT on the station page, outside the radio's frame (headless Chromium).

The radio page binds Space to PTT, but on the station page (:7300) it is an
iframe and hears keys only while it has the focus: a click anywhere on the
station took Space away, and the operator had to hold the PTT button with
the mouse (operator report, 2026-12-14). station.js now forwards Space to the radio on
screen through rrFrame.ptt. Against a simulated IC-7300 behind station.py,
with the parent document focused (not the frame):

  S1. disarmed (the PTT button disabled): Space keys nothing (the control)
  S2. armed: Space down keys (`set tx true` from the frame), Space up releases
  S3. Space in a text field on the station page is the field's: no key
  S4. Space held, then the route changes: released
  S5. Space held, then the window loses focus: released
  S6. on #/home (no radio on screen) Space keys nothing

Real key events through CDP (Input.dispatchKeyEvent); the frame's sends are
recorded by wrapping its WebSocket.send.

    python3 tests/keyboard_ptt_station_page_test.py
"""
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time

os.environ["RANCH_RADIO_HOSTS"] = ""     # never this machine's own host files
os.environ["RANCH_RADIO_OFFLINE"] = "1"
os.environ.pop("CC_OBS_TOKENS_FILE", None)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tests"))
from cdp_browser import Browser  # noqa: E402
import testkit  # noqa: E402

CHROME = (os.environ.get("CHROME") or shutil.which("chromium") or shutil.which("google-chrome")
          or next((p for p in ("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
                               "/Applications/Chromium.app/Contents/MacOS/Chromium") if os.path.exists(p)), None))
if not CHROME:
    raise SystemExit("no chromium found (set CHROME=)")
TMP = tempfile.mkdtemp(prefix="kbd-ptt-station-")
fp = testkit.free_port
WEB, SHARED, CDP = fp(), fp(), fp()
IC = {"web": fp(), "rigctl": fp(), "lane": fp()}
fails = 0


def check(name, got, want):
    global fails
    ok = got == want
    fails += not ok
    print(f"{'ok  ' if ok else 'FAIL'}  {name:64} got {got!r}" + ("" if ok else f" want {want!r}"), flush=True)
    return ok


def _answers(port):
    try:
        socket.create_connection(("127.0.0.1", port), timeout=0.2).close()
        return True
    except OSError:
        return False


def frame_js(expr):
    return b.js(f"(() => {{ const w = document.querySelector('#view-radio iframe[src*=\"r/ic7300/\"]')?.contentWindow; "
                f"try {{ return w && w.rrFrame ? w.eval({json.dumps(expr)}) : null; }} catch (e) {{ return 'JS error: ' + e; }} }})()")


def space(phase):
    ev = {"type": phase, "key": " ", "code": "Space", "windowsVirtualKeyCode": 32}
    if phase == "keyDown":
        ev["text"] = " "
    b.call("Input.dispatchKeyEvent", **ev)


def txs():
    return frame_js("window.__tx.slice()") or []


def mark():
    frame_js("window.__tx.length = 0")


def parent_focus():
    """The station page has the keyboard, not the frame."""
    b.call("Emulation.setFocusEmulationEnabled", enabled=True)
    b.js("document.activeElement && document.activeElement.blur(); window.focus()")
    return testkit.wait_for(lambda: b.js("document.activeElement === document.body && document.hasFocus()") is True, 5, 0.1)


# On a failure: every gate between the station's Space and the frame's key.
DIAG = ("({calls: window.__pttCalls, disabled: document.querySelector('#ptt').disabled, armed, pttHeld, "
        "checking: micLevel.checking, needsCheck: micLevel.needsCheck(), outOfBand: outOfBand(), "
        "needsData: needsData(), wlArmed, txStopped, freq: S.freq, connected: S.connected})")


def diag(label):
    print(f"     diag {label}: station spaces={b.js('window.__spaces')} active={b.js('document.activeElement && document.activeElement.tagName')} "
          f"hash={b.js('location.hash')}\n     frame: {frame_js(DIAG)}", flush=True)


def wait_tx(want, timeout=5):
    return testkit.wait_for(lambda: want in txs(), timeout, 0.1)


RECORDER = ("(() => { window.__tx = []; const o = WebSocket.prototype.send; "
            "WebSocket.prototype.send = function (d) { try { const m = JSON.parse(d); "
            "if (m.t === 'set' && m.k === 'tx') window.__tx.push(m.v); } catch {} return o.call(this, d); }; return true; })()")

cfg = {"name": "Test Station", "radios": [{"id": "ic7300", "name": "IC-7300", **IC}],
       "addons_state": os.path.join(TMP, "addons.json")}
cfg_path = os.path.join(TMP, "station.json")
with open(cfg_path, "w") as f:
    json.dump(cfg, f)

ic = subprocess.Popen(
    [sys.executable, "server.py", "--sim", "--rig", "ic7300", "--host", "127.0.0.1",
     "--listen", str(IC["web"]), "--rigctl-host", "127.0.0.1", "--rigctl-port", str(IC["rigctl"]),
     "--winlink-rigctl-port", str(IC["lane"]), "--addons-state", ""],
    cwd=ROOT, stdout=open(os.path.join(TMP, "ic7300.log"), "w"), stderr=subprocess.STDOUT)
front = subprocess.Popen([sys.executable, "station.py", "--config", cfg_path, "--listen", str(WEB),
                          "--rigctl-port", str(SHARED)], cwd=ROOT,
                         stdout=open(os.path.join(TMP, "station.log"), "w"), stderr=subprocess.STDOUT)
b = Browser(CHROME, CDP, size="1500,1000")
b.call("Page.setBypassCSP", enabled=True)   # frame_js uses eval (see rigbar_listen_page_test)
try:
    assert testkit.wait_for(lambda: _answers(IC["web"]), 60, 0.1), "radio did not start"
    assert testkit.wait_for(lambda: _answers(WEB), 60, 0.1), "station did not start"
    b.goto(f"http://127.0.0.1:{WEB}/#/ic7300")
    ok = testkit.wait_for(lambda: frame_js("typeof rrFrame.ptt === 'function' && "
                                           "document.querySelector('#conn b')?.textContent === 'Connected'") is True, 30, 0.2)
    check("the radio's frame is up, with rrFrame.ptt", ok, True)
    # The station can send a radio's route home while it is still learning the
    # radio is present (start-up): Space there keys nothing, rightly. Wait until
    # the radio's tab is on screen and has stayed there a second.
    def radio_shown():
        if b.js("location.hash") != "#/ic7300":
            b.js("location.hash = '#/ic7300'")
            return False
        return b.js("document.querySelector('#view-radio').hidden === false") is True
    steady = testkit.wait_for(lambda: radio_shown() and (time.sleep(1) or radio_shown()), 30, 0.2)
    check("the radio's tab is on screen, steadily", steady, True)
    check("the frame's sends are recorded", frame_js(RECORDER), True)
    frame_js("(() => { const o = rrFrame.ptt; window.__pttCalls = []; "
             "rrFrame.ptt = (d) => { window.__pttCalls.push(d); return o(d); }; return true; })()")

    # S1. Disarmed: the PTT button is disabled and Space keys nothing.
    check("S1. the station page has the keyboard", parent_focus(), True)
    check("S1. PTT is disabled while disarmed", frame_js("document.querySelector('#ptt').disabled"), True)
    b.js("window.__spaces = 0; window.addEventListener('keydown', (e) => { if (e.code === 'Space') window.__spaces++; }, true)")
    mark()
    space("keyDown"); time.sleep(0.6); space("keyUp"); time.sleep(0.3)
    check("S1. the Space reached the station page", b.js("window.__spaces"), 1)
    check("S1. Space while disarmed: no set tx true", [v for v in txs() if v], [])

    # S2. Armed: Space down keys, Space up releases.
    frame_js("document.querySelector('#btn-arm').click()")
    ok = testkit.wait_for(lambda: frame_js("!document.querySelector('#ptt').disabled") is True, 5, 0.1)
    check("S2. armed: PTT enabled", ok, True)
    check("S2. the station page has the keyboard", parent_focus(), True)
    check("S2. still on the radio's tab", b.js("location.hash"), "#/ic7300")
    mark()
    space("keyDown")
    if not check("S2. Space down on the station keys the radio", wait_tx(True), True):
        diag("S2")
    check("S2. the frame shows PTT active", frame_js("document.querySelector('#ptt').classList.contains('active')"), True)
    space("keyUp")
    check("S2. Space up releases", wait_tx(False), True)
    check("S2. key then release", txs()[:1] + txs()[-1:], [True, False])

    # S3. A text field on the station page keeps Space.
    b.js("(() => { const i = document.createElement('input'); i.id = 'kbd-test'; document.body.append(i); i.focus(); })()")
    mark()
    space("keyDown"); time.sleep(0.6); space("keyUp"); time.sleep(0.3)
    check("S3. Space in a text field: no set tx", txs(), [])
    check("S3. the field got its space", b.js("document.querySelector('#kbd-test').value"), " ")
    b.js("document.querySelector('#kbd-test').remove()")

    # S4. Held, then the route changes: released.
    parent_focus()
    mark()
    space("keyDown")
    if not check("S4. Space down keys", wait_tx(True), True):
        diag("S4")
    b.js("location.hash = '#/home'")
    check("S4. a route change releases", wait_tx(False), True)
    space("keyUp")

    # S6. On #/home no radio is on screen: Space keys nothing.
    b.wait("document.querySelector('#view-radio').hidden === true", 5)
    parent_focus()
    mark()
    space("keyDown"); time.sleep(0.6); space("keyUp"); time.sleep(0.3)
    check("S6. Space on #/home: no set tx true", [v for v in txs() if v], [])

    # S5. Held, then the window loses focus: released.
    b.js("location.hash = '#/ic7300'")
    b.wait("document.querySelector('#view-radio').hidden === false", 5)
    parent_focus()
    mark()
    space("keyDown")
    check("S5. Space down keys", wait_tx(True), True)
    b.js("window.dispatchEvent(new Event('blur'))")
    check("S5. losing focus releases", wait_tx(False), True)
    space("keyUp")
finally:
    b.close()
    for p in (front, ic):
        p.terminate()
        try:
            p.wait(10)
        except subprocess.TimeoutExpired:
            p.kill()
logs = "".join(open(os.path.join(TMP, n)).read() for n in ("ic7300.log", "station.log"))
check("no traceback in either server", "Traceback" in logs, False)

print("\nPASS" if not fails else f"\n{fails} FAILED")
sys.exit(1 if fails else 0)
