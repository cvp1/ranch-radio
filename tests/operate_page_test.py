"""The Operate view (UX plan PR 2b, 2026-11-19): the focus radio, the Roster
and the Map side by side on the station page, in headless Chromium.

Two simulated radios behind station.py: an IC-7300 with the simulator's audio
and a G90. The Roster and Map add-ons' page scripts are the real ones; their
server side is not run: the test hands the registry the add-ons' list and
snapshots as the station's hello would, and keeps the add-on messages the page
sends (it forwards nothing for them). The browser reaches no network: every
https URL (the map's tiles) is blocked. Nothing transmits. Checks:
  1. at 1600x1000 the three panes are visible at once, do not overlap, each
     at least 320 px wide; the radio frame's box is its pane's; the band
     strip is over them; the bar's STOP TX and the frame's own STOP TX are
     both visible, the frame's with its connection state; Controls (Levels,
     Listen/Mic, Filter/AGC) is closed and opens and closes, the arm switch
     and PTT stay shown as one slim row with it closed, and while the page
     is armed Levels and Filter/AGC stay shown with Controls closed
  2. the frame is not reloaded: a marker on its window survives entering and
     leaving; the audio started from the bar's Listen keeps running; the
     frame sends its radio nothing but its ping meanwhile
  3. a row click in the Roster pane still sends do: "reply"
  4. with two radios the pane shows the focus radio; focusing the other in
     the bar swaps the frames (and the pane mode with them)
  5. with the Map switched off, two panes share the width; on again, three
  6. resized live from 1600 to 1200, the radio on the left and the Roster
     over the Map; at 900 Operate stays (2026-12-12, UX build PR 5): the
     radio and the Roster, the Map behind the switcher; at 390 the Roster
     alone; the frame is the same one throughout
  7. after leaving, the Roster view's box is .st-main's and the Map is its
     full-width height again, its station list as it was (map.list unwritten)
  S. the frame's STOP TX is clickable in the pane: a real click there latches
     the radio and its banner (with Resume) shows in the pane
  M. a pane's head (PR 6c): Full page in its own place; Switch off only
     behind Settings, which sends nothing when opened; the confirmation still
     guards it; Escape closes Settings; off, Switch on is in the head itself

    python3 tests/operate_page_test.py [screenshot-dir]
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
SHOTS = sys.argv[1] if len(sys.argv) > 1 else None
TMP = tempfile.mkdtemp(prefix="operate-page-")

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
    proc = subprocess.Popen(
        [sys.executable, "server.py", "--sim", "--rig", rig, "--host", "127.0.0.1",
         "--listen", str(p["web"]), "--rigctl-host", "127.0.0.1", "--rigctl-port", str(p["rigctl"]),
         "--winlink-rigctl-port", str(p["lane"]), "--addons-state", ""],
        cwd=ROOT, stdout=open(os.path.join(TMP, f"{rig}.log"), "w"), stderr=subprocess.STDOUT)
    return proc


def stop(proc):
    proc.terminate()
    try:
        proc.wait(10)
    except subprocess.TimeoutExpired:
        proc.kill()


cfg = {"name": "Test Station",
       "radios": [{"id": "ic7300", "name": "IC-7300", **IC}, {"id": "g90", "name": "G90", **G90}],
       "addons_state": os.path.join(TMP, "addons.json")}
cfg_path = os.path.join(TMP, "station.json")
with open(cfg_path, "w") as f:
    json.dump(cfg, f)

# A roster as the logbook sync sends it (fake calls), and a map snapshot.
ROW = {"answer": "cq", "cq": True, "cq_word": None, "to_me": False, "to": None, "snr": -10, "dt": 0.1, "df": 1500,
       "age": 0, "need": "dxcc", "reasons": ["dxcc", "call_band_mode"], "lotw": False, "band": "20m", "mode": "FT8"}
ROSTER = {"band": "20m", "mode": "FT8", "dial": 14074000, "needs": {"qsos": 0, "dxcc_worked": 0, "dxcc_confirmed": 0,
          "grids_worked": 0, "grids_confirmed": 0, "lotw_users": 0},
          "rows": [{**ROW, "key": "JTDX|1|1500|CQ JA5XYZ PM95", "call": "JA5XYZ", "grid": "PM95", "message": "CQ JA5XYZ PM95",
                    "entity": "Japan", "cont": "AS", "km": 10853, "bearing": 334},
                   {**ROW, "key": "JTDX|1|900|CQ VK2ABC QF56", "call": "VK2ABC", "grid": "QF56", "message": "CQ VK2ABC QF56",
                    "entity": "Australia", "cont": "OC", "km": 16077, "bearing": 268}]}
MAP = {"map": {"me": "FN31", "band": "20m", "showing": "20m", "grids": {}, "decodes": []}, "pota": []}
ADDONS = [{"name": n, "label": n.title(), "title": n.title(), "group": "tools", "css": True, "on": True, "error": None}
          for n in ("roster", "map")]

FRAME = "document.querySelector('#view-radio iframe[src*=\"r/{}/\"]')"
SHOWN = "((e) => !!e && !e.closest('[hidden]') && getComputedStyle(e).display !== 'none' && e.getBoundingClientRect().width > 0)"
BOX = "((e) => { const r = e.getBoundingClientRect(); return [r.left, r.top, r.width, r.height].map(Math.round); })"
PANES = (f"(() => {{ const v = (s) => document.querySelector(s); return {{radio: {BOX}(v('#view-radio')), "
         f"roster: {SHOWN}(v('#view-addon-roster')) ? {BOX}(v('#view-addon-roster')) : null, "
         f"map: {SHOWN}(v('#view-addon-map')) ? {BOX}(v('#view-addon-map')) : null, main: {BOX}(v('.st-main'))}}; }})()")


def frame_js(rid, expr):
    """`expr` evaluated in radio `rid`'s frame (its own globals), or null."""
    return b.js(f"(() => {{ const w = {FRAME.format(rid)}?.contentWindow; "
                f"try {{ return w && w.rrFrame ? w.eval({json.dumps(expr)}) : null; }} catch (e) {{ return 'JS error: ' + e; }} }})()")


