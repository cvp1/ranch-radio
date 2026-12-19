"""Companion (#/home/companion, 2026-12-19), in headless Chromium against a
scripted station (tests/fake_station.py): the real station page and scripts,
station and radio sockets whose every message is the test's, and a record of
everything the page sends.

Two radios (IC-7300 on the shared port, G90) and later a peer station's radio.
Nothing transmits: there is no radio, only its messages. Checks:

Routing (slice 01): each row of the plan's table reads as it must.
  R1. Companion is reachable: the Tools item and the Shack's link; the view
      is shown with its title, the rig bar and STOP TX stay above it
  R2. A shared, focus A: "Fixed IC-7300 4533", "Shared 4532 → IC-7300 for
      new clients"
  R3. Use B in Companion: "Fixed G90 4534", "... · Different radio"; the
      shared destination did not move
  R4. a radio's name opens its page and leaves the focus alone; Use is the
      only thing that changes it, and neither sends anything
  R5. port 0 explicitly reported: "Shared CAT disabled"
  R6. a positive port with no single owner: "Port known, destination unknown"
  R7. an old station whose hello omits shared_port: "Shared destination
      unknown"; the link lost: the same, and the status says routing is not
      current
  R8. the focus is a peer station's radio: "On Peer station, no local fixed
      port"
  R9. the preferred radio goes away: temporary focus on the other, the
      choice kept; it returns, the focus is back
  R10. a configured radio that is offline is listed as offline, with no Use
  R11. every radio removed: still Companion, no target, no frequency; a
      pending STOP TX intent is still said in the bar
  R12. reload keeps #/home/companion; a second window on #/home stays there;
      a focus change in one window reaches the other
  R13. storage blocked: Companion works and Use focuses for this window
  R14. through all of it no radio got a command, and the station got none

    python3 tests/companion_page_test.py [screenshot-dir]
"""
import json
import os
import shutil
import sys

os.environ["RANCH_RADIO_HOSTS"] = ""     # never this machine's own host files
os.environ["RANCH_RADIO_OFFLINE"] = "1"
os.environ.pop("CC_OBS_TOKENS_FILE", None)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tests"))
from cdp_browser import Browser  # noqa: E402
from fake_station import FakeStation  # noqa: E402
import testkit  # noqa: E402

CHROME = (os.environ.get("CHROME") or shutil.which("chromium") or shutil.which("google-chrome")
          or next((p for p in ("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
                               "/Applications/Chromium.app/Contents/MacOS/Chromium") if os.path.exists(p)), None))
if not CHROME:
    raise SystemExit("no chromium found (set CHROME=)")
SHOTS = sys.argv[1] if len(sys.argv) > 1 else None
if SHOTS:
    os.makedirs(SHOTS, exist_ok=True)

WEB, CDP = testkit.free_port(), testkit.free_port()
URL = f"http://127.0.0.1:{WEB}/"
fails = 0


def check(name, got, want):
    global fails
    ok = got == want
    fails += not ok
    print(f"{'ok  ' if ok else 'FAIL'}  {name:72} got {got!r}" + ("" if ok else f" want {want!r}"), flush=True)


A = {"id": "a", "name": "IC-7300", "present": True, "rigctl": 4533, "shared": True, "winlink": False, "modems": []}
B = {"id": "b", "name": "G90", "present": True, "rigctl": 4534, "shared": False, "winlink": False, "modems": []}
PEER = {"id": "x@peer", "name": "FT-991 (Peer)", "present": True, "remote": "Peer", "rigctl": None,
        "shared": False, "winlink": False, "modems": []}
world = {"radios": [A, B], "shared_port": 4532, "omit_port": False}


def station_hello():
    h = {"config": {"name": "Test Station", "addons": []}, "radios": world["radios"],
         "packet": {"present": False, "configured": False}, "peers": [], "antennas": None}
    if not world["omit_port"]:
        h["shared_port"] = world["shared_port"]
    return h


