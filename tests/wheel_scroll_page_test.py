"""Scroll first (static/app.js wheelGate, 2026-12-01), in headless Chromium
against one simulated radio. Nothing transmits.

Unlocked, the VFO, the scope and the level knobs each took any wheel that
crossed them, so scrolling the page (the Operate pane with Controls open is
mostly scope, VFO and knobs) retuned the radio mid-QSO. A wheel gesture now
has one owner, picked at its first event and kept until the wheel is quiet.
Wheel events here are real input (CDP Input.dispatchMouseEvent), trackpad
sized, so the page's own handlers and the browser's scrolling both run.

  1. a fresh gesture with the pointer moved onto the scope tunes, as before
  2. a page scroll that starts off the controls and carries the scope, the
     VFO or a knob under the pointer scrolls on and changes nothing
  3. after a pause, wheeling again with the pointer still: still the page
  4. the pointer moved onto a control after a scroll: that control takes it
  5. the Operate pane with Controls open (its column scrolls): the same
  6. locked: the wheel scrolls the page everywhere, nothing is sent

    python3 tests/wheel_scroll_page_test.py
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
TMP = tempfile.mkdtemp(prefix="wheel-scroll-")
WEB, RIGCTL, LANE, CDP = (testkit.free_port() for _ in range(4))
fails = 0


def check(name, got, want):
    global fails
    ok = got == want
    fails += not ok
    print(f"{'ok  ' if ok else 'FAIL'}  {name:70} got {got!r}" + ("" if ok else f" want {want!r}"))


def answers(port):
    try:
        socket.create_connection(("127.0.0.1", port), timeout=0.2).close()
        return True
    except OSError:
        return False


# What the page sent to the radio: setRadio wrapped, keys only.
SPY = "(() => { if (!window.__sent) { window.__sent = []; const o = setRadio; setRadio = (k, v, ...a) => { window.__sent.push(k); return o(k, v, ...a); }; } return true; })()"
SENT = "JSON.stringify(window.__sent.splice(0))"
# Which controls the wheel events landed on, while on.
OVER_ON = ("(() => { window.__over = new Set(); window.__overF = (e) => { const el = e.target.closest('.freq, .scope-body, .knob'); "
           "if (el) window.__over.add(el.className.split(' ')[0]); }; addEventListener('wheel', window.__overF, {capture: true, passive: true}); return true; })()")
OVER_OFF = "removeEventListener('wheel', window.__overF, {capture: true}), JSON.stringify([...window.__over])"
pos = [0, 0]


def move(x, y):
    """The pointer to (x, y) in a few steps, as a hand moves it."""
    for i in range(1, 5):
        b.call("Input.dispatchMouseEvent", type="mouseMoved",
               x=pos[0] + (x - pos[0]) * i / 4, y=pos[1] + (y - pos[1]) * i / 4)
    pos[:] = [x, y]


def fire(method, **params):
    """Send a CDP command without waiting for its answer. Headless Chrome
    sometimes never acks a mouseWheel (seen here at a scroll's end, inside a
    frame and out, 2026-12-01); Browser.call skips answers it is not waiting
    for, so a late one does no harm."""
    b.n += 1
    b.loop.run_until_complete(b.ws.send_str(json.dumps({"id": b.n, "method": method, "params": params})))


def wheel(n, dy=20):
    """One trackpad gesture where the pointer is: n events 25 ms apart, then quiet."""
    for _ in range(n):
        fire("Input.dispatchMouseEvent", type="mouseWheel", x=pos[0], y=pos[1], deltaX=0, deltaY=dy)
        time.sleep(0.025)
    time.sleep(0.6)                      # past the gate's 400 ms: the gesture is over


def middle(sel, doc="document"):
    return json.loads(b.js(f"JSON.stringify((() => {{ const r = {doc}.querySelector({json.dumps(sel)}).getBoundingClientRect(); "
                           "return [r.x + r.width / 2, r.y + r.height / 2]; })())"))


def sent():
    return set(json.loads(b.js(SENT)))


radio = subprocess.Popen(
    [sys.executable, "server.py", "--sim", "--no-audio", "--host", "127.0.0.1", "--listen", str(WEB),
     "--rigctl-host", "127.0.0.1", "--rigctl-port", str(RIGCTL), "--winlink-rigctl-port", str(LANE),
     "--addons-state", ""],
    cwd=ROOT, stdout=open(os.path.join(TMP, "radio.log"), "w"), stderr=subprocess.STDOUT)
b = None
try:
    assert testkit.wait_for(lambda: answers(WEB), 60, 0.1), "the simulated radio did not start"
    b = Browser(CHROME, CDP, size="900,700")
    b.call("Emulation.setDeviceMetricsOverride", width=900, height=700, deviceScaleFactor=1, mobile=False)
    b.goto(f"http://127.0.0.1:{WEB}/")
    b.wait("document.querySelector('#conn b')?.textContent === 'Connected' && typeof S.freq === 'number'", 20)
    b.js("setLocked(false)")
    b.js(SPY)
    b.wait("scope.n > 0", 15)
    check("the page scrolls at 900x700", b.js("document.scrollingElement.scrollHeight > innerHeight + 300"), True)

    # 1. Onto the scope, then wheel: tunes.
    # The scope's middle sits ~20 px above the bottom of a 900x700 window at
    # scrollY 0, and off it when the runner lays the page out a little taller:
    # the wheel then hit nothing (CI, #264 and #268). Bring it into view; a
    # programmatic scroll is not a wheel, so the gate still sees a fresh gesture.
    b.js("document.querySelector('.scope-body').scrollIntoView({block: 'center'}); true")
    time.sleep(0.3)
    move(*middle(".scope-body"))
    wheel(4)
    check("1. pointer moved onto the scope, then a wheel: it tunes", "freq" in sent(), True)

    # 2. A scroll that starts off every control (the meters panel's head) and
    # carries the scope, then the knobs, under the pointer.
    b.js("scrollTo(0, 0)")
    time.sleep(0.6)
    move(middle(".scope-body")[0], 8 + b.js("document.querySelector('.meters').getBoundingClientRect().top"))
    y0 = b.js("scrollY")
    b.js(OVER_ON)
    wheel(60)
    over = json.loads(b.js(OVER_OFF))
    check("2. a page scroll carries a control under the pointer", len(over) > 0, True)
    print("     wheel events that landed on:", over)
    check("   it scrolls on (scrollY grew) and nothing is sent",
          (b.js("scrollY") > y0 + 300, sent()), (True, set()))

    # 3. Pause, wheel again, pointer still: the page.
    y1 = b.js("scrollY")
    wheel(10, -20)
    check("3. after a pause, the pointer still: the page scrolls, nothing is sent",
          (b.js("scrollY") < y1, sent()), (True, set()))

    # 4. A page scroll, then the pointer moved onto a knob: the knob takes it.
    b.js("document.querySelector('.knob').scrollIntoView({block: 'center'})")
    time.sleep(0.6)
    move(20, 20)
    wheel(3)
    sent()
    move(*middle(".knob"))
    wheel(4)
    check("4. the pointer moved onto a knob after a scroll: it takes the wheel", len(sent()) > 0, True)

    # 6 (before 5: this page, not a frame). Locked: the page everywhere.
    b.js("setLocked(true); scrollTo(0, 0); true")
    time.sleep(0.6)
    move(*middle(".scope-body"))
    y2 = b.js("scrollY")
    wheel(10)
    check("6. locked: a wheel on the scope scrolls the page, nothing is sent",
          (b.js("scrollY") > y2, sent()), (True, set()))
    b.js("setLocked(false)")

    # 5. The Operate pane with Controls open: this page as the station's frame
    # (rrFrame exists only embedded), a pane-sized column that scrolls.
    b.call("Page.setBypassCSP", enabled=True)
    b.goto(f"http://127.0.0.1:{WEB}/auth/whoami")
    b.js("document.body.innerHTML = '<iframe src=\"/\" style=\"position:fixed;left:0;top:0;border:0;width:520px;height:700px\"></iframe>'; true")
    W = "document.querySelector('iframe').contentWindow"

    def fj(expr):
        return b.js(f"{W}.eval({json.dumps(expr)})")
    assert b.wait(f"{W}.document.querySelector('#conn b')?.textContent === 'Connected' && {W}.eval('scope.n > 0')", 20), "the frame did not connect"
    fj("setLocked(false); rrFrame.setHost({pane: true}); document.querySelector('#pane-controls').click(); true")
    fj(SPY)
    g = "document.querySelector('.grid')"
    check("5. the pane's column scrolls with Controls open", fj(f"{g}.scrollHeight > {g}.clientHeight + 100"), True)
    fmid = lambda sel: json.loads(fj(f"JSON.stringify((() => {{ const r = document.querySelector({json.dumps(sel)}).getBoundingClientRect(); return [r.x + r.width / 2, r.y + r.height / 2]; }})())"))
    time.sleep(0.6)
    move(fmid(".meters")[0], 8 + fj("document.querySelector('.meters').getBoundingClientRect().top"))
    t0 = fj(f"{g}.scrollTop")
    fj(OVER_ON)
    wheel(20)
    over = json.loads(fj(OVER_OFF))
    check("   a scroll in the pane crosses a control: the column scrolls, nothing is sent",
          (len(over) > 0, fj(f"{g}.scrollTop") > t0 + 150, set(json.loads(fj(SENT)))), (True, True, set()))
    print("     wheel events that landed on:", over)
    t1 = fj(f"{g}.scrollTop")
    wheel(5, -20)
    check("   again after a pause, the pointer still: still the column",
          (fj(f"{g}.scrollTop") < t1, set(json.loads(fj(SENT)))), (True, set()))
finally:
    if b:
        b.close()
    radio.terminate()
    radio.wait(10)
    if fails:
        print(open(os.path.join(TMP, "radio.log")).read()[-3000:])
    shutil.rmtree(TMP, ignore_errors=True)

print(f"\n{'all passed' if not fails else f'{fails} FAILED'}")
sys.exit(1 if fails else 0)