def frame_wait(rid, expr, timeout=10):
    return testkit.wait_for(lambda: frame_js(rid, expr) is True, timeout, 0.1)


def click_at(x, y):
    """A real click (trusted, a user gesture) at page coordinates."""
    for t in ("mousePressed", "mouseReleased"):
        b.call("Input.dispatchMouseEvent", type=t, x=x, y=y, button="left", clickCount=1)


def click(sel, timeout=5):
    """A real click on `sel`'s middle, once it has stopped moving and is what
    sits under that point. The rig bar redraws after a focus change; on a
    loaded machine a single measure-then-click could land where the element
    had been, on whatever moved there (2026-11-19). If it never settles the
    click goes ahead anyway, so a real failure still shows in the check."""
    probe = (f"(() => {{ const e = document.querySelector({json.dumps(sel)}); if (!e) return null; "
             "const r = e.getBoundingClientRect(), x = r.x + r.width / 2, y = r.y + r.height / 2; "
             "const at = document.elementFromPoint(x, y); return [x, y, !!at && (at === e || e.contains(at))]; })()")
    end, prev, cur = time.time() + timeout, None, None
    while time.time() < end:
        cur = b.js(probe)
        if cur and cur[2] and prev and cur[:2] == prev[:2]:
            break
        prev = cur
        time.sleep(0.1)
    x, y = (cur or prev)[:2]
    click_at(x, y)


def frame_point(rid, sel):
    """The middle of `sel` in radio `rid`'s frame, in the station page's coordinates."""
    return b.js(f"(() => {{ const f = {FRAME.format(rid)}, e = f.contentDocument.querySelector({json.dumps(sel)}); "
                "const a = f.getBoundingClientRect(), r = e.getBoundingClientRect(); "
                "return [a.x + r.x + r.width / 2, a.y + r.y + r.height / 2]; })()")


def shot(name):
    if SHOTS:
        b.screenshot(os.path.join(SHOTS, f"operate-{name}.png"))


def overlap(a, c):
    return max(0, min(a[0] + a[2], c[0] + c[2]) - max(a[0], c[0])) * max(0, min(a[1] + a[3], c[1] + c[3]) - max(a[1], c[1]))


def resize(w, h=1000):
    b.call("Emulation.setDeviceMetricsOverride", width=w, height=h, deviceScaleFactor=1, mobile=False)
    b.wait(f"innerWidth === {w}", 5)


def operate_ready(three=True):
    return b.wait(f"location.hash === '#/operate' && (() => {{ const p = {PANES}; return !!p.roster "
                  f"{'&& !!p.map' if three else ''} && {SHOWN}({FRAME.format('ic7300')}); }})()", 15)


# Records what a frame sends on any socket, by message type (its pings included).
SENDS = ("(() => { if (window.__sent) return true; window.__sent = []; const o = WebSocket.prototype.send; "
         "WebSocket.prototype.send = function (d) { let t = typeof d === 'string' ? 'text' : 'binary'; "
         "try { const m = JSON.parse(d); t = m.t + (m.k ? ':' + m.k : ''); } catch {} window.__sent.push(t); "
         "return o.call(this, d); }; return true; })()")

