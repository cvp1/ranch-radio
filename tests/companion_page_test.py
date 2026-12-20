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
  R14. through all of it no radio got a command but the pressed STOP TX,
       and the station got none

Instruments (slice 02): the focus radio's readings, from its current socket.
  I0. RX from its hello; the dial in MHz linking to its page; the meter with
      its unit; the page lock; Open radio controls; waiting, then a frame
  I1. ON AIR, then the socket closes: TX unknown at once, trace withdrawn, no
      dial; reopened, a frame before any hello and a hello without tx stay
      TX unknown; an explicit tx false reads RX
  I2. the station link drops while the radio's socket stays: routes unknown,
      its own readings stand, no stop claimed
  I3. A transmitting, B selected: B reads RX and never shows A's trace; A's
      ON AIR stays in the bar and in the other radios
  I4. STOP TX all HF with A confirmed and B hanging: partial, named; B's new
      socket gets the pending stop; both confirmed: latched; only tx_stop sent
  I5. Space on a focused link or the page sends nothing
  I6. a socket replaced inside 5 s: waiting, never the old trace
  I7. frames stop: "Spectrum stopped" on the clock, with no frame to say it
  I8. a radio without a scope: "No RF spectrum"
  I9. the radio not answering its server: the reason, no reading

Ranch (slice 04):
  T1. the default theme: the page's own mark, no Ranch mark
  T2. Ranch: the bearing mark shown (decorative), the page's mark hidden, the
      station's name unchanged
  T3. at 390, a long frequency in Ranch: nothing clipped, the MHz group whole

    python3 tests/companion_page_test.py [screenshot-dir]