def radio_hello(freq):
    return lambda: {"state": {"freq": freq, "mode": "USB", "data": False, "tx": False, "connected": True, "smeter": 60},
                    "config": {"caps": {"freq": [1_800_000, 54_000_000], "max_watts": 100}, "tx_stopped": None}}


def push_radios(radios, port=4532, **extra):
    world["radios"] = radios
    msg = {"t": "radios", "radios": radios, "packet": {"present": False, "configured": False}, "peers": []}
    if port is not None:
        msg["shared_port"] = port
    msg.update(extra)
    st.station(msg)


def line(k):
    return b.js(f"document.querySelector('#view-companion [data-k={k}]')?.textContent ?? null")


def wait_line(k, want, timeout=10):
    b.wait(f"document.querySelector('#view-companion [data-k={k}]')?.textContent === {json.dumps(want)}", timeout)
    return line(k)


def click(sel):
    return b.js(f"(() => {{ const e = document.querySelector({json.dumps(sel)}); if (!e) return false; e.click(); return true; }})()")


def shot(name):
    if SHOTS:
        b.screenshot(os.path.join(SHOTS, f"{name}.png"))


st = FakeStation(WEB, station_hello, {"a": radio_hello(14_074_000), "b": radio_hello(7_074_000),
                                      "x@peer": radio_hello(21_074_000)}).start()
