"""The bell (2026-11-29): what needs the operator, on every view of the
station page, in headless Chromium.

Two simulated radios behind station.py. The add-ons' page scripts are the
real ones (CW, Imaging); their server side is not run: the test hands the
registry their list and snapshots as the station's hello would. Imaging's
tab() is then replaced by one whose `needs` the test sets, to stand for an
add-on with unread messages. The browser reaches no network. Nothing
transmits: the only thing sent to a radio is the bar's STOP TX and the
test's own Resume. Checks:
  1. quiet: the bell is on every view with no count, the title has nothing
     in front, its panel says nothing needs you and lists no notices
  2. an add-on with something for the operator (needs): the bell counts it
     and rings, the title carries the count, the Shack's chip says the same,
     and the panel's line goes to its tab
  3. a count is not an alert: the CW tab's two signals decoding are small
     text beside its name, not a badge, and not in the bell or the chips
  4. a warning toast is kept: still on screen after five seconds (an info
     one is gone), listed under the bell with its time; with nothing else in
     the list the bell shows a dot until its panel has been opened
  5. a radio whose server goes away while the page watches: the bell says it
     went offline, from another view; back, the line goes
  6. STOP TX from the bar: the bell names each stopped radio until resumed
  7. desktop alerts are off until switched on in the panel; on, something
     new while the page is hidden makes one notification, in the page's own
     words; while the page is in front, none
  8. the station gone: after the grace the bell is the alarm, and says what
     is on screen is not current

    python3 tests/attention_page_test.py [screenshot-dir]
"""
import asyncio
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time

import aiohttp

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
SHOTS = sys.argv[1] if len(sys.argv) > 1 else None
TMP = tempfile.mkdtemp(prefix="attention-page-")

fp = testkit.free_port
WEB, SHARED, CDP = fp(), fp(), fp()
IC = {"web": fp(), "rigctl": fp(), "lane": fp()}
G90 = {"web": fp(), "rigctl": fp(), "lane": fp()}
fails = 0


def check(name, got, want):
    global fails
    ok = got == want
    fails += not ok
    print(f"{'ok  ' if ok else 'FAIL'}  {name:70} got {got!r}" + ("" if ok else f" want {want!r}"), flush=True)


def _answers(port):
    try:
        socket.create_connection(("127.0.0.1", port), timeout=0.2).close()
        return True
    except OSError:
        return False


def radio(rig, p):
    return subprocess.Popen(
        [sys.executable, "server.py", "--sim", "--rig", rig, "--host", "127.0.0.1",
         "--listen", str(p["web"]), "--rigctl-host", "127.0.0.1", "--rigctl-port", str(p["rigctl"]),
         "--winlink-rigctl-port", str(p["lane"]), "--addons-state", ""],
        cwd=ROOT, stdout=open(os.path.join(TMP, f"{rig}.log"), "a"), stderr=subprocess.STDOUT)


def stop(proc):
    proc.terminate()
    try:
        proc.wait(10)
    except subprocess.TimeoutExpired:
        proc.kill()


def resume(p):
    """Resume a latched radio from a second page (a fresh socket to its own server)."""
    async def go():
        async with aiohttp.ClientSession() as s, s.ws_connect(f"http://127.0.0.1:{p['web']}/ws") as ws:
            await ws.receive(timeout=5)
            await ws.send_str(json.dumps({"t": "tx_resume"}))
            await asyncio.sleep(0.3)
    asyncio.run(go())


cfg = {"name": "Test Station",
       "radios": [{"id": "ic7300", "name": "IC-7300", **IC}, {"id": "g90", "name": "G90", **G90}],
       "addons_state": os.path.join(TMP, "addons.json")}
cfg_path = os.path.join(TMP, "station.json")
with open(cfg_path, "w") as f:
    json.dump(cfg, f)


def ch(i, rf):
    return {"id": i, "hz": 700.0, "rf": rf, "wpm": 22.0, "snr_db": 18.0, "keyed": False, "credible": True,
            "quality": 0.95, "text": "TEST DE N9ABC", "calls": ["N9ABC"], "de": "N9ABC", "cq": False}


CW = {"radio": "IC-7300", "radio_id": "ic7300", "listening": True, "error": None, "scope_error": None, "scope": False,
      "cw_pitch": 600, "channels": [ch(1, 7_030_100), ch(2, 7_031_400)], "received": [], "activity": [],
      "dial": {"freq": 7_030_000, "mode": "CW"}, "log": [], "tx": None, "queue": [], "repeat": None, "radio_cw": {"wired": True}}