ic = radio("ic7300", IC)
g90 = radio("g90", G90)
front = subprocess.Popen([sys.executable, "station.py", "--config", cfg_path, "--listen", str(WEB),
                          "--rigctl-port", str(SHARED)], cwd=ROOT,
                         stdout=open(os.path.join(TMP, "station.log"), "w"), stderr=subprocess.STDOUT)
b = Browser(CHROME, CDP, size="1600,1000")
# The test reads a radio frame's globals with w.eval(); the pages' policy
# (webguard.CSP, no unsafe-eval) refuses that, as it should. Bypass it
# for this test only; station_page_test and xss_render_page_test run the
# pages under it.
b.call("Page.setBypassCSP", enabled=True)
try:
    for n, port in (("ic7300", IC["web"]), ("g90", G90["web"]), ("station", WEB)):
        assert testkit.wait_for(lambda: _answers(port), 60, 0.1), f"{n} did not start"
    b.call("Network.enable")
    b.call("Network.setBlockedURLs", urls=["https://*"])       # no tiles, no network
    resize(1600)
    b.goto(f"http://127.0.0.1:{WEB}/#/home")
    b.js("localStorage.setItem('rr-focus', 'ic7300')")
    b.goto(f"http://127.0.0.1:{WEB}/?r=1#/home")
    assert b.wait("/^\\d+\\.\\d{3}\\.\\d{3}$/.test(document.querySelector('#rig-bar .rb-rig.focus .rb-f')?.textContent || '')", 30), \
        "the rig bar never showed the focus radio"
    assert frame_wait("ic7300", "typeof rrFrame === 'object' && !!CFG.name", 20), "the focus radio's frame never loaded"
    check("no Operate tab before the Roster or Map is on", b.js("!!document.querySelector('#st-nav a[href=\"#/operate\"]')"), False)
    b.js("""(() => {
      window.__addonSent = [];
      const real = window.send;
      window.send = (m) => { if (m && m.t === 'addon') { window.__addonSent.push(m); return; } real(m); };
      addons.hello(%s, %s);
    })()""" % (json.dumps(ADDONS), json.dumps({"roster": {"roster": ROSTER}, "map": MAP})))
    b.wait("document.querySelectorAll('#view-addon-roster .rs-row').length === 2 && !!document.querySelector('#view-addon-map .rm-wrap')", 15)
    check("the Operate tab follows the Shack",
          b.js("[...document.querySelectorAll('#st-nav > a')].slice(0, 2).map((a) => a.getAttribute('href'))"),
          ["#/home", "#/operate"])

    # 2 (before). Listen from the bar, and a marker on the frame's window.
    frame_js("ic7300", "window.__opMarker = 'kept'")
    click("#rig-bar .rb-rig.focus .rb-listen")
    listening = frame_wait("ic7300", "rrFrame.listening() && audio.ctx.state === 'running'", 10)
    check("2. the bar's Listen runs the frame's audio (before Operate)", listening, True)
    mapList = b.js("localStorage.getItem('ic7300.map.list')")
    frame_js("ic7300", SENDS)

    # 1. Three panes at 1600x1000.
    b.js("location.hash = '#/operate'")
    check("1. #/operate shows the radio, the Roster and the Map", bool(operate_ready()), True)
    b.wait(f"{SHOWN}(document.querySelector('#view-addon-map .rm-tile')) || true", 3)
    p = b.js(PANES)
    boxes = [p["radio"], p["roster"], p["map"]]
    check("  each pane at least 320 px wide", [bx[2] >= 320 for bx in boxes], [True] * 3)
    check("  no two overlap", [overlap(boxes[i], boxes[j]) for i, j in ((0, 1), (0, 2), (1, 2))], [0, 0, 0])
    check("  left to right: radio, Roster, Map, on one row",
          (boxes[0][0] < boxes[1][0] < boxes[2][0], boxes[0][1] == boxes[1][1] == boxes[2][1]), (True, True))
    check("  widths about 36/26/38 of the row",
          [round(bx[2] / sum(x[2] for x in boxes) * 100) for bx in boxes], [36, 26, 38])
    check("  the radio frame's box is its pane's", b.js(f"{BOX}({FRAME.format('ic7300')})"), p["radio"])
    check("  the band strip is over the panes",
          b.js(f"(() => {{ const s = document.querySelector('#op-bands'); return {SHOWN}(s) && "
               "s.querySelectorAll('.bs-cell').length > 0 && s.getBoundingClientRect().bottom <= "
               "document.querySelector('#view-radio').getBoundingClientRect().top; })()"), True)
    check("    in one row (the slim form, 2026-11-30): no taller than 34 px",
          b.js("(() => { const s = document.querySelector('#op-bands'); "
               "return [s.classList.contains('bs-slim'), s.getBoundingClientRect().height <= 34]; })()"), [True, True])
    # The G90's frame may exist: the station builds the focus radio's frame
    # early (PR 1c), and on a slow runner the G90 can be the focus for a moment
    # while the radios connect (CI, 2026-11-19). What matters is that it is
    # not in pane mode, so check that, not whether it exists.
    check("  the frame is in pane mode; the other frames are not",
          (frame_js("ic7300", "document.documentElement.classList.contains('pane')"),
           b.js("[...document.querySelectorAll('#view-radio iframe')].filter((f) => !/r\\/ic7300\\//.test(f.src))"
                ".some((f) => f.contentDocument?.documentElement.classList.contains('pane'))")), (True, False))
    vis = ("(() => { const e = document.querySelector('%s'); if (!e) return null; const r = e.getBoundingClientRect(); "
           "return !e.closest('[hidden]') && getComputedStyle(e).display !== 'none' && getComputedStyle(e).visibility !== 'hidden' "
           "&& r.width > 0 && r.left >= 0 && r.right <= innerWidth + 0.5 && r.top >= 0 && r.bottom <= innerHeight + 0.5; })()")
    check("  STOP TX: the bar's and the frame's own both visible",
          (b.js(vis % "#rig-bar .rb-stop-btn"), frame_js("ic7300", vis % "#tx-stop")), (True, True))
    check("  the frame's STOP TX is the top element at its middle, in the frame and on the page",
          (frame_js("ic7300", "(() => { const r = document.querySelector('#tx-stop').getBoundingClientRect(); "
                              "return document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2)?.id; })()"),
           b.js("(() => { const [x, y] = %s; return document.elementFromPoint(x, y) === %s; })()"
                % (json.dumps(frame_point("ic7300", "#tx-stop")), FRAME.format("ic7300")))), ("tx-stop", True))
    check("  the frame's top row keeps its connection state",
          (frame_js("ic7300", vis % "#conn"), frame_js("ic7300", "document.querySelector('#conn b').textContent")),
          (True, "Connected"))
    hid = "(() => ['.levels', '.txpanel .audio-row', '.bandmode .row-2'].map((q) => getComputedStyle(document.querySelector(q)).display === 'none'))()"
    check("  Controls closed: Levels, Listen/Mic, Filter/AGC out of the way",
          (frame_js("ic7300", hid), frame_js("ic7300", "document.querySelector('#pane-controls').getAttribute('aria-expanded')")),
          ([True, True, True], "false"))
    # Arm and PTT stay in the pane (2026-12-01: mid-QSO on Phone, keying meant
    # leaving for the radio page). Visible and in the frame; nothing is pressed.
    check("  Controls closed: the arm switch and PTT still in the pane",
          (frame_js("ic7300", vis % "#btn-arm"), frame_js("ic7300", vis % "#ptt")), (True, True))
    slim = frame_js("ic7300", "Math.round(document.querySelector('.txpanel').getBoundingClientRect().height)")
    check("  as one slim row (under 90 px)", isinstance(slim, int) and 0 < slim < 90, True)
    print("     TX row height:", slim)
    fill = frame_js("ic7300", "(() => { const g = document.querySelector('.grid'), s = document.querySelector('.scope').getBoundingClientRect(), "
                              "m = document.querySelector('.txpanel').getBoundingClientRect(); "
                              "return [Math.round(s.height), g.scrollHeight - g.clientHeight, Math.round(innerHeight - m.bottom)]; })()")
    check("  the scope fills what the rest leaves (over 300 px; nothing to scroll; the TX row at the bottom)",
          [fill[0] > 300, fill[1] <= 1, 0 <= fill[2] <= 12] if isinstance(fill, list) else fill, [True, True, True])
    print("     scope height, overflow, gap under the TX row:", fill)
    # A radio that sends no spectrum (2026-12-22): one line, not an empty box.
    QUIET = ("(() => { const s = document.querySelector('.scope'), q = document.querySelector('#scope-quiet'); "
             "return [s.classList.contains('quiet'), q.getClientRects().length > 0, s.getBoundingClientRect().height < 60]; })()")
    frame_js("ic7300", "window.__pl = scope.pushLine; scope.pushLine = () => {}; scope.lineAt -= 9000; true")
    frame_wait("ic7300", "scope.quiet", 5)
    check("  no spectrum for 8 s: the scope is one line that says so", frame_js("ic7300", QUIET), [True, True, True])
    frame_js("ic7300", "delete scope.pushLine; true")
    frame_wait("ic7300", "!scope.quiet", 5)
    check("  the first line brings it back", frame_js("ic7300", QUIET), [False, False, False])
    check("  one mode, so no mode tabs: Panels is in the header, on top, not a row of its own",
          b.js("(() => { const p = document.querySelector('#op-panels'), r = p.getBoundingClientRect(); "
               "return [!!p.closest('header.topbar'), document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2) === p, "
               "document.querySelector('.st-subrow').getBoundingClientRect().height]; })()"), [True, True, 0])
    b.js("document.querySelector('#op-panels').click()")
    check("  and its menu opens over the page",
          b.js("(() => { const i = document.querySelector('#op-menu input'), r = i.getBoundingClientRect(); "
               "return document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2) === i; })()"), True)
    b.js("document.querySelector('#op-panels').click()")
    shot("1600")

    # T. PO, SWR and ALC: their own row, large, with the last transmission's
    # peak held. Display only: the frame's state is set in the page, nothing keys.
    tm = frame_js("ic7300", "(() => { const m = document.querySelector('.meters').getBoundingClientRect(), "
                            "t = document.querySelector('.tx-meters').getBoundingClientRect(), "
                            "s = document.querySelector('#smeter').getBoundingClientRect(); "
                            "return [t.width / m.width, t.top >= s.bottom, parseFloat(getComputedStyle(document.querySelector('#v-swr')).fontSize), "
                            "getComputedStyle(document.querySelector('.tx-meters')).opacity]; })()")
    check("T. the TX meters: a full-width row under the S-meter, values 20 px or more, full strength",
          [tm[0] > 0.9, tm[1], tm[2] >= 20, tm[3]] if isinstance(tm, list) else tm, [True, True, True, "1"])
    hi = frame_js("ic7300", "(() => { let r = 0; while (r < 120 && swrVal(r) <= 2.5) r++; return r; })()")
    peak = frame_js("ic7300", f"""(() => {{
        const at = (tx, po, swr, alc) => {{ Object.assign(S, {{tx, po, swr, alc}}); document.body.classList.toggle('tx', tx); renderMeters(); }};
        at(true, 60, 10, 30); at(true, 90, {hi}, 70); at(true, 40, 10, 20);
        const during = [document.querySelector('#p-alc').textContent, document.querySelector('#v-alc').textContent];
        at(false, 0, 0, 0);
        return [during, ['po', 'swr', 'alc'].map((k) => document.querySelector('#p-' + k).textContent),
                document.querySelector('#v-swr').textContent, document.querySelector('#k-swr').hidden,
                document.querySelector('#p-swr').classList.contains('bad')];
    }})()""")
    alc_peak = f"{round(70 / 120 * 100)}%"
    check("  while keyed: the live ALC and its peak so far", peak[0] if isinstance(peak, list) else peak,
          [f"peak {alc_peak}", f"{round(20 / 120 * 100)}%"])
    check("  unkeyed: each meter's last TX peak stays, the live values drop",
          [[x.startswith("last TX peak ") for x in peak[1]], peak[1][2], peak[2], peak[3]] if isinstance(peak, list) else peak,
          [[True, True, True], f"last TX peak {alc_peak}", "1.0", False])
    check("  an SWR peak over 2 is marked bad", peak[4] if isinstance(peak, list) else peak, True)
    shot("1600-tx-meters")
    frame_js("ic7300", "Object.assign(txPeak, {any: false}), renderMeters(), true")
    click_at(*frame_point("ic7300", "#pane-controls"))
    check("  a click on Controls shows them, all in reach",
          (frame_wait("ic7300", "document.documentElement.classList.contains('pane-open')", 5), frame_js("ic7300", hid)),
          (True, [False, False, False]))
    shot("1600-controls")
    click_at(*frame_point("ic7300", "#pane-controls"))
    check("  and a second closes them", frame_wait("ic7300", f"!document.documentElement.classList.contains('pane-open') && {hid}.every(Boolean)", 5), True)
    # Armed, keyed or tuning (2026-12-23): Controls stays closed and nothing in
    # the pane moves. The page's own states, set here in the DOM only: nothing
    # is sent. STOP TX, the arm switch, TUNE and PTT stay in the frame.
    TOPS = "[...document.querySelectorAll('.grid > .panel')].filter((e) => e.getClientRects().length).map((e) => { const r = e.getBoundingClientRect(); return [Math.round(r.top), Math.round(r.height)]; })"
    rest = frame_js("ic7300", TOPS)
    moved = frame_js("ic7300", f"""(() => {{
        const q = (s) => document.querySelector(s), out = [];
        for (const [on, off] of [
            [() => q('#btn-arm').setAttribute('aria-checked', 'true'), () => q('#btn-arm').setAttribute('aria-checked', 'false')],
            [() => {{ document.body.classList.add('tx'); q('#b-tx').hidden = false; txSince = performance.now() - 65000; tickTx(); }}, () => {{ document.body.classList.remove('tx'); q('#b-tx').hidden = true; txSince = 0; tickTx(); }}],
            [() => q('#t-tune').classList.add('on'), () => q('#t-tune').classList.remove('on')]]) {{
          on(); out.push([{hid}, {TOPS}, ['#tx-stop', '#btn-arm', '#t-tune', '#ptt'].every((s) => {{ const r = q(s).getBoundingClientRect(); return r.width > 0 && r.top >= 0 && r.bottom <= innerHeight; }})]); off();
        }}
        return out; }})()""")
    check("  armed, keyed, tuning: Controls stays closed, no panel moves, what ends it is in sight",
          [[m[0], m[1] == rest and len(rest) >= 4, m[2]] for m in moved] if isinstance(moved, list) else moved,
          [[[True, True, True], True, True]] * 3)
    # Opened while the radio transmits, the empty scope says so (2026-12-23).
    check("  the empty scope: waiting on receive, transmitting on transmit",
          frame_js("ic7300", "(() => { const t = () => document.querySelector('#scope-empty').textContent, was = S.tx, out = []; "
                             "for (const v of [false, true, false]) { S.tx = v; scopeEmptyText(); out.push(t()); } S.tx = was; scopeEmptyText(); return out; })()"),
          ["Waiting for scope data…", "Transmitting: the scope starts on receive", "Waiting for scope data…"])

    # 3. The Roster in the pane: a row click inspects; its Reply button replies (2026-12-12, UX build PR 2).
    click("#view-addon-roster .rs-row[data-call='VK2ABC'] .rs-need")
    check("3. a row click in the Roster pane opens the call card, no Reply",
          (b.wait("!!document.querySelector('.cc-pop:not([hidden])')", 5),
           [m for m in b.js("window.__addonSent") if m.get("do") == "reply"]), (True, []))
    b.js("callcard.close()")
    b.js("addons.event({t: 'addon', addon: 'roster', roster: %s})" % json.dumps(ROSTER))   # fresh: Reply wants under 60 s
    click("#view-addon-roster .rs-row[data-call='VK2ABC'] .rs-reply")
    check("  its Reply button sends do: \"reply\"",
          b.wait("window.__addonSent.find((m) => m.addon === 'roster' && m.do === 'reply')?.call", 5), "VK2ABC")

    # 4. The other radio takes focus: the frames swap.
    click("#rig-bar .rb-rig[data-id='g90'] .rb-use")
    swapped = b.wait(f"{SHOWN}({FRAME.format('g90')}) && !{SHOWN}({FRAME.format('ic7300')})", 10)
    check("4. focusing the G90 in the bar puts its frame in the pane", bool(swapped), True)
    check("  its box is the pane's; it is in pane mode, the IC-7300's frame not",
          (b.js(f"{BOX}({FRAME.format('g90')})") == b.js(PANES)["radio"],
           frame_wait("g90", "document.documentElement.classList.contains('pane')", 15),
           frame_wait("ic7300", "!document.documentElement.classList.contains('pane')", 5)), (True, True, True))
    click("#rig-bar .rb-rig[data-id='ic7300'] .rb-use")
    back = bool(b.wait(f"{SHOWN}({FRAME.format('ic7300')}) && !{SHOWN}({FRAME.format('g90')})", 10))
    if not back:
        # This failed twice under load on 2026-11-19 and never alone; say what
        # the page thought, so the next failure names its cause.
        print("  diag:", b.js("({focus: localStorage.getItem('rr-focus'), "
                              "chip: document.querySelector(\"#rig-bar .rb-rig[data-id='ic7300']\")?.className, "
                              "entry: !!document.querySelector('#rig-bar .rb-entry, #rig-bar input'), "
                              "active: document.activeElement?.className || document.activeElement?.tagName})"), flush=True)
    check("  focusing the IC-7300 again swaps back", back, True)

    # 5. The Map switched off, then on.
    b.js("addons.event({t: 'addon', addon: 'map', on: false})")
    two = b.wait(f"(() => {{ const p = {PANES}; return !p.map && !!p.roster && "
                 "Math.abs(p.roster[0] + p.roster[2] - (p.main[0] + p.main[2])) <= 13; })()", 5)
    p = b.js(PANES)
    check("5. Map off: two panes share the width", (bool(two), overlap(p["radio"], p["roster"]), p["radio"][2] > p["roster"][2]),
          (True, 0, True))
    shot("1600-no-map")
    b.js("addons.event({t: 'addon', addon: 'map', on: true, snapshot: %s})" % json.dumps(MAP))
    check("  on again: three", bool(operate_ready()), True)

    # 6. Resized live.
    resize(1200)
    two_col = b.wait(f"(() => {{ const p = {PANES}; return !!p.map && p.roster[0] === p.map[0] && p.radio[0] < p.roster[0] && "
                     "p.roster[1] + p.roster[3] <= p.map[1] && p.radio[1] === p.roster[1] && "
                     "Math.abs(p.radio[1] + p.radio[3] - (p.map[1] + p.map[3])) <= 1; })()", 5)
    p = b.js(PANES)
    check("6. at 1200: the radio left, the Roster over the Map", (bool(two_col), b.js("location.hash")),
          (True, "#/operate"))
    check("  the frame's box is still its pane's; each pane at least 320 px wide",
          (b.js(f"{BOX}({FRAME.format('ic7300')})") == p["radio"], [bx[2] >= 320 for bx in (p["radio"], p["roster"], p["map"])]),
          (True, [True] * 3))
    shot("1200")
    resize(900)
    narrow = b.wait(f"(() => {{ const p = {PANES}; return document.querySelector('.st-main').dataset.opLayout === 'two' && "
                    "!!p.roster && !p.map && p.radio[0] < p.roster[0]; })()", 5)
    check("  at 900: Operate stays, the radio beside the Roster, the Map behind the switcher",
          (bool(narrow), b.js("location.hash"), b.js("[...document.querySelectorAll('#op-switch button')].map((x) => x.textContent)")),
          (True, "#/operate", ["Radio", "Roster", "Map"]))
    resize(390, 800)
    alone = b.wait(f"(() => {{ const p = {PANES}; return document.querySelector('.st-main').dataset.opLayout === 'one' && "
                   f"!!p.roster && !p.map && !{SHOWN}(document.querySelector('#view-radio')); }})()", 5)
    check("  at 390: the Roster alone; the tab is still there",
          (bool(alone), b.js("!!document.querySelector('#st-nav a[href=\"#/operate\"]')")), (True, True))
    resize(1600)
    check("  back at 1600 the three panes", bool(operate_ready()), True)
    b.js("location.hash = '#/home'")
    b.wait("location.hash === '#/home'", 5)

    # 2 and 7. Left Operate: the same frame, still listening; the add-ons'
    # own views as they were.
    check("2. the frame was not reloaded: its marker survived entering and leaving",
          frame_js("ic7300", "window.__opMarker"), "kept")
    check("  its audio still runs and still arrives",
          (frame_js("ic7300", "rrFrame.listening() && audio.ctx.state"), frame_wait("ic7300", "audio.level > 0", 5)),
          ("running", True))
    sent = frame_js("ic7300", "window.__sent")
    check("  the frame sent its radio nothing but its ping meanwhile",
          sorted(set(sent) - {"ping"}) if isinstance(sent, list) else sent, [])
    b.js("location.hash = '#/roster'")
    b.wait(f"{SHOWN}(document.querySelector('#view-addon-roster'))", 5)
    check("7. the Roster view's box is .st-main's again",
          b.js(f"{BOX}(document.querySelector('#view-addon-roster'))"), b.js(f"{BOX}(document.querySelector('.st-main'))"))
    b.js("location.hash = '#/map'")
    full = b.wait(f"{SHOWN}(document.querySelector('#view-addon-map .rm-wrap')) && "
                  "Math.abs(document.querySelector('#view-addon-map .rm-wrap').getBoundingClientRect().height - Math.max(440, innerHeight - 210)) < 1", 5)
    check("  the Map is its full-width height again (100vh - 210 px)", bool(full), True)
    check("  its list open again, and map.list never written",
          (b.js("!document.querySelector('#view-addon-map .rm-list').classList.contains('shut')"),
           b.js("document.querySelector('#view-addon-map .addon-body').classList.contains('rm-pane')"),
           b.js("localStorage.getItem('ic7300.map.list')")), (True, False, mapList))
    check("  no layout left on .st-main",
          b.js("[document.querySelector('.st-main').className, document.querySelectorAll('[data-pane]').length]"), ["st-main", 0])

    # S. The frame's STOP TX, clicked where it shows in the pane.
    b.js("location.hash = '#/operate'")
    operate_ready()
    if SHOTS:                                     # the README's shot: a full Roster and Map (tools/readme_fixture.py)
        sys.path[:0] = [ROOT, os.path.join(ROOT, "tools")]
        import readme_fixture as F
        b.js("addons.event({t: 'addon', addon: 'roster', on: true, snapshot: %s})" % json.dumps({"roster": F.ROSTER}))
        b.js("addons.event({t: 'addon', addon: 'map', on: true, snapshot: %s})" % json.dumps(F.MAP))
        b.wait("document.querySelectorAll('#view-addon-roster .rs-row').length === %d" % len(F.ROSTER["rows"]), 10)
        time.sleep(2)                             # the map draws its paths and the waterfall fills
        shot("1600-populated")
    click_at(*frame_point("ic7300", "#tx-stop"))
    check("S. a real click on the frame's STOP TX in the pane latches the radio",
          frame_wait("ic7300", "document.body.classList.contains('tx-stopped')", 10), True)
    check("  its banner, with Resume, shows in the pane",
          frame_js("ic7300", vis % "#tx-resume"), True)
    check("  the bar says so too", bool(b.wait("document.querySelector('#rig-bar .rb-rig[data-id=\"ic7300\"] .rb-tag')?.textContent === 'STOPPED'", 10)), True)
    shot("1600-stopped")

    # M. An add-on's head (2026-12-12, UX build PR 6c): Full page and the
    # add-on's settings each in their own place; Switch off behind Settings.
    # Seen, as a person would: checkVisibility() counts a closed <details>
    # as hiding its content (a box is still laid out for it).
    VIS = "((e) => !!e && e.checkVisibility() && e.getBoundingClientRect().width > 0)"
    H = "#view-addon-roster .addon-head"
    HEAD = (f"(() => {{ const q = (s) => document.querySelector('{H} ' + s); return [!!q('.addon-links .addon-full'), "
            f"{VIS}(q('.addon-full')), {VIS}(q('.addon-power')), q('.addon-settings').open, q('.addon-power').textContent]; }})()")
    check("M. a pane's head: Full page shown in its links; Switch off not shown; Settings closed",
          b.js(HEAD), [True, True, False, False, "Switch off"])
    n = len(b.js("window.__addonSent"))
    click(f"{H} .addon-settings > summary")
    check("  opening Settings shows Switch off and why, and sends nothing",
          (b.js(f"{VIS}(document.querySelector('{H} .addon-power'))"),
           b.js(f"document.querySelector('{H} .addon-settings-why').textContent"), len(b.js("window.__addonSent")) - n),
          (True, "Switching Roster off closes its link to its device, so other apps can use it.", 0))
    b.js("window.confirm = () => false")
    click(f"{H} .addon-power")
    check("  Switch off still asks; answered no, nothing is sent", len(b.js("window.__addonSent")) - n, 0)
    b.js(f"document.querySelector('{H} .addon-settings > summary').focus()")
    for t in ("keyDown", "keyUp"):
        b.call("Input.dispatchKeyEvent", type=t, key="Escape", code="Escape", windowsVirtualKeyCode=27)
    check("  Escape closes Settings, the focus on its summary",
          b.js(f"[document.querySelector('{H} .addon-settings').open, document.activeElement === document.querySelector('{H} .addon-settings > summary')]"),
          [False, True])
    b.js("window.confirm = () => true")
    click(f"{H} .addon-settings > summary")
    click(f"{H} .addon-power")
    check("  answered yes: one power off for the Roster",
          [{k: m.get(k) for k in ("addon", "do", "on")} for m in b.js("window.__addonSent")[n:]],
          [{"addon": "roster", "do": "power", "on": False}])
    b.js("location.hash = '#/roster'")
    b.wait(f"{VIS}(document.querySelector('#view-addon-roster'))", 5)
    b.js("addons.event({t: 'addon', addon: 'roster', on: false})")
    R = "#view-addon-roster .addon-head"
    check("  switched off: Switch on is in the head itself, Settings gone",
          b.js(f"[{VIS}(document.querySelector('{R} > .addon-power')), document.querySelector('{R} .addon-power').textContent, "
               f"{VIS}(document.querySelector('{R} .addon-settings'))]"), [True, "Switch on", False])
    b.js("addons.event({t: 'addon', addon: 'roster', on: true, snapshot: %s})" % json.dumps({"roster": ROSTER}))
    check("  on again: Switch off back behind Settings",
          b.js(f"[{VIS}(document.querySelector('{R} .addon-power')), !!document.querySelector('{R} .addon-settings-body .addon-power')]"),
          [False, True])
finally:
    b.close()
    stop(front)
    stop(ic)
    stop(g90)
    if fails:
        for n in ("ic7300", "g90", "station"):
            lp = os.path.join(TMP, f"{n}.log")
            if os.path.exists(lp):
                print(f"--- {n}.log\n" + open(lp).read()[-1200:])
    shutil.rmtree(TMP, ignore_errors=True)

print("\nPASS" if not fails else f"\n{fails} FAILED")
sys.exit(1 if fails else 0)
