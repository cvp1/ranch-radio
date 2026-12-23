"""Operate at every width (2026-12-12, UX build PR 5), in headless Chromium.

Under 1100 px Operate used to go home, and a laptop's short screen had tabs
in each add-on's head. Now static/ui/operate-layout.js picks one of four
arrangements (wide, stack, two, one) on every resize, one switcher above the
panes (Radio always in it) picks what a narrow window shows, and a pane not
shown is hidden, never moved. One simulated IC-7300 behind station.py, in
Phone (the radio, the QSO log entry and the Map); the add-ons' page scripts
are the real ones, their server side is not run (the test hands the registry
their list and snapshots, and keeps what they send). Checks:

  1. PTT held in the radio pane (Space, the page armed): the window narrows
     to one pane, the radio pane hides, focus moves to the switcher's Radio,
     the frame's blur releases PTT: `set tx false` goes out and the radio
     itself reports receive (the frame's body loses .tx)
  2. 1300 -> 1099 -> 390 -> 1300 (x 1000, 800 at 390): stack, two, one,
     stack; the route stays #/operate/phone; the switcher only in two and one,
     with Radio in it; the radio's frame is the same document throughout (a
     marker on its window), the QSO draft is the same text, the bar's Listen
     still runs, and nothing was sent to the radio (no set, no key)
  4. (PR 6a) at 390 the phone's bar has Operate as a destination, marked on
  3. at 390 the switcher's Radio, by keyboard (Enter), shows the radio pane
     alone; Space on QSO brings the log entry back; the choice of an add-on
     is kept per mode (operate.tab.phone), Radio for this visit only
  5. (Companion) PTT held in the radio pane, then #/home/companion: released
     as in 1, and Companion shows the radio receiving with its spectrum
  6. 20 round trips Companion, Shack, Wall, Operate: one spectrum canvas, the
     same frame, draft and Listen; nothing sent to the radio
  7. (slice 05) FT8 at 1366 x 700, Controls closed, 2D: at least 80 CSS px of
     waterfall on screen (the plan's measure through the frame and its
     scroll containers), the spectrum too, the switch and band strip on one
     row, PO/SWR/ALC still on screen with their values
  8. at 390 x 844 the first full callsign row ends at y <= 422; the filters
     are one labelled control; "Reply asks JTDX to answer" still said
  9. Panels (2026-12-22): a tick hides a pane and the rest fill the room, at
     1920 x 1000, 1366 x 700, 1536 x 800 and 1280 x 660; the X on a pane, Undo,
     Reset; kept across a reload and per mode; the radio pane's parts go; with
     the radio pane and all else that can go gone, the bar's STOP TX is on
     screen, on top, enabled, and sends tx_stop; PTT held when the radio pane
     is hidden is released
 10. (2026-12-22) at the laptop sizes the arm switch and PTT are inside the
     pane, the band strip is one chip that opens it, and the panes start
     higher than the 211 px they did

    python3 tests/operate_widths_page_test.py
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
TMP = tempfile.mkdtemp(prefix="operate-widths-")

fp = testkit.free_port
WEB, SHARED, CDP = fp(), fp(), fp()
IC = {"web": fp(), "rigctl": fp(), "lane": fp()}
fails = 0


def check(name, got, want):
    global fails
    ok = got == want
    fails += not ok
    print(f"{'ok  ' if ok else 'FAIL'}  {name:72} got {got!r}" + ("" if ok else f" want {want!r}"), flush=True)


def _answers(port):
    try:
        socket.create_connection(("127.0.0.1", port), timeout=0.2).close()
        return True
    except OSError:
        return False


def stop(proc):
    proc.terminate()
    try:
        proc.wait(10)
    except subprocess.TimeoutExpired:
        proc.kill()


cfg = {"name": "Test Station", "radios": [{"id": "ic7300", "name": "IC-7300", **IC}],
       "addons_state": os.path.join(TMP, "addons.json")}
cfg_path = os.path.join(TMP, "station.json")
with open(cfg_path, "w") as f:
    json.dump(cfg, f)

MAP = {"map": {"me": "FN31", "band": "20m", "showing": "20m", "grids": {}, "decodes": []}, "pota": []}
QSO = {"rigs": [{"id": "ic7300", "name": "IC-7300", "present": True, "connected": True, "freq": 14_285_000, "mode": "USB", "data": False}],
       "radio": "ic7300", "my": {}, "own": "N0CALL", "logsync": True,
       "qrz": {"user": "N0CALL", "set": False, "state": "no_login"}, "spots": {"n": 0, "age_s": 30, "error": None, "on": True}}
ADDONS = [{"name": "qso", "label": "QSO", "title": "QSO", "group": "radios", "css": True, "on": True, "error": None},
          {"name": "map", "label": "Map", "title": "Map", "group": "tools", "css": True, "on": True, "error": None}]

FRAME = "document.querySelector('#view-radio iframe[src*=\"r/ic7300/\"]')"
# Slice 05: an FT8 roster of sample calls (tests/fixtures/roster-ft8-sample.json,
# built by logsync_roster from fake JTDX decodes; no needs alerts).
ROSTER = {"name": "roster", "label": "Roster", "title": "Roster", "group": "radios", "css": True, "on": True, "error": None}
with open(os.path.join(ROOT, "tests/fixtures/roster-ft8-sample.json")) as f:
    FT8 = json.load(f)
WF_VISIBLE = """(() => {
  const f = [...document.querySelectorAll("#view-radio iframe")]
    .find(el => el.getBoundingClientRect().height > 0);
  if (!f) return 0;
  const doc = f.contentDocument, wf = doc.querySelector("#waterfall");
  if (!wf || !wf.getClientRects().length) return 0;
  let top = 0, bottom = innerHeight;
  function clip(el, offset) {
    for (; el; el = el.parentElement) {
      const style = el.ownerDocument.defaultView.getComputedStyle(el);
      if (style.visibility === "hidden" || style.opacity === "0") return false;
      if (style.overflowY !== "visible") {
        const y = offset + el.getBoundingClientRect().top + el.clientTop;
        top = Math.max(top, y);
        bottom = Math.min(bottom, y + el.clientHeight);
      }
    }
    return true;
  }
  const y = f.getBoundingClientRect().top + f.clientTop;
  if (!clip(f.parentElement, 0) || !clip(wf.parentElement, y)) return 0;
  const r = wf.getBoundingClientRect();
  return Math.max(0, Math.min(bottom, y + f.clientHeight, y + r.bottom)
    - Math.max(top, y, y + r.top));
})()"""
FIRST_ROW = ("(() => { const r = [...document.querySelectorAll('#view-addon-roster .rs-row')].find((e) => e.getBoundingClientRect().height > 0); "
             "if (!r) return null; const b = r.getBoundingClientRect(); return b.top >= 0 && b.bottom <= innerHeight ? Math.round(b.bottom) : null; })()")
SHOWN = "((e) => !!e && !e.closest('[hidden]') && getComputedStyle(e).display !== 'none' && e.getBoundingClientRect().width > 0)"
# [data-op-layout, which of radio / qso / map are on screen, the switcher's buttons (pressed marked *) or null]
STATE = (f"(() => {{ const q = (s) => document.querySelector(s), sw = q('#op-switch'); "
         f"return [q('.st-main').dataset.opLayout || null, "
         f"['radio', 'addon-qso', 'addon-map'].filter((v) => {SHOWN}(q('#view-' + v))).map((v) => v.replace('addon-', '')), "
         f"{SHOWN}(sw) ? [...sw.querySelectorAll('button')].map((x) => x.textContent + (x.getAttribute('aria-pressed') === 'true' ? '*' : '')) : null]; }})()")
KEYS = {"Space": (" ", "Space", 32, " "), "Enter": ("Enter", "Enter", 13, "\r")}
# Records what a page sends on any socket, as {t, k, v} (pings left out).
SENDS = ("(() => { if (window.__sent) return true; window.__sent = []; const o = WebSocket.prototype.send; "
         "WebSocket.prototype.send = function (d) { try { const m = JSON.parse(d); "
         "if (m.t !== 'ping') window.__sent.push({t: m.t, k: m.k, v: m.v}); } catch {} "
         "return o.call(this, d); }; return true; })()")


def frame_js(expr):
    return b.js(f"(() => {{ const w = {FRAME}?.contentWindow; "
                f"try {{ return w && w.rrFrame ? w.eval({json.dumps(expr)}) : null; }} catch (e) {{ return 'JS error: ' + e; }} }})()")


def frame_wait(expr, timeout=10):
    return testkit.wait_for(lambda: frame_js(expr) is True, timeout, 0.1)


def key(name, phase):
    k, code, vk, text = KEYS[name]
    ev = {"type": phase, "key": k, "code": code, "windowsVirtualKeyCode": vk}
    if phase == "keyDown":
        ev["text"] = text
    b.call("Input.dispatchKeyEvent", **ev)


def press(name):
    key(name, "keyDown")
    key(name, "keyUp")


def resize(w, h=1000):
    b.call("Emulation.setDeviceMetricsOverride", width=w, height=h, deviceScaleFactor=1, mobile=False)
    b.wait(f"innerWidth === {w} && innerHeight === {h}", 5)


def state(kind, panes, timeout=8):
    """Wait for the layout `kind` with `panes` on screen; return the state seen."""
    b.wait(f"(() => {{ const s = {STATE}; return s[0] === {json.dumps(kind)} && JSON.stringify(s[1]) === {json.dumps(json.dumps(panes, separators=(',', ':')))}; }})()", timeout)
    return b.js(STATE)


def radio_cmds(msgs):
    """What reached for the radio: a set, a key, STOP TX, a Winlink arm."""
    return [m for m in msgs or [] if m["t"] in ("set", "ptt", "tx_stop", "winlink_arm")]


ic = subprocess.Popen(
    [sys.executable, "server.py", "--sim", "--rig", "ic7300", "--host", "127.0.0.1",
     "--listen", str(IC["web"]), "--rigctl-host", "127.0.0.1", "--rigctl-port", str(IC["rigctl"]),
     "--winlink-rigctl-port", str(IC["lane"]), "--addons-state", ""],
    cwd=ROOT, stdout=open(os.path.join(TMP, "ic7300.log"), "w"), stderr=subprocess.STDOUT)
front = subprocess.Popen([sys.executable, "station.py", "--config", cfg_path, "--listen", str(WEB),
                          "--rigctl-port", str(SHARED)], cwd=ROOT,
                         stdout=open(os.path.join(TMP, "station.log"), "w"), stderr=subprocess.STDOUT)
b = Browser(CHROME, CDP, size="1300,1000")
b.call("Page.setBypassCSP", enabled=True)      # frame_js evals in the radio's frame (as operate_page_test)
try:
    for n, port in (("ic7300", IC["web"]), ("station", WEB)):
        assert testkit.wait_for(lambda: _answers(port), 60, 0.1), f"{n} did not start"
    b.call("Network.enable")
    b.call("Network.setBlockedURLs", urls=["https://*"])       # no tiles, no network
    resize(1300)
    b.goto(f"http://127.0.0.1:{WEB}/#/home")
    b.js("localStorage.setItem('rr-focus', 'ic7300'); localStorage.removeItem('ic7300.operate.tab.phone')")
    b.goto(f"http://127.0.0.1:{WEB}/?r=1#/home")
    assert b.wait("/^\\d+\\.\\d{3}\\.\\d{3}$/.test(document.querySelector('#rig-bar .rb-rig.focus .rb-f')?.textContent || '')", 30), \
        "the rig bar never showed the focus radio"
    assert frame_wait("typeof rrFrame === 'object' && !!CFG.name", 20), "the radio's frame never loaded"
    b.js(SENDS)
    frame_js(SENDS)
    b.js("""(() => {
      window.__addonSent = [];
      const real = window.send;
      window.send = (m) => { if (m && m.t === 'addon') { window.__addonSent.push(m); return; } real(m); };
      addons.hello(%s, %s);
    })()""" % (json.dumps(ADDONS), json.dumps({"qso": QSO, "map": MAP})))
    b.wait("!!document.querySelector('#view-addon-qso .qso-f[data-k=\"comment\"]') && !!document.querySelector('#view-addon-map .rm-wrap')", 15)
    b.js("location.hash = '#/operate/phone'")
    check("Phone at 1300 x 1000: stacked, every pane, no switcher",
          state("stack", ["radio", "qso", "map"]), ["stack", ["radio", "qso", "map"], None])

    # What keyed and unkeyed, in order. The page repeats "on" every 500 ms while
    # held (the server's dead-man), so a slow machine sees more than one.
    def keyings(n):
        v = [m["v"] for m in radio_cmds(frame_js(f"window.__sent.slice({n})")) if m["k"] == "tx"]
        return [x for i, x in enumerate(v) if not i or v[i - 1] != x]

    # 1. PTT held in the radio pane when the pane goes.
    frame_js("document.querySelector('#btn-arm').click()")
    check("the radio's page is armed", frame_wait("document.querySelector('#btn-arm').getAttribute('aria-checked') === 'true'", 5), True)
    b.js(f"{FRAME}.focus()")
    frame_js("document.activeElement && document.activeElement.blur(); window.focus(); true")
    n0 = len(frame_js("window.__sent"))
    key("Space", "keyDown")
    keyed = frame_wait("document.body.classList.contains('tx')", 5)
    check("1. Space held in the radio pane keys (the radio reports transmit)",
          (keyed, keyings(n0)), (True, [True]))
    resize(390, 800)
    s = state("one", ["qso"])
    check("  at 390 x 800: one pane, the log entry; the radio pane hidden", s[:2], ["one", ["qso"]])
    check("  focus moved to the switcher's Radio",
          b.js("document.activeElement?.closest('#op-switch') ? document.activeElement.dataset.sw : document.activeElement?.tagName"), "radio")
    released = frame_wait("!document.body.classList.contains('tx')", 5)
    check("  the frame's blur released PTT: set tx false went out, the radio is receiving",
          (released, keyings(n0)), (True, [True, False]))
    key("Space", "keyUp")
    time.sleep(0.3)
    check("  the key-up afterwards keys nothing and switches nothing",
          (keyings(n0), b.js(STATE)[1]), ([True, False], ["qso"]))
    frame_js("document.querySelector('#btn-arm').click()")
    frame_wait("document.querySelector('#btn-arm').getAttribute('aria-checked') === 'false'", 5)
    resize(1300)
    state("stack", ["radio", "qso", "map"])

    # The shortcuts card (2026-12-22): "?" in the radio pane opens the
    # station's; while it is open Space keys nothing, wherever it is pressed.
    frame_js("document.querySelector('#btn-arm').click()")
    frame_wait("document.querySelector('#btn-arm').getAttribute('aria-checked') === 'true'", 5)
    n1 = len(frame_js("window.__sent"))
    frame_js("window.dispatchEvent(new KeyboardEvent('keydown', {key: '?', bubbles: true})); true")
    check("  ? opens the shortcuts card, over the page", b.js("!!document.querySelector('dialog.keys-card[open]') && rrShortcuts.open()"), True)
    b.js("document.activeElement.blur(); true")
    key("Space", "keyDown")
    time.sleep(0.3)
    key("Space", "keyUp")
    b.js("document.body.dispatchEvent(new KeyboardEvent('keydown', {code: 'Space', key: ' ', bubbles: true})); true")
    time.sleep(0.3)
    check("    Space keys nothing while it is open", keyings(n1), [])
    b.js("document.querySelector('dialog.keys-card').close()")
    frame_js("document.querySelector('#btn-arm').click()")
    frame_wait("document.querySelector('#btn-arm').getAttribute('aria-checked') === 'false'", 5)

    # 2. 1300 -> 1099 -> 390 -> 1300: the same frame, draft and audio.
    x, y = b.js("(() => { const r = document.querySelector('#rig-bar .rb-rig.focus .rb-listen').getBoundingClientRect(); "
                "return [r.x + r.width / 2, r.y + r.height / 2]; })()")
    for t in ("mousePressed", "mouseReleased"):         # a real click: the audio needs a user gesture
        b.call("Input.dispatchMouseEvent", type=t, x=x, y=y, button="left", clickCount=1)
    check("2. the bar's Listen runs the frame's audio", frame_wait("rrFrame.listening() && audio.ctx.state === 'running'", 10), True)
    frame_js("window.__widthMarker = 'kept'; true")
    b.js("(() => { const c = document.querySelector('#view-addon-qso .qso-f[data-k=\"comment\"]'); "
         "c.value = 'good signal, 2 el yagi'; c.dispatchEvent(new Event('input', {bubbles: true})); })()")
    nf, ns = len(frame_js("window.__sent")), len(b.js("window.__sent"))
    resize(1099)
    check("  1099 x 1000: two, the radio and the log entry; the switcher with Radio",
          state("two", ["radio", "qso"]), ["two", ["radio", "qso"], ["Radio*", "QSO*", "Map"]])
    check("  the Radio button names the radio",
          b.js("document.querySelector('#op-switch [data-sw=\"radio\"]').getAttribute('aria-label')"), "Radio: the IC-7300")
    check("  the route stays and Operate is still in the bar",
          (b.js("location.hash"), b.js("!!document.querySelector('#st-nav [href^=\"#/operate\"]')")), ("#/operate/phone", True))
    resize(390, 800)
    check("  390 x 800: one, the log entry", state("one", ["qso"]), ["one", ["qso"], ["Radio", "QSO*", "Map"]])
    # The phone's bar (2026-12-12, UX build PR 6a): Operate is a destination
    # on it, marked as the one open; it was only in More.
    check("  the phone's bar has Operate, on",
          b.js("[...document.querySelectorAll('#st-bottom > *')].map((e) => e.firstChild.textContent.trim() + (e.classList.contains('on') ? '*' : ''))"),
          ["Shack", "Radio", "Operate*", "More"])

    # 3. At 390: Radio, then back, by keyboard.
    b.js("document.querySelector('#op-switch [data-sw=\"radio\"]').focus()")
    press("Enter")
    check("3. Enter on Radio: the radio pane alone", state("one", ["radio"]), ["one", ["radio"], ["Radio*", "QSO", "Map"]])
    check("  focus stays on Radio", b.js("document.activeElement?.dataset?.sw"), "radio")
    check("  the radio pane fills the window's width",
          b.js("Math.round(document.querySelector('#view-radio').getBoundingClientRect().width) >= 340"), True)
    check("  Radio is not kept across visits", b.js("localStorage.getItem('ic7300.operate.tab.phone')"), None)
    b.js("document.querySelector('#op-switch [data-sw=\"map\"]').focus()")
    press("Space")
    check("  Space on Map: the Map alone, kept for Phone", (state("one", ["map"])[1], b.js("localStorage.getItem('ic7300.operate.tab.phone')")),
          (["map"], '"map"'))
    b.js("document.querySelector('#op-switch [data-sw=\"qso\"]').focus()")
    press("Space")
    check("  Space on QSO: the log entry back, its draft as typed",
          (state("one", ["qso"])[1], b.js("document.querySelector('#view-addon-qso .qso-f[data-k=\"comment\"]').value")),
          (["qso"], "good signal, 2 el yagi"))
    resize(1300)
    check("  1300 x 1000: stacked again, no switcher", state("stack", ["radio", "qso", "map"]), ["stack", ["radio", "qso", "map"], None])
    check("  the same frame document throughout", frame_js("window.__widthMarker"), "kept")
    check("  the draft is the same text",
          b.js("document.querySelector('#view-addon-qso .qso-f[data-k=\"comment\"]').value"), "good signal, 2 el yagi")
    check("  still listening, and audio still arrives",
          (frame_js("rrFrame.listening() && audio.ctx.state"), frame_wait("audio.level > 0", 5)), ("running", True))
    check("  nothing went to the radio from the frame or the station page meanwhile",
          (radio_cmds(frame_js(f"window.__sent.slice({nf})")), radio_cmds(b.js(f"window.__sent.slice({ns})"))), ([], []))
    check("  and no add-on command", b.js("window.__addonSent.filter((m) => m.do !== 'lookup').length"), 0)

    # 5. (Companion, 2026-12-19) PTT held in the radio pane, then Companion:
    # the radio pane goes and its blur releases PTT, as in 1.
    frame_js("document.querySelector('#btn-arm').click()")
    frame_wait("document.querySelector('#btn-arm').getAttribute('aria-checked') === 'true'", 5)
    b.js(f"{FRAME}.focus()")
    frame_js("document.activeElement && document.activeElement.blur(); window.focus(); true")
    n5 = len(frame_js("window.__sent"))
    key("Space", "keyDown")
    keyed = frame_wait("document.body.classList.contains('tx')", 5)
    b.js("location.hash = '#/home/companion'")
    b.wait("!document.querySelector('#view-companion').hidden", 5)
    released = frame_wait("!document.body.classList.contains('tx')", 5)
    key("Space", "keyUp")
    time.sleep(0.3)
    check("5. PTT held, then Companion: released (set tx false), the radio receiving",
          (keyed, released, [m["v"] for m in radio_cmds(frame_js(f"window.__sent.slice({n5})")) if m["k"] == "tx"]),
          (True, True, [True, False]))
    check("  Companion shows the radio's spectrum, receiving", (
        b.wait("document.querySelector('#view-companion [data-k=phase]')?.textContent === 'RX'", 5) and True,
        b.wait("!!document.querySelector('#view-companion .cp-scope-slot canvas.mc-scope')", 10) and True), (True, True))
    frame_js("document.querySelector('#btn-arm').click()")
    frame_wait("document.querySelector('#btn-arm').getAttribute('aria-checked') === 'false'", 5)

    # 6. 20 round trips Companion -> Shack -> Wall -> Operate: the same frame,
    # draft and Listen; one spectrum canvas for the one radio; nothing sent.
    nf, ns = len(frame_js("window.__sent")), len(b.js("window.__sent"))
    canvases = set()
    # In stacked Phone the optional switcher/band strip (#view-operate)
    # is hidden. Wait for the actual panes and fail a missed transition.
    phone_ready = f"JSON.stringify({STATE}) === JSON.stringify(['stack', ['radio', 'qso', 'map'], null])"
    for trip in range(20):
        for h, ready in (("#/home/companion", f"{SHOWN}(document.querySelector('#view-companion'))"),
                         ("#/home", f"{SHOWN}(document.querySelector('#view-home'))"),
                         ("#/wall", "document.body.classList.contains('wall')"),
                         ("#/operate/phone", phone_ready)):
            b.js(f"location.hash = {json.dumps(h)}")
            assert b.wait(ready, 5) is True, f"trip {trip + 1}: {h} never became visible"
            canvases.add(b.js("document.querySelectorAll('canvas.mc-scope').length"))
    check("6. 20 round trips: one spectrum canvas throughout", sorted(canvases), [1])
    check("  the same frame, the same draft, still listening",
          (frame_js("window.__widthMarker"),
           b.js("document.querySelector('#view-addon-qso .qso-f[data-k=\"comment\"]').value"),
           frame_js("rrFrame.listening() && audio.ctx.state")),
          ("kept", "good signal, 2 el yagi", "running"))
    check("  nothing went to the radio meanwhile",
          (radio_cmds(frame_js(f"window.__sent.slice({nf})")), radio_cmds(b.js(f"window.__sent.slice({ns})"))), ([], []))

    # 7. (Slice 05, 2026-12-19) FT8 at 1366 x 700, default 2D, Controls
    # closed: the waterfall is on screen. The plan's measure: the CSS pixels
    # of #waterfall inside the frame, its scroll containers and the window.
    b.js("addons.hello(%s, %s)" % (json.dumps(ADDONS + [ROSTER]), json.dumps({"qso": QSO, "map": MAP, "roster": {"roster": FT8}})))
    b.wait("document.querySelectorAll('#view-addon-roster .rs-row').length === %d" % len(FT8["rows"]), 15)
    b.js("location.hash = '#/operate/digital'")
    resize(1366, 700)
    b.wait("document.querySelector('.st-main').dataset.opLayout === 'two'", 8)
    time.sleep(1.5)                     # the layout settles; scope rows keep arriving
    frame_js("document.querySelector('.grid').scrollTop = 0; true")   # a fresh look: earlier steps scrolled the pane
    time.sleep(0.3)
    check("7. FT8 at 1366 x 700: Controls closed, default 2D",
          (frame_js("document.documentElement.classList.contains('pane-open')"), frame_js("!!scope.d3?.on")), (False, False))
    wf = b.js(WF_VISIBLE)
    check("  at least 80 CSS px of waterfall on screen", (wf >= 80, round(wf)), (True, round(wf)))
    check("  PO, SWR and ALC: each value on one line, each peak whole", frame_js(
        "[...document.querySelectorAll('.tx-meters .tm')].map((m) => { const v = m.querySelector('.tv'), p = m.querySelector('.tp'); "
        "return v.getBoundingClientRect().height <= parseFloat(getComputedStyle(v).fontSize) * 1.5 && p.scrollWidth <= p.clientWidth + 1; })"), [True, True, True])
    check("  and the spectrum above it, on screen", frame_js(
        "(() => { const r = document.querySelector('#spectrum').getBoundingClientRect(); return r.height > 20 && r.top >= 0 && r.bottom <= innerHeight; })()"), True)
    check("  the pane switch and the folded band strip share the mode tabs' row",
          b.js("(() => { const r = (q) => document.querySelector(q).getBoundingClientRect(), n = r('#st-subnav'), s = r('#op-switch'), k = r('#op-bandchip'); "
               "return [s.top < n.bottom && n.top < s.bottom, k.top < s.bottom && s.top < k.bottom && k.left >= s.right, document.querySelector('#op-bands').hidden]; })()"), [True, True, True])
    check("  PO, SWR and ALC still on screen, with their values",
          frame_js("[...document.querySelectorAll('.tx-meters .tv')].map((e) => { const r = e.getBoundingClientRect(); "
                   "return r.height > 0 && r.bottom <= innerHeight && getComputedStyle(e).visibility !== 'hidden'; })"), [True, True, True])

    # 8. At 390 x 844 the first full callsign row ends at or above y = 422:
    # Operate as the phone's bar opens it (Auto, no mode sub-row: the plan's
    # baseline; an explicit FT8 pick adds the mode row above).
    b.js("location.hash = '#/operate'")
    resize(390, 844)
    b.wait("document.querySelector('.st-main').dataset.opLayout === 'one'", 8)
    b.js("document.querySelector('#op-switch [data-sw=\"roster\"]')?.click()")
    time.sleep(0.8)
    row = b.js(FIRST_ROW)
    check("  the band chips: one row, every band there, the band being decoded in view", b.js(
        "(() => { const r = document.querySelector('#op-bands .bs-cells'), c = [...r.querySelectorAll('.bs-cell')], cur = r.querySelector('.bs-decoding'); "
        "const tops = new Set(c.map((e) => Math.round(e.getBoundingClientRect().top))); const a = cur.getBoundingClientRect(), b = r.getBoundingClientRect(); "
        "return [tops.size, c.length >= 10, a.left >= b.left && a.right <= b.right]; })()"), [1, True, True])
    check("8. 390 x 844: the first callsign row ends at y <= 422", (row is not None and 0 < row <= 422, row), (True, row))
    check("  the filters are one labelled control, with how many are on",
          b.js("(() => { const s = document.querySelector('#view-addon-roster .rs-filters > summary'); return s ? s.textContent.trim() : null; })()"),
          "Filters")
    check("  Reply asks JTDX to answer, still said",
          "Reply asks JTDX to answer" in (b.js("document.querySelector('#view-addon-roster .rs-hint')?.textContent") or ""), True)

    # 9 and 10. Panels, and the laptop's height (2026-12-22).
    BOX = "((q) => { const e = document.querySelector(q); if (!e || !e.getClientRects().length) return null; const r = e.getBoundingClientRect(); return [Math.round(r.left), Math.round(r.right), Math.round(r.top), Math.round(r.bottom)]; })"
    def tick(k):
        b.js("document.querySelector('#op-menu').hidden && document.querySelector('#op-panels').click()")
        b.js(f"document.querySelector('#op-menu [data-k={json.dumps(k)}]').click()")
    def shown():
        return [v for v in ("radio", "addon-roster", "addon-map") if b.js(f"{SHOWN}(document.querySelector('#view-{v}'))")]
    def full(n):          # the panes on screen reach across the window and don't overlap
        return b.js("(() => { const r = [...document.querySelectorAll('.st-main > .st-view:not([hidden]):not(#view-operate)')].map((e) => e.getBoundingClientRect()).sort((a, b) => a.left - b.left); "
                    "return r.length === %d && r[0].left <= 13 && r.at(-1).right >= innerWidth - 13 && r.every((x, i) => !i || x.left >= r[i - 1].right); })()" % n)
    b.js("location.hash = '#/operate/digital'")
    # 1120 and 900 are widths where ON AIR used to take a line of its own.
    for w, h in ((1366, 700), (1536, 800), (1120, 700), (900, 700), (1280, 660)):
        resize(w, h)
        b.wait("document.querySelector('.st-main').dataset.opLayout === '%s'" % ("wide" if w >= 1500 else "two"), 8)
        time.sleep(0.8)
        frame_js("document.querySelector('.grid').scrollTop = 0; true")
        ptt = frame_js("['#btn-arm', '#ptt'].map((q) => { const r = document.querySelector(q).getBoundingClientRect(); return r.height > 20 && r.top >= 0 && r.bottom <= innerHeight; })")
        check(f"10. {w} x {h}: the arm switch and PTT are in the pane", ptt, [True, True])
        # All the badges at once, as on the air in FT8 with an app holding the
        # radio: none of them over the frequency, nothing cut off, and ON AIR
        # coming and going doesn't move the pane.
        fit = frame_js("(() => { const q = (s) => document.querySelector(s), ids = ['#b-data', '#b-split', '#b-tx', '#b-hold'], was = ids.map((i) => q(i).hidden); "
                       "ids.forEach((i) => { q(i).hidden = false; }); const R = (e) => e.getBoundingClientRect(), p = R(q('.vfo')); "
                       "const f = [...q('#freq').querySelectorAll('*')].map(R).filter((r) => r.width), c = [...document.querySelectorAll('.vfo-head .badge, #btn-lock')].map(R).filter((r) => r.width); "
                       "const over = c.filter((x) => f.some((y) => x.left < y.right && y.left < x.right && x.top < y.bottom && y.top < x.bottom)).length; "
                       "const inside = c.every((r) => r.left >= p.left && r.right <= p.right); q('#b-tx').hidden = true; const h = R(q('.vfo')).height; "
                       "ids.forEach((i, k) => { q(i).hidden = was[k]; }); return [f.length > 6, c.length >= 6, over, inside, Math.abs(h - p.height) < 1]; })()")
        check("  every badge shown: none over the frequency, all in the pane, ON AIR moves nothing", fit, [True, True, 0, True, True])
        if w < 1500:
            top = b.js(f"{BOX}('#view-radio')")[2]
            check("  the panes start higher than 211 px", (top < 180, top), (True, top))
            chip = b.js("[document.querySelector('#op-bandchip').hidden, document.querySelector('#op-bands').hidden, document.querySelector('#op-bandchip').textContent.length > 4]")
            check("  the band strip is one chip", chip, [False, True, True])
    b.js("document.querySelector('#op-bandchip').click()")
    check("  the chip opens the strip, and folds it", (b.js(f"{SHOWN}(document.querySelector('#op-bands'))"),
          b.js("(document.querySelector('#op-bandchip').click(), document.querySelector('#op-bands').hidden)")), (True, True))
    for w, h in ((1920, 1000), (1366, 700), (1536, 800), (1280, 660)):
        resize(w, h)
        time.sleep(0.4)
        tick("radio")
        check(f"9. {w} x {h}: the radio pane hidden, the Roster and the Map fill the width", (shown(), full(2)), (["addon-roster", "addon-map"], True))
        tick("map")
        check("  then the Map: the Roster alone, and it can't go", (shown(), full(1), b.js("document.querySelector('#op-menu [data-k=roster]').disabled")), (["addon-roster"], True, True))
        b.js("document.querySelector('#op-menu [data-k=undo]').click()")
        check("  Undo brings the Map back", shown(), ["addon-roster", "addon-map"])
        b.js("document.querySelector('#op-menu [data-k=reset]').click()")
        check("  Reset: as it came", (b.js("document.querySelector('#op-panels').textContent"), b.js("document.querySelector('.st-main').classList.contains('op-custom')")), ("Panels", False))
    resize(1920, 1000)
    # The Map's controls are one line in a third of a wide window (2026-12-22:
    # they were five, about 165 px); Layers and Key open under it.
    BAR = ("(() => { const m = document.querySelector('#view-addon-map .rm-bar'), v = (q) => getComputedStyle(m.querySelector(q)).display !== 'none'; "
           "return [m.getBoundingClientRect().height <= 40, m.scrollWidth <= m.clientWidth, v('.rm-layers'), v('.rm-key')]; })()")
    b.wait("document.querySelector('#view-addon-map .rm-bar').getBoundingClientRect().height > 0", 5)
    print("     map bar:", b.js("(() => { const m = document.querySelector('#view-addon-map .rm-bar'), r = m.getBoundingClientRect(); return [r.width, r.height, document.querySelector('#view-addon-map').hidden]; })()"))
    check("  the Map's bar is one line at 1920", b.js(BAR), [True, True, False, False])
    b.js("document.querySelector('#view-addon-map [data-fold=\"layers\"]').click()")
    check("    Layers opens under it", b.js(BAR), [False, True, True, False])
    b.js("document.querySelector('#view-addon-map [data-fold=\"layers\"]').click()")
    check("  the Roster beside it has the entity and Need, inside its pane",
          b.js("(() => { const t = document.querySelector('#view-addon-roster .rs-t'), v = (q) => getComputedStyle(t.querySelector(q)).display !== 'none'; "
               "return [v('td.rs-c-entity'), v('td.rs-need'), t.scrollWidth <= t.parentElement.clientWidth]; })()"), [True, True, True])
    b.js("document.querySelector('#view-addon-map .op-hide').click()")
    check("  the X on the Map hides it, and Panels has the focus and says so", (shown(), b.js("document.activeElement.id"), b.js("document.activeElement.textContent"), full(2)),
          (["radio", "addon-roster"], "op-panels", "Panels \u00b7 1 hidden", True))
    for k in ("radio.meters", "radio.scope", "radio.bandmode"):
        tick(k)
    check("  the radio pane's parts go; the dial, STOP TX, arm and PTT stay",
          frame_js("['.meters', '.scope', '.bandmode', '.vfo', '#tx-stop', '#btn-arm', '#ptt'].map((q) => document.querySelector(q).getClientRects().length > 0)"),
          [False, False, False, True, True, True, True])
    check("  Phone keeps its own list", b.js("[localStorage.getItem('ic7300.operate.hidden.digital') !== null, localStorage.getItem('ic7300.operate.hidden.phone')]"), [True, None])

    # PTT held, then the radio pane's own X (its click is a script's: the key stays down).
    frame_js("document.querySelector('#btn-arm').click()")
    frame_wait("document.querySelector('#btn-arm').getAttribute('aria-checked') === 'true'", 5)
    b.js(f"{FRAME}.focus()")
    frame_js("document.activeElement && document.activeElement.blur(); window.focus(); true")
    key("Space", "keyDown")
    keyed = frame_wait("document.body.classList.contains('tx')", 5)
    frame_js("document.querySelector('#pane-hide').click()")
    released = frame_wait("!document.body.classList.contains('tx')", 5)
    key("Space", "keyUp")
    check("  PTT held when the radio pane is hidden: released", (keyed, released, shown()), (True, True, ["addon-roster"]))
    STOP = ("(() => { const e = document.querySelector('#rig-bar .rb-stop-btn'), r = e.getBoundingClientRect(); "
            "return [!e.disabled, r.width > 40 && r.right <= innerWidth && r.bottom <= innerHeight, e.contains(document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2))]; })()")
    for w, h in ((1920, 1000), (1366, 700), (1280, 660), (390, 844)):
        resize(w, h)
        time.sleep(0.3)
        check(f"  everything hidden that can be, {w} x {h}: STOP TX on screen, on top, enabled", b.js(STOP), [True, True, True])
    resize(1366, 700)
    frame_js("window.__stops = 0; true")
    b.js("document.querySelector('#rig-bar .rb-stop-btn').click()")
    check("  and it stops: the radio latches STOP TX", frame_wait("document.body.classList.contains('tx-stopped')", 8), True)

    b.goto(f"http://127.0.0.1:{WEB}/?r=2#/home")
    b.wait("typeof addons === 'object' && document.querySelectorAll('#rig-bar .rb-rig').length > 0", 20)
    b.js("addons.hello(%s, %s)" % (json.dumps(ADDONS + [ROSTER]), json.dumps({"qso": QSO, "map": MAP, "roster": {"roster": FT8}})))
    b.js("location.hash = '#/operate/digital'")
    b.wait(f"{SHOWN}(document.querySelector('#view-addon-roster'))", 10)
    check("  a reload keeps the list", shown(), ["addon-roster"])
finally:
    b.close()
    stop(front)
    stop(ic)
    if fails:
        for n in ("ic7300", "station"):
            lp = os.path.join(TMP, f"{n}.log")
            if os.path.exists(lp):
                print(f"--- {n}.log\n" + open(lp).read()[-1200:])
    shutil.rmtree(TMP, ignore_errors=True)

print("\nPASS" if not fails else f"\n{fails} FAILED")
sys.exit(1 if fails else 0)