IMAGING = {"listening": True, "error": None, "decoders": {}, "images": []}
ADDONS = [{"name": n, "label": lab, "title": lab, "group": "tools", "css": True, "on": True, "error": None}
          for n, lab in (("cw", "CW"), ("imaging", "Imaging"))]

# The bell as the page shows it.
BELL = ("(() => { const b = document.querySelector('#st-bell'), n = b.querySelector('.st-bell-n'); "
        "return {shown: !!b && !b.closest('[hidden]') && b.getBoundingClientRect().width > 0, n: n.hidden ? '' : n.textContent, "
        "level: b.dataset.level || '', dot: b.classList.contains('dot'), ring: b.classList.contains('ring'), title: document.title}; })()")
PANEL = ("(() => { const p = document.querySelector('#st-bell-pop'); return {open: !p.hidden, "
         "items: [...p.querySelectorAll('.sb-item')].map((e) => [e.textContent, e.getAttribute('href'), e.className.replace('sb-item ', '')]), "
         "notes: [...p.querySelectorAll('.sb-note span')].map((e) => e.textContent), "
         "clear: [...p.querySelectorAll('.sb-clear')].map((e) => e.textContent), "
         "desktop: p.querySelector('.sb-desktop')?.textContent}; })()")
CHIPS = "[...document.querySelectorAll('#mc-needs .mc-need:not(.off)')].map((e) => e.textContent)"


def bell(**want):
    """Wait until the bell shows `want` (its keys only); returns what it shows."""
    cond = " && ".join(f"b[{json.dumps(k)}] === {json.dumps(v)}" for k, v in want.items())
    b.wait(f"(() => {{ const b = {BELL}; return {cond or 'true'}; }})()", 10)
    return b.js(BELL)


def needs(n):
    """Imaging's stand-in says it has n things for the operator; an add-on event tells the page."""
    b.js(f"window.__needs = {n}; addons.event({{t: 'addon', addon: 'imaging', event: 'status'}})")


def shot(name):
    # The viewport only: Browser.screenshot captures beyond it, which resizes
    # the page for a moment, and the panel closes on a resize.
    if SHOTS:
        import base64
        r = b.call("Page.captureScreenshot", format="png")
        with open(os.path.join(SHOTS, f"attention-{name}.png"), "wb") as f:
            f.write(base64.b64decode(r["result"]["data"]))


ic = radio("ic7300", IC)
g90 = radio("g90", G90)
front = subprocess.Popen([sys.executable, "station.py", "--config", cfg_path, "--listen", str(WEB),
                          "--rigctl-port", str(SHARED)], cwd=ROOT,
                         stdout=open(os.path.join(TMP, "station.log"), "w"), stderr=subprocess.STDOUT)