"""
import json
import os
import shutil
import sys
import time

os.environ["RANCH_RADIO_HOSTS"] = ""     # never this machine's own host files
os.environ["RANCH_RADIO_OFFLINE"] = "1"
os.environ.pop("CC_OBS_TOKENS_FILE", None)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tests"))
from cdp_browser import Browser  # noqa: E402
from fake_station import FakeStation, scope_frame  # noqa: E402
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
    # Only what the station link carries is called stale: each radio's readings come over its own socket (I2).
    check("R7 link lost: said", b.wait("document.querySelector('#cp-status').textContent === "
                                       "'No link to the station: CAT routes and reports are not current'", 5) or False, True)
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

    # ---------- Slice 02: the focus radio's readings, from its current socket only.
    def ph():
        return b.js("document.querySelector('#view-companion [data-k=phase]')?.textContent ?? null")

    def wait_ph(want, timeout=10):
        b.wait(f"document.querySelector('#view-companion [data-k=phase]')?.textContent === {json.dumps(want)}", timeout)
        return ph()

    def scope_state():
        return b.js("(() => { const s = document.querySelector('#view-companion .cp-scope-slot'), "
                    "n = document.querySelector('#view-companion [data-k=scope]'); "
                    "return [s.hidden ? null : (s.firstChild ? s.firstChild.className : 'empty'), n.hidden ? '' : n.textContent]; })()")

    def wait_scope(want, timeout=10):
        b.wait(f"(() => {{ const s = document.querySelector('#view-companion .cp-scope-slot'), "
               f"n = document.querySelector('#view-companion [data-k=scope]'); "
               f"return JSON.stringify([s.hidden ? null : (s.firstChild ? s.firstChild.className : 'empty'), n.hidden ? '' : n.textContent]) "
               f"=== {json.dumps(json.dumps(want, separators=(',', ':')))}; }})()", timeout)
        return scope_state()

    click("#view-companion .cp-use[data-id='a']") if b.js("!!document.querySelector(\"#view-companion .cp-use[data-id='a']\")") else None
    wait_line("fixed", "Fixed IC-7300 4533")
    cmds0 = len(st.commands())
    check("I0 A reads RX from its hello", wait_ph("RX"), "RX")
    check("I0 the dial, in MHz, links to its page", b.js(
        "(() => { const d = document.querySelector('#view-companion [data-k=dial]'); return [d.textContent, d.getAttribute('href')]; })()"),
        ["14.074.000MHz", "#/a"])
    check("I0 the meter has its unit", b.js("document.querySelector('#view-companion [data-k=meter]').textContent"), "S5")
    check("I0 the page lock is mirrored", b.js("document.querySelector('#view-companion [data-k=lock]').textContent"), "Page tuning locked")
    check("I0 Open radio controls goes to the focus radio's page", b.js(
        "document.querySelector('#view-companion [data-k=open]').getAttribute('href')"), "#/a")
    check("I0 no scope frame yet: waiting", wait_scope([None, "Waiting for RF spectrum"]), [None, "Waiting for RF spectrum"])
    st.radio("a", scope_frame(peak=80))
    check("I0 a frame on this socket: the spectrum shows", wait_scope(["mc-scope", ""]), ["mc-scope", ""])

    # I1. The red case: transmitting, then the socket goes.
    st.radio("a", {"t": "state", "d": {"tx": True, "po": 143}})
    check("I1 A on the air", wait_ph("ON AIR"), "ON AIR")
    check("I1 power with its unit", b.js("document.querySelector('#view-companion [data-k=meter]').textContent"), "50 W")
    st.radio_hello["a"] = lambda: None              # its next socket says nothing
    st.close_radio("a")
    check("I1 socket closed: TX unknown at once", wait_ph("TX unknown", 3), "TX unknown")
    check("I1 socket closed: the trace is withdrawn", wait_scope([None, "Waiting for RF spectrum"], 3), [None, "Waiting for RF spectrum"])
    check("I1 socket closed: no dial (what is seen)", b.js("document.querySelector('#view-companion [data-k=dial]').innerText"), "—")
    testkit.wait_for(lambda: st.connected("a"), 10)
    st.radio("a", scope_frame(peak=80))              # a frame before any hello on the new socket
    time.sleep(0.6)                                  # a quiet window: the frame must not count as a hello
    check("I1 reopened, no hello: still TX unknown, not RX", ph(), "TX unknown")
    hello_no_tx = {"t": "hello", "state": {"freq": 14_074_000, "mode": "USB", "connected": True, "smeter": 60},
                   "config": {"caps": {"freq": [1_800_000, 54_000_000], "max_watts": 100}, "tx_stopped": None}}
    st.radio("a", hello_no_tx)
    b.wait("document.querySelector('#view-companion [data-k=dial]').textContent.startsWith('14.074')", 5)
    check("I1 a hello without tx: TX unknown, not RX", ph(), "TX unknown")
    st.radio("a", {"t": "state", "d": {"tx": False}})
    check("I1 an explicit tx false: RX", wait_ph("RX"), "RX")
    st.radio("a", scope_frame(peak=90))
    check("I1 a frame on the current socket: the spectrum shows again", wait_scope(["mc-scope", ""]), ["mc-scope", ""])
    st.radio_hello["a"] = radio_hello(14_074_000)

    # I6. Replaced inside five seconds: the old trace is not shown as live.
    st.close_radio("a")
    testkit.wait_for(lambda: st.connected("a"), 10)
    wait_ph("RX")
    check("I6 replaced within 5 s: waiting, not the old trace", scope_state(), [None, "Waiting for RF spectrum"])
    st.radio("a", scope_frame(peak=70))
    wait_scope(["mc-scope", ""])
    # I7. Frames stop: said within the 5 s window plus a clock tick, with no frame to say it.
    check("I7 frames stopped: said", wait_scope([None, "Spectrum stopped"], 9), [None, "Spectrum stopped"])
    st.radio("a", scope_frame(peak=60))
    check("I7 a frame again: shown on the next tick", wait_scope(["mc-scope", ""], 3), ["mc-scope", ""])

    # I9. The radio not answering its server: the reason, no reading.
    st.radio("a", {"t": "state", "d": {"connected": False}})
    check("I9 not answering: TX unknown", wait_ph("TX unknown"), "TX unknown")
    check("I9 the reason is said", b.js("document.querySelector('#view-companion .cp-why').textContent"), "The radio isn't answering its server")
    check("I9 no meter reading, a dash", b.js("document.querySelector('#view-companion [data-k=meter]').textContent"), "—")
    st.radio("a", {"t": "state", "d": {"connected": True}})
    wait_ph("RX")

    # I3. A transmitting, B selected: B reads RX; A's ON AIR stays in the bar.
    st.radio("a", {"t": "state", "d": {"tx": True, "po": 143}})
    wait_ph("ON AIR")
    click("#view-companion .cp-use[data-id='b']")
    check("I3 B reads RX", wait_ph("RX"), "RX")
    check("I3 B's trace or none, never A's", b.js(
        "(() => { const c = document.querySelector('#view-companion .cp-scope-slot').firstChild; return !c || c === mission.scopes.b?.el; })()"), True)
    check("I3 A's ON AIR is still in the rig bar", b.js(
        "!document.querySelector(\"#rig-bar .rb-rig[data-id='a'] .rb-air\").hidden"), True)
    check("I3 and in Companion's other radios", b.js(
        "document.querySelector(\"#view-companion .cp-rig[data-id='a'] .cp-rig-reading\").textContent.startsWith('ON AIR')"), True)
    shot("companion-480-a-tx-b-focus")
    st.radio("a", {"t": "state", "d": {"tx": False}})

    # I2. The station link drops while B's socket stays: routes unknown, B's own readings stand.
    st.close_station(refuse=True)
    check("I2 station down: shared unknown", wait_line("shared", "Shared destination unknown"), "Shared destination unknown")
    check("I2 station down: B's socket still says RX", ph(), "RX")
    check("I2 no stop claimed", b.js("document.querySelector('#view-companion [data-k=stop]').hidden"), True)
    st.station_down = False
    wait_line("shared", "Shared 4532 → IC-7300 for new clients · Different radio", 15)

    # I5. Space on a focused link, and on the page: nothing keys, nothing is sent.
    n = len(st.commands())
    b.js("document.querySelector('#view-companion [data-k=open]').focus()")
    for t in ("keyDown", "keyUp"):
        b.call("Input.dispatchKeyEvent", type=t, key=" ", code="Space", windowsVirtualKeyCode=32, **({"text": " "} if t == "keyDown" else {}))
    b.js("document.activeElement.blur()")
    for t in ("keyDown", "keyUp"):
        b.call("Input.dispatchKeyEvent", type=t, key=" ", code="Space", windowsVirtualKeyCode=32, **({"text": " "} if t == "keyDown" else {}))
    check("I5 Space in Companion sends nothing", st.commands()[n:], [])

    # I4. STOP TX all HF: A confirms, B hangs; success only with both.
    check("I4 no command reached a radio before the press", st.commands()[cmds0:], [])
    click("#rig-bar .rb-stop-btn")
    testkit.wait_for(lambda: any(m.get("t") == "tx_stop" for m in st.commands("b")), 5)
    check("I4 the press sent STOP TX to both", sorted({rid for rid in ("a", "b") if any(m.get("t") == "tx_stop" for m in st.commands(rid))}), ["a", "b"])
    st.radio("a", {"t": "tx_stop", "stopped": {"at": 1, "by": "station"}})
    b.wait("document.querySelector('#rig-bar .rb-stop-state').dataset.state === 'partial'", 5)
    check("I4 partial: not TX STOPPED", b.js("document.querySelector('#rig-bar .rb-stop-state').textContent.includes('TX STOPPED')"), False)
    check("I4 partial: B named as not reached", b.js("document.querySelector('#rig-bar .rb-stop-state').textContent.includes('G90 not reached')"), True)
    check("I4 Companion says the focus radio's stop is not confirmed", b.wait(
        "document.querySelector('#view-companion [data-k=stop]').textContent.startsWith('STOP TX not reached')", 5) and True, True)
    shot("companion-480-stop-partial")
    st.close_radio("b")                             # B comes back: the intent is re-sent on its hello
    testkit.wait_for(lambda: st.radio_connects.get("b", 0) >= 2 and st.connected("b"), 10)
    testkit.wait_for(lambda: sum(m.get("t") == "tx_stop" for m in st.commands("b")) >= 2, 5)
    check("I4 B's new socket got the pending STOP TX", sum(m.get("t") == "tx_stop" for m in st.commands("b")) >= 2, True)
    st.radio("b", {"t": "tx_stop", "stopped": {"at": 2, "by": "station"}})
    check("I4 both confirmed: TX STOPPED", b.wait("document.querySelector('#rig-bar .rb-stop-state').textContent === 'TX STOPPED'", 5) and True, True)
    check("I4 Companion: latched, Resume on its page", b.wait(
        "document.querySelector('#view-companion [data-k=stop]').textContent === 'STOP TX latched · Resume is on its page'", 5) and True, True)
    check("I4 only STOP TX ever went to a radio: no key, no tune, no resume",
          sorted({m.get("t") for m in st.commands()[cmds0:]}), ["tx_stop"])
    for rid in ("a", "b"):                          # resumed at the radios, as from their own pages
        st.radio(rid, {"t": "tx_stop", "stopped": None})
    b.wait("document.querySelector('#view-companion [data-k=stop]').hidden || "
           "document.querySelector('#view-companion [data-k=stop]').textContent.includes('resumed')", 5)
    b.js("localStorage.removeItem('rr-stop-intent')")

    # I8. A radio with no scope: said so, not "waiting".
    st.radio("b", {"t": "config", "config": {"caps": {"freq": [1_800_000, 54_000_000], "max_watts": 100, "scope": False}, "tx_stopped": None}})
    check("I8 unsupported: No RF spectrum", wait_scope([None, "No RF spectrum"]), [None, "No RF spectrum"])
    shot("companion-480-no-scope")
    st.radio("b", {"t": "config", "config": {"caps": {"freq": [1_800_000, 54_000_000], "max_watts": 100}, "tx_stopped": None}})
    click("#view-companion .cp-use[data-id='a']")
    wait_line("fixed", "Fixed IC-7300 4533")
    st.sent.clear()                                 # R14 below counts from here: STOP TX was the press above

    # ---------- Slice 04: the Ranch theme's mark and Companion's dial.
    VIS = "(() => {{ const e = document.querySelector({sel!r}); return !!e && getComputedStyle(e).display !== 'none'; }})()"
    check("T1 Midnight blue (the default): the page's own mark, no Ranch mark",
          [b.js("document.documentElement.dataset.theme"), b.js(VIS.format(sel=".brand-mark")), b.js(VIS.format(sel=".brand-ranch"))],
          ["midnight", True, False])
    b.js("theme.set('ranch')")
    b.wait("document.querySelector('.brand-ranch')?.complete && document.querySelector('.brand-ranch').naturalWidth > 0", 5)
    check("T2 Ranch: the bearing mark shown, decorative, the page's mark not",
          [b.js(VIS.format(sel=".brand-ranch")), b.js("document.querySelector('.brand-ranch').getAttribute('alt')"),
           b.js("document.querySelector('.brand-ranch').naturalWidth > 0"), b.js(VIS.format(sel=".brand-mark"))],
          [True, "", True, False])
    check("T2 the station's name is still the identity", b.js("document.querySelector('#st-name').textContent"), "Test Station")
    b.call("Emulation.setDeviceMetricsOverride", width=390, height=844, deviceScaleFactor=1, mobile=False)
    st.radio("a", {"t": "state", "d": {"freq": 144_174_000}})
    b.wait("document.querySelector('#view-companion [data-k=dial]').textContent.startsWith('144.174')", 5)
    check("T3 at 390, a long frequency: nothing clipped or scrolled sideways", b.js(
        "(() => { const v = document.querySelector('#view-companion'), d = v.querySelector('[data-k=dial]'); "
        "return v.scrollWidth <= v.clientWidth && d.scrollWidth <= d.clientWidth + 1; })()"), True)
    check("T3 the MHz group is kept whole", b.js(
        "document.querySelector('#view-companion [data-k=dial] .cp-main').getClientRects().length"), 1)
    shot("companion-390-ranch-long-freq")
    st.radio("a", {"t": "state", "d": {"freq": 14_074_000}})
    b.call("Emulation.setDeviceMetricsOverride", width=480, height=820, deviceScaleFactor=1, mobile=False)
    b.js("theme.set('midnight')")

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

    # T4. Touch the real hit regions. The compact desktop row can clip a
    # correctly sized child, so neither offsetHeight nor click() is enough.
    b.call("Emulation.setTouchEmulationEnabled", enabled=True)
    b.js("theme.set('ranch')")
    TX = '.rb-rig[data-id="b"]'
    STOP = ".rb-stop-btn"

    def viewport(w, h):
        b.call("Emulation.setDeviceMetricsOverride", width=w, height=h, deviceScaleFactor=1, mobile=True)
        b.wait("matchMedia('(pointer: coarse)').matches", 5)
        b.js("new Promise(done => requestAnimationFrame(() => requestAnimationFrame(() => done(true))))")

    def targets(label, selectors):
        bad = b.js("""(selectors => selectors.filter(s => {
          const e = document.querySelector(s);
          if (!e) return true;
          const r = e.getBoundingClientRect();
          if (e.matches('button') && (r.width < 44 || r.height < 44)) return true;
          if (!r.width || !r.height || r.left < 0 || r.top < 0 ||
              r.right > visualViewport.width || r.bottom > visualViewport.height) return true;
          for (let p = e.parentElement; p; p = p.parentElement) {
            const c = getComputedStyle(p), a = p.getBoundingClientRect();
            if (c.overflowX !== 'visible' && (r.left < a.left || r.right > a.right)) return true;
            if (c.overflowY !== 'visible' && (r.top < a.top || r.bottom > a.bottom)) return true;
          }
          const xs = [r.left + 4, r.right - 4], ys = [r.top + 4, r.bottom - 4];
          const hit = (x,y) => e.contains(document.elementFromPoint(x,y));
          return !hit(r.x+r.width/2, r.y+r.height/2) || !xs.every(x => ys.every(y => hit(x,y)));
        }))(""" + json.dumps(selectors) + ")")
        check("T4 clipped or undersized: " + label, bad, [])

    def tap(sel):
        point = b.js("((r) => ({x:r.x+r.width/2, y:r.y+r.height/2}))(document.querySelector("
                     + json.dumps(sel) + ").getBoundingClientRect())")
        b.call("Input.dispatchTouchEvent", type="touchStart", touchPoints=[point])
        b.call("Input.dispatchTouchEvent", type="touchEnd", touchPoints=[])

    viewport(390, 844)
    tap('.rb-rig[data-id="a"] .rb-use')
    wait_line("fixed", "Fixed IC-7300 4533")
    st.radio("b", {"t": "state", "d": {"tx": True, "po": 100}})
    b.wait("!!document.querySelector('.rb-rig.tx:not(.focus)')", 5)
    controls = [TX + s for s in (" .rb-use", " .rb-air", " .rb-release")] + [STOP]
    for w, h in [(360, 640), (390, 844), (480, 820), (844, 390)]:
        viewport(w, h)
        targets(str(w), controls)
    viewport(360, 640)
    push_radios([A, {**B, "name": "Portable-Transceiver-West-Antenna-Field-Station"}, PEER])
    st.radio("b", {"t": "winlink", "armed": True})
    b.wait("document.querySelector('.rb-rig.tx .rb-tag')?.textContent === 'WINLINK' && "
           "document.querySelectorAll('#rig-bar .rb-rig').length === 3", 5)
    targets("long name, peer and Winlink", controls + [TX + " .rb-tag"])
    push_radios([A, B])
    st.radio("b", {"t": "winlink", "armed": False})
    b.wait("document.querySelector('.rb-rig.tx .rb-tag')?.hidden && "
           "document.querySelectorAll('#rig-bar .rb-rig').length === 2", 5)
    check("T4 Use and status changes send nothing", st.commands(), [])
    tap(TX + " .rb-release")
    testkit.wait_for(lambda: bool(st.commands("b")), 3)
    release = {"t": "set", "k": "tx", "v": False}
    check("T4 Release only reaches B", (st.commands("a"), st.commands("b")), ([], [release]))
    st.radio("b", {"t": "state", "d": {"tx": False}})
    b.wait("!document.querySelector('.rb-rig.tx')", 5)
    tap(STOP)
    testkit.wait_for(lambda: len(st.commands()) >= 3, 3)
    st.radio("b", {"t": "tx_stop", "stopped": {"at": 1, "by": "station"}})
    b.wait("document.querySelector('.rb-stop-state').dataset.state === 'partial'", 5)
    targets("latched and pending", [TX + " .rb-tag", TX + " .rb-use", STOP])
    stop = {"t": "tx_stop"}
    check("T4 one STOP per radio", (st.commands("a"), st.commands("b")), ([stop], [release, stop]))
    check("T4 no station command", st.station_sent, [])
finally:
    b.close()
    st.stop()

print("\nPASS" if not fails else f"\n{fails} FAILED")
sys.exit(1 if fails else 0)
