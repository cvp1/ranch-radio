"""Theme and waterfall picks with this site's storage blocked (headless Chromium).

A browser can refuse a site its storage (Brave's Shields blocking cookies,
a site-data block): every localStorage call throws. Picks used to live only
there, so with it blocked a waterfall pick changed nothing, a theme reached
neither the radio frames nor the next pick, and nothing survived (operator
report, 2026-12-15: "it just doesn't change on any screen"). Against
station.py and a simulated IC-7300, every Storage method throwing in the page
and its frames, with real clicks on the station's menu:

  B1. the control: storage really is blocked (setItem throws)
  B2. a theme pick changes the station page and the radio's frame
  B5. Ranch, storage blocked, reaches the page and the visible frame; a pick
      made while the frame is hidden is on it when it is shown again
  B3. a waterfall pick changes the frame's live scope colours, and the theme
      stays as picked (a later pick doesn't undo the earlier one)
  B4. the menu shows both picks checked, and Distance's default (km)

    python3 tests/theme_blocked_storage_page_test.py
"""
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time

os.environ["RANCH_RADIO_HOSTS"] = ""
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
TMP = tempfile.mkdtemp(prefix="theme-blocked-")
fp = testkit.free_port
WEB, SHARED, CDP = fp(), fp(), fp()
IC = {"web": fp(), "rigctl": fp(), "lane": fp()}
fails = 0


def check(name, got, want):
    global fails
    ok = got == want
    fails += not ok
    print(f"{'ok  ' if ok else 'FAIL'}  {name:64} got {got!r}" + ("" if ok else f" want {want!r}"), flush=True)


def _answers(port):
    try:
        socket.create_connection(("127.0.0.1", port), timeout=0.2).close()
        return True
    except OSError:
        return False


# Every Storage method throws, as in a browser that blocks this site's data.
BLOCK = ("(() => { for (const m of ['getItem', 'setItem', 'removeItem', 'clear', 'key']) "
         "Storage.prototype[m] = function () { throw new DOMException('blocked', 'SecurityError'); }; })();")


def fe(expr):
    return b.js(f"(() => {{ const f = document.querySelector('#view-radio iframe:not([hidden])'); if (!f) return 'NOFRAME'; "
                f"try {{ return f.contentWindow.eval({json.dumps(expr)}); }} catch (e) {{ return 'ERR ' + e; }} }})()")


def click(sel):
    x, y = b.js(f"(() => {{ const e = document.querySelector({json.dumps(sel)}); e.scrollIntoView({{block: 'nearest'}}); "
                f"const r = e.getBoundingClientRect(); return [r.x + r.width / 2, r.y + r.height / 2]; }})()")
    b.call("Input.dispatchMouseEvent", type="mousePressed", x=x, y=y, button="left", clickCount=1)
    time.sleep(0.12)
    b.call("Input.dispatchMouseEvent", type="mouseReleased", x=x, y=y, button="left", clickCount=1)
    time.sleep(0.4)


def pick(attr, val):
    if not b.js("!!document.querySelector('.theme-menu')"):
        click(".theme-pick > button")
    click(f".theme-menu [{attr}=\"{val}\"]")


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
b.call("Page.setBypassCSP", enabled=True)   # fe() evals in the frame (see rigbar_listen_page_test)
try:
    assert testkit.wait_for(lambda: _answers(IC["web"]), 60, 0.1), "radio did not start"
    assert testkit.wait_for(lambda: _answers(WEB), 60, 0.1), "station did not start"
    b.call("Page.addScriptToEvaluateOnNewDocument", source=BLOCK)   # every document, frames included
    b.goto(f"http://127.0.0.1:{WEB}/#/ic7300")
    # The station can send a radio's route home while it is still learning the
    # radio is present (start-up), leaving no radio frame on screen: wait until
    # the radio's tab is shown and has stayed a second (keyboard_ptt_station_page_test).
    def radio_shown():
        if b.js("location.hash") != "#/ic7300":
            b.js("location.hash = '#/ic7300'")
            return False
        return b.js("document.querySelector('#view-radio').hidden === false") is True
    steady = testkit.wait_for(lambda: radio_shown() and (time.sleep(1) or radio_shown()), 30, 0.2)
    check("the radio's tab is on screen, steadily", steady, True)
    ok = testkit.wait_for(lambda: fe("typeof scope === 'object' && !!scope.lut") is True, 30, 0.2)
    check("the radio's frame is up", ok, True)

    # B1. The control: storage is blocked here and in the frame.
    check("B1. setItem throws on the station page",
          b.js("(() => { try { localStorage.setItem('x', '1'); return 'stored'; } catch { return 'blocked'; } })()"), "blocked")
    check("B1. and in the radio's frame",
          fe("(() => { try { localStorage.setItem('x', '1'); return 'stored'; } catch { return 'blocked'; } })()"), "blocked")

    # B2. A theme pick reaches the page and the frame.
    pick("data-theme-id", "amber")
    check("B2. the station page is Amber", b.js("document.documentElement.dataset.theme"), "amber")
    check("B2. the radio's frame is Amber", fe("document.documentElement.dataset.theme"), "amber")

    # B3. A waterfall pick changes the live scope; the theme stays.
    pick("data-wf-id", "viridis")
    check("B3. the frame's scope draws Viridis", fe("Array.from(scope.lut.slice(0, 3))"), [68, 1, 84])
    check("B3. the theme is still Amber", (b.js("document.documentElement.dataset.theme"), fe("document.documentElement.dataset.theme")),
          ("amber", "amber"))

    # B4. The menu agrees.
    click(".theme-pick > button")
    check("B4. the menu checks Amber, Viridis and km",
          b.js("[...document.querySelectorAll('.theme-menu [aria-checked=\"true\"]')]"
               ".map((e) => e.dataset.themeId || e.dataset.wfId || e.dataset.unitsId)"),
          ["amber", "viridis", "km"])
    click(".theme-pick > button")

    # B5 (Ranch, 2026-12-19). Storage blocked: Ranch reaches the page and the
    # visible frame; then, the frame hidden (Shack), Midnight blue is picked
    # and the frame has it when it is shown again.
    pick("data-theme-id", "ranch")
    check("B5. Ranch on the page and the visible frame, storage blocked",
          (b.js("document.documentElement.dataset.theme"), fe("document.documentElement.dataset.theme")), ("ranch", "ranch"))
    check("B5. the station's own response carries Ranch's accent",
          b.js("getComputedStyle(document.documentElement).getPropertyValue('--accent').trim()"), "#ffad6a")
    b.js("location.hash = '#/home'")
    b.wait("document.querySelector('#view-radio').hidden", 5)
    pick("data-theme-id", "midnight")
    b.js("location.hash = '#/ic7300'")
    b.wait("document.querySelector('#view-radio').hidden === false", 10)
    check("B5. the hidden frame, shown again, has the later pick", fe("document.documentElement.dataset.theme"), "midnight")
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