b = Browser(CHROME, CDP, size="480,820")
try:
    b.call("Emulation.setDeviceMetricsOverride", width=480, height=820, deviceScaleFactor=1, mobile=False)
    b.goto(URL + "#/home")
    b.wait("document.querySelectorAll('#rig-bar .rb-rig').length === 2")

    # R1. Reachable: the Tools item (in the bar or More) and the Shack's link.
    check("R1 the Shack links to Companion", b.js("document.querySelector('#mc-companion')?.getAttribute('href')"), "#/home/companion")
    check("R1 the nav lists Companion", b.js(
        "[...document.querySelectorAll('#st-nav a, #st-more a')].some((a) => a.getAttribute('href') === '#/home/companion')"), True)
    click("#mc-companion")
    b.wait("location.hash === '#/home/companion' && !document.querySelector('#view-companion').hidden")
    check("R1 the view is shown", b.js("document.querySelector('#view-companion').hidden"), False)
    check("R1 no other view is shown", b.js(
        "[...document.querySelectorAll('.st-main > .st-view')].filter((v) => !v.hidden).map((v) => v.id)"), ["view-companion"])
    check("R1 the title says Companion", b.js("document.title.replace(/^\\(\\d+\\) /, '')"), "Companion · Test Station")
    check("R1 the rig bar and STOP TX are above it", b.js(
        "!document.querySelector('#rig-bar').hidden && !!document.querySelector('#rig-bar .rb-stop-btn')"), True)

    # R2. Focus A, A shared.
    check("R2 fixed", wait_line("fixed", "Fixed IC-7300 4533"), "Fixed IC-7300 4533")
    check("R2 shared", wait_line("shared", "Shared 4532 → IC-7300 for new clients"), "Shared 4532 → IC-7300 for new clients")
    check("R2 the focus radio is named", b.js("document.querySelector('#view-companion .cp-name').textContent"), "IC-7300")
    shot("companion-480-focus-a")

    # R4 (first half). The other radio's name opens its page; focus stays.
    click("#view-companion .cp-rig-name[href]")
    b.wait("location.hash === '#/b'")
    check("R4 its name opened its page", b.js("location.hash"), "#/b")
    check("R4 the focus did not change", b.js("localStorage.getItem('rr-focus')"), None)
    b.goto(URL + "#/home/companion")
    wait_line("fixed", "Fixed IC-7300 4533")

    # R3. Use B: the fixed port follows; the shared destination does not.
    check("R3 Use is offered for the G90", click("#view-companion .cp-use[data-id='b']"), True)
    check("R3 fixed follows the focus", wait_line("fixed", "Fixed G90 4534"), "Fixed G90 4534")
    check("R3 shared stays on the IC-7300", wait_line("shared", "Shared 4532 → IC-7300 for new clients · Different radio"),
          "Shared 4532 → IC-7300 for new clients · Different radio")
    check("R3 marked as a different radio", b.js("document.querySelector('#view-companion [data-k=shared]').classList.contains('different')"), True)
    check("R3 the choice is stored", b.js("localStorage.getItem('rr-focus')"), "b")
    shot("companion-480-use-b")

    # R5. Port 0: no shared port on this host.
    push_radios([A, B], port=0)
    check("R5 port 0", wait_line("shared", "Shared CAT disabled"), "Shared CAT disabled")
    # R6. A port, but no single owner.
    push_radios([{**A, "shared": False}, B], port=4532)
    check("R6 no unique owner", wait_line("shared", "Shared 4532 · Port known, destination unknown"),
          "Shared 4532 · Port known, destination unknown")
    # R7. An old station that does not say: the hello has no shared_port.
    world.update(radios=[A, B], omit_port=True)
    st.close_station()
    b.wait("document.querySelector('#conn b').textContent === 'Reconnecting'", 5)
    testkit.wait_for(lambda: st.station_connects >= 2 and st.connected(), 15)
    b.wait("document.querySelector('#conn b').textContent === 'Connected'", 15)
    # The new hello is in once the fixed port is known again (unknown while it reconnects).
    check("R7 the fixed port is known again", wait_line("fixed", "Fixed G90 4534", 15), "Fixed G90 4534")
    check("R7 an old station: unknown", line("shared"), "Shared destination unknown")
    world["omit_port"] = False
    st.close_station(refuse=True)
    check("R7 link lost: unknown", wait_line("shared", "Shared destination unknown"), "Shared destination unknown")
    check("R7 link lost: the fixed port is not claimed", wait_line("fixed", "Fixed port unknown"), "Fixed port unknown")
    check("R7 link lost: said", b.wait("document.querySelector('#cp-status').textContent.startsWith('No link to the station')", 5) or False, True)
    shot("companion-480-link-lost")
    st.station_down = False
    b.wait("document.querySelector('#conn b').textContent === 'Connected'", 15)
    check("R7 back: the route is known again", wait_line("shared", "Shared 4532 → IC-7300 for new clients · Different radio", 15),
          "Shared 4532 → IC-7300 for new clients · Different radio")
    check("R7 back: no status", b.js("document.querySelector('#cp-status').hidden"), True)

    # R8. The focus on a peer station's radio.
    push_radios([A, B, PEER])
    b.wait("!!document.querySelector(\"#view-companion .cp-use[data-id='x@peer']\")")
    click("#view-companion .cp-use[data-id='x@peer']")
    check("R8 a peer's radio", wait_line("fixed", "On Peer station, no local fixed port"), "On Peer station, no local fixed port")
    check("R8 shared still the IC-7300", line("shared"), "Shared 4532 → IC-7300 for new clients · Different radio")

    # R9. The preferred radio goes away and comes back.
    click("#view-companion .cp-use[data-id='b']")
    wait_line("fixed", "Fixed G90 4534")
    push_radios([A, {**B, "present": False}])
    check("R9 temporary focus", b.wait("document.querySelector('#view-companion .cp-kept')?.textContent === "
                                       "'Temporary focus IC-7300 · preferred G90 retained'", 10) or False, True)
    check("R9 fixed is the temporary focus's", wait_line("fixed", "Fixed IC-7300 4533"), "Fixed IC-7300 4533")
    check("R9 the choice is kept", b.js("localStorage.getItem('rr-focus')"), "b")
    # R10. An offline configured radio: listed, no Use, no link.
    check("R10 the offline radio says offline", b.js(
        "[...document.querySelectorAll('#view-companion .cp-rig')].map((li) => li.textContent)"), ["G90offline"])
    check("R10 no Use for it", b.js("!!document.querySelector(\"#view-companion .cp-use[data-id='b']\")"), False)
    shot("companion-480-fallback")
    push_radios([A, B])
    check("R9 back: the focus returns", wait_line("fixed", "Fixed G90 4534"), "Fixed G90 4534")
    check("R9 back: nothing kept to say", b.wait("document.querySelector('#view-companion .cp-kept').hidden", 5), True)

    # R11. Every radio removed, with a STOP TX intent pending.
    b.js("localStorage.setItem('rr-stop-intent', JSON.stringify({a: {at: Date.now()}, b: {at: Date.now()}}))")
    push_radios([])
    b.wait("document.querySelector('#cp-status').textContent === 'No HF radio connected'", 10)
    check("R11 still Companion", b.js("location.hash"), "#/home/companion")
    check("R11 no target", line("fixed"), "No radio to act on")
    check("R11 no focus named", b.js("document.querySelector('#view-companion .cp-name').textContent"), "No HF radio")
    check("R11 no frequency anywhere in the view", b.js(
        "/\\d+\\.\\d{3}\\.\\d{3}/.test(document.querySelector('#view-companion').textContent)"), False)
    b.js("localStorage.removeItem('rr-stop-intent')")
    push_radios([A, B])
    wait_line("fixed", "Fixed G90 4534")

    # R12. Reload keeps the view; a second window keeps its own route and
    # shares the focus (a frame of the page: its own location, the same storage).
    b.js("window.__beforeReload = true; location.reload()")
    b.wait("!window.__beforeReload && document.readyState === 'complete' && !document.querySelector('#view-companion').hidden")
    check("R12 reload keeps Companion", b.js("location.hash"), "#/home/companion")
    check("R12 reload keeps the focus", wait_line("fixed", "Fixed G90 4534"), "Fixed G90 4534")
    b.js(f"(() => {{ const f = document.createElement('iframe'); f.id = 'second'; f.style.cssText = 'position:fixed;width:10px;height:10px;opacity:0';"
         f" f.src = {json.dumps(URL + '#/home')}; document.body.append(f); }})()")
    b.wait("document.querySelector('#second')?.contentDocument?.querySelectorAll('#rig-bar .rb-rig').length === 2")
    sec = "document.querySelector('#second').contentWindow"
    b.js(f"{sec}.document.querySelector(\"#rig-bar .rb-rig[data-id='a'] .rb-use\").click()")
    check("R12 a focus change in the other window reaches this one", wait_line("fixed", "Fixed IC-7300 4533"), "Fixed IC-7300 4533")
    check("R12 the other window's route did not follow", b.js(f"{sec}.location.hash"), "#/home")
    check("R12 this window's route did not follow either", b.js("location.hash"), "#/home/companion")
    b.js("document.querySelector('#second').remove()")

    # R14. Not one command to any radio, and none to the station.
    check("R14 radios got no command", st.commands(), [])
    check("R14 the station got no command", st.station_sent, [])
finally:
    b.close()

# R13. Storage blocked: a fresh browser whose every Storage call throws.
BLOCK = ("(() => { for (const m of ['getItem', 'setItem', 'removeItem', 'clear', 'key']) "
         "Storage.prototype[m] = function () { throw new DOMException('blocked', 'SecurityError'); }; })();")
b = Browser(CHROME, testkit.free_port(), size="390,844")
try:
    b.call("Page.addScriptToEvaluateOnNewDocument", source=BLOCK)
    b.goto(URL + "#/home/companion")
    check("R13 control: storage really is blocked", b.js(
        "(() => { try { localStorage.setItem('x', '1'); return 'stored'; } catch { return 'blocked'; } })()"), "blocked")
    check("R13 Companion shows", wait_line("fixed", "Fixed IC-7300 4533"), "Fixed IC-7300 4533")
    click("#view-companion .cp-use[data-id='b']")
    check("R13 Use works for this window", wait_line("fixed", "Fixed G90 4534"), "Fixed G90 4534")
    check("R13 no command", st.commands(), [])
finally:
    b.close()
    st.stop()

print("\nPASS" if not fails else f"\n{fails} FAILED")
sys.exit(1 if fails else 0)