b = Browser(CHROME, CDP, size="1500,1000")
try:
    for n, port in (("ic7300", IC["web"]), ("g90", G90["web"]), ("station", WEB)):
        assert testkit.wait_for(lambda: _answers(port), 60, 0.1), f"{n} did not start"
    b.call("Network.enable")
    b.call("Network.setBlockedURLs", urls=["https://*"])
    b.goto(f"http://127.0.0.1:{WEB}/#/home")
    b.js("localStorage.setItem('rr-focus', 'ic7300')")
    b.goto(f"http://127.0.0.1:{WEB}/?r=1#/home")
    assert b.wait("document.querySelectorAll('#rig-bar .rb-rig').length === 2 && "
                  "/^\\d+\\.\\d{3}\\.\\d{3}$/.test(document.querySelector('#rig-bar .rb-rig.focus .rb-f')?.textContent || '')", 30), \
        "the rig bar never showed the radios"
    # Records what the page sends on any socket, by message type.
    b.js("(() => { window.__sent = []; const o = WebSocket.prototype.send; WebSocket.prototype.send = function (d) { "
         "try { const m = JSON.parse(d); window.__sent.push(m.t + (m.k ? ':' + m.k : '')); } catch {} return o.call(this, d); }; })()")
    b.js("""(() => {
      const real = window.send;
      window.send = (m) => { if (m && m.t === 'addon') return; real(m); };
      addons.hello(%s, %s);
    })()""" % (json.dumps(ADDONS), json.dumps({"cw": CW, "imaging": IMAGING})))
    assert b.wait("!!document.querySelector('#view-addon-cw .cw-headcard') && !!document.querySelector('#view-addon-imaging .addon-body')", 15), \
        "the add-ons' page scripts never loaded"
    # Imaging's stand-in: an add-on whose tab() says how many things need the operator.
    b.js("window.__needs = 0; addons.register('imaging', {tab: () => ({dot: 'ok', needs: window.__needs, badge: window.__needs || ''}), "
         "card: () => ({state: 'on', lines: []})})")

    # 1. Quiet.
    q = bell(n="")
    check("1. quiet: the bell is shown with no count, no level, the title bare",
          (q["shown"], q["n"], q["level"], q["dot"], q["title"]), (True, "", "", False, "Shack · Test Station"))
    seen = []
    for r in ("ic7300", "cw", "modules", "home"):
        b.js(f"location.hash = '#/{r}'")
        b.wait(f"location.hash === '#/{r}' || location.hash === '#/home'", 5)
        seen.append(b.js(BELL)["shown"])
    check("  it is on every view (a radio, an add-on, Modules, the Shack)", seen, [True] * 4)
    b.js("document.querySelector('#st-bell').click()")
    p = b.js(PANEL)
    check("  its panel: nothing needs you, no notices, desktop alerts off",
          (p["open"], p["items"], p["clear"], p["desktop"]), (True, [], ["Nothing needs you", "None since this page opened"], "Desktop alerts off"))
    b.js("document.body.click()")
    check("  a click elsewhere closes it", b.js(PANEL)["open"], False)

    # 3 (before 2, while nothing else is in the list). A count is not an alert.
    check("3. the CW tab's two signals decoding: small text beside its name, no badge",
          # Its own entry in a menu, not a group's button; under Tools, or in
          # Operate where a station's bar has CW as a mode.
          b.js("(() => { const a = document.querySelector('#st-nav .st-menu :is(a[href=\"#/cw\"], a[href=\"#/operate/cw\"])');\n"
               "return [a?.querySelector('small')?.textContent, !!a?.querySelector('.st-badge')]; })()"), ["2", False])
    check("  no group badge for it, nothing in the bell, no chip on the Shack",
          (b.js("!!document.querySelector('#st-nav .st-group-tab .st-badge')"), b.js(BELL)["n"], b.js(CHIPS)), (False, "", []))

    # 2. An add-on with something for the operator.
    needs(2)
    q = bell(n="1")
    check("2. an add-on's needs: the bell counts one thing, coloured as a message, and rings",
          (q["n"], q["level"], q["ring"]), ("1", "hot", True))
    b.wait(f"{CHIPS}.length === 1", 5)          # the Shack redraws at most three times a second
    check("  the title carries the count; the Shack's chip says the same",
          (q["title"], b.js(CHIPS)), ("(1) Shack · Test Station", ["2 new on Imaging"]))
    check("  its tab's badge is the number, and its group's",
          b.js("[...document.querySelectorAll('#st-nav .st-badge')].map((e) => e.textContent).filter((t, i, l) => l.indexOf(t) === i)"), ["2"])
    b.js("location.hash = '#/ic7300'")
    b.wait("location.hash === '#/ic7300'", 5)
    q = bell(n="1")
    check("  on another view too, with that view's title", (q["n"], q["title"]), ("1", "(1) IC-7300 · Test Station"))
    b.js("document.querySelector('#st-bell').click()")
    check("  the panel's line names it and goes to its tab", b.js(PANEL)["items"], [["2 new on Imaging", "#/imaging", "hot"]])
    shot("panel")
    b.js("document.querySelector('#st-bell-pop .sb-item').click()")
    check("  a click on it opens that tab and closes the panel",
          (b.wait("location.hash === '#/imaging' && location.hash", 5), b.js(PANEL)["open"]), ("#/imaging", False))
    needs(0)
    q = bell(n="")
    check("  dealt with: the count goes, and the title's", (q["n"], q["level"], q["title"]), ("", "", "Imaging · Test Station"))

    # 4. Notices are kept.
    b.js("toast('An ordinary notice'); toast('Refused: tuning is locked', 'warn')")
    q = bell(dot=True)
    check("4. a warning shown: a dot on the bell, no count", (q["dot"], q["n"], q["level"]), (True, "", "note"))
    time.sleep(5.2)
    check("  five seconds on, the warning is still on screen and the ordinary one is gone",
          b.js("[...document.querySelectorAll('#toasts .toast:not(.out)')].map((t) => t.textContent)"), ["Refused: tuning is locked"])
    b.js("document.querySelector('#st-bell').click()")
    p = b.js(PANEL)
    check("  both are listed under the bell, the newest first, the warning marked",
          (p["notes"], b.js("[...document.querySelectorAll('#st-bell-pop .sb-note')].map((e) => e.classList.contains('warn'))"),
           b.js("/^\\d\\d:\\d\\d:\\d\\d$/.test(document.querySelector('#st-bell-pop .sb-note time').textContent)")),
          (["Refused: tuning is locked", "An ordinary notice"], [True, False], True))
    b.js("document.dispatchEvent(new KeyboardEvent('keydown', {key: 'Escape'}))")
    q = bell(dot=False)
    check("  Escape closes the panel; read, the dot goes", (b.js(PANEL)["open"], q["dot"], q["level"]), (False, False, ""))

    # 5. A radio's server goes away while the page watches.
    b.js("document.querySelector('#st-bell').classList.remove('ring')")
    stop(g90)
    q = bell(n="1", level="warn")
    b.js("document.querySelector('#st-bell').click()")
    check("5. the G90's server gone: the bell says it went offline, from the Imaging tab, and rings",
          (q["n"], q["level"], q["ring"], b.js(PANEL)["items"]), ("1", "warn", True, [["G90 went offline", None, "warn"]]))
    b.js("document.body.click()")
    g90 = radio("g90", G90)
    q = bell(n="")
    check("  back: the line goes", (q["n"], q["level"]), ("", ""))

    # 6. STOP TX from the bar.
    b.wait("document.querySelectorAll('#rig-bar .rb-rig:not(.off)').length === 2", 15)
    b.js("document.querySelector('#rig-bar .rb-stop-btn').click()")
    q = bell(n="2", level="warn")
    b.js("document.querySelector('#st-bell').click()")
    check("6. STOP TX: the bell names each stopped radio",
          (q["n"], sorted(i[0] for i in b.js(PANEL)["items"])),
          ("2", ["G90: TX stopped (resume it on its page)", "IC-7300: TX stopped (resume it on its page)"]))
    b.js("document.body.click()")
    resume(IC)
    resume(G90)
    q = bell(n="")
    check("  resumed: nothing in the list", (q["n"], q["level"]), ("", ""))

    # 7. Desktop alerts.
    b.js("window.__notes = []; window.Notification = class { constructor(t, o) { window.__notes.push([t, o.body]); } "
         "static requestPermission() { return Promise.resolve('granted'); } close() {} }; window.Notification.permission = 'granted'; "
         "window.__hidden = true; Object.defineProperty(document, 'hidden', {configurable: true, get: () => window.__hidden});")
    needs(1)
    bell(n="1")
    check("7. desktop alerts are off until asked for: something new while hidden makes none", b.js("window.__notes"), [])
    needs(0)
    bell(n="")
    b.js("document.querySelector('#st-bell').click()")
    b.js("document.querySelector('#st-bell-pop .sb-desktop').click()")
    on = b.wait("document.querySelector('#st-bell-pop .sb-desktop')?.textContent === 'Desktop alerts on'", 5)
    check("  switched on in the panel (kept for the next visit)", (bool(on), b.js("localStorage.getItem('rr-alerts-desktop')")), (True, "1"))
    b.js("document.body.click()")
    needs(3)
    bell(n="1")
    check("  on, and the page hidden: one notification, in the page's own words",
          b.js("window.__notes"), [["Test Station · Ranch Radio", "3 new on Imaging"]])
    needs(0)
    bell(n="")
    b.js("window.__hidden = false; window.__notes = []")
    needs(1)
    bell(n="1")
    check("  the page in front: none", b.js("window.__notes"), [])
    needs(0)
    bell(n="")

    # N (before the station goes). What this page sent the radios.
    sent = b.js("window.__sent")
    check("N. nothing went to a radio but the bar's STOP TX",
          sorted({t for t in sent if t.startswith("set") or t in ("ptt", "tx_stop", "tx_resume", "winlink_arm")}), ["tx_stop"])

    # 8. The station gone.
    stop(front)
    q = bell(level="alarm")
    b.js("document.querySelector('#st-bell').click()")
    items = b.js(PANEL)["items"]
    check("8. the station gone: the bell is the alarm and says the page is not current",
          (q["level"], q["title"].startswith("("), [i for i in items if i[2] == "alarm"]),
          ("alarm", True, [["No link to the station: what this page shows is not current", None, "alarm"]]))
    shot("alarm")
finally:
    b.close()
    for proc in (front, ic, g90):
        if proc.poll() is None:
            stop(proc)
    if fails:
        for n in ("ic7300", "g90", "station"):
            lp = os.path.join(TMP, f"{n}.log")
            if os.path.exists(lp):
                print(f"--- {n}.log\n" + open(lp).read()[-1200:])
    shutil.rmtree(TMP, ignore_errors=True)

print("\nPASS" if not fails else f"\n{fails} FAILED")
sys.exit(1 if fails else 0)
