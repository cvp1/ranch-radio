"""Operate's modes (2026-11-29): one workspace per operating mode on the
station page, in headless Chromium. operate_page_test covers the FT8 one
(the radio, the Roster and the Map) in depth; this covers what was added.

Two simulated radios behind station.py (an IC-7300 and a G90). The add-ons'
page scripts are the real ones (Roster, Map, CW, QSO, Imaging); their server
side is not run: the test hands the registry the add-ons' list and snapshots
as the station's hello would, and keeps the add-on messages the page sends.
The radio's mode is changed at the simulator's front panel, never by the
page. The browser reaches no network. Nothing transmits. Checks:
  1. with several modes the bar has an Operate group: Auto first, then FT8,
     CW, Phone, Images; CW, QSO and Imaging leave their drawers (folded), the
     Roster and the Map stay in Tools
  2. #/operate follows the radio: in USB it is Phone (the radio, the QSO log,
     the Map); put in CW at the radio it becomes CW (the radio, the CW panel,
     the QSO log) without a reload of the radio's frame; USB with data on is
     FT8; plain USB on the dial JTDX reports is FT8 too
  3. the panes are side by side, do not overlap, each at least 300 px wide,
     in the mode's order; the radio frame's box is its pane's
  4. a mode's own route stays put when the radio changes mode; the radio's
     mode is the one marked in the bar
  5. Images: the radio beside the pictures, two panes
  6. a pane's Full page link opens the add-on alone at full width, where its
     tab is back in its drawer; its Shack card opens the workspace
  7. CW switched off: its route falls back to #/operate, its mode leaves the
     bar; on again it is back
  8. with only CW on there is one plain tab, named for the mode
  9. at 1200 the panes stack beside the radio; at 900 Operate stays (2026-12-12,
     UX build PR 5): the radio and the CW panel, the QSO log behind the
     switcher, and CW, QSO and Imaging stay in Operate, not their drawers
 10. a laptop screen (1366 x 700, 2026-11-30): too short for two panes one
     over the other, so the radio has one of the mode's panes beside it at
     full height, and the station's switcher above the panes (Radio first)
     picks which; the choice is kept per mode; a one-pane mode's switcher is
     Radio and its pane, both shown; taller (1366 x 1000) both panes show
     again and the switcher is gone; the header is one line at 1280
  N. none of it sends a radio anything: no set, no key, from the station page
     or the radio's frame (only its ping)

    python3 tests/operate_modes_page_test.py [screenshot-dir]
"""
import asyncio
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile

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
TMP = tempfile.mkdtemp(prefix="operate-modes-")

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
        cwd=ROOT, stdout=open(os.path.join(TMP, f"{rig}.log"), "w"), stderr=subprocess.STDOUT)


def stop(proc):
    proc.terminate()
    try:
        proc.wait(10)
    except subprocess.TimeoutExpired:
        proc.kill()


def panel(port, d):
    """The simulator's front panel (server.py's sim_panel hook): a change made
    at the radio, past every app path."""
    async def go():
        async with aiohttp.ClientSession() as s, s.ws_connect(f"http://127.0.0.1:{port}/ws") as ws:
            await ws.receive(timeout=5)
            await ws.send_str(json.dumps({"t": "sim_panel", "d": d}))
            await asyncio.sleep(0.2)
    asyncio.run(go())


cfg = {"name": "Test Station",
       "radios": [{"id": "ic7300", "name": "IC-7300", **IC}, {"id": "g90", "name": "G90", **G90}],
       "addons_state": os.path.join(TMP, "addons.json")}
cfg_path = os.path.join(TMP, "station.json")
with open(cfg_path, "w") as f:
    json.dump(cfg, f)

# Snapshots as each add-on's server side sends them (fake calls).
ROSTER = {"band": "20m", "mode": "FT8", "dial": 14074000, "needs": {"qsos": 0, "dxcc_worked": 0, "dxcc_confirmed": 0,
          "grids_worked": 0, "grids_confirmed": 0, "lotw_users": 0}, "rows": []}
MAP = {"map": {"me": "FN31", "band": "20m", "showing": "20m", "grids": {}, "decodes": []}, "pota": []}
CH = {"id": 3, "hz": 700.0, "rf": 7_030_100, "wpm": 22.0, "snr_db": 18.0, "keyed": False, "credible": True,
      "quality": 0.95, "text": "CQ CQ DE N9ABC N9ABC K", "calls": ["N9ABC"], "de": "N9ABC", "cq": True}
CW = {"radio": "IC-7300", "radio_id": "ic7300", "listening": True, "error": None, "scope_error": None,
      "scope": True, "cw_pitch": 600, "channels": [CH],
      "received": [{"id": 103, "rf": CH["rf"], "hz": CH["hz"], "first": 1000, "last": 1000, "wpm": 22.0, "snr_db": 18.0,
                    "ch": 3, "calls": ["N9ABC"], "counts": {}, "de": "N9ABC", "cq": True, "name": None,
                    "overs": [{"at": 1000, "text": CH["text"]}]}],
      "activity": [{"hz": 7_012_000, "db": 30, "keyed": True, "busy_s": 20, "last_s": 0, "spells": 2,
                    "toggles_per_s": 2, "duty": 0.5}],
      "dial": {"freq": 7_030_000, "mode": "CW"}, "log": [], "tx": None, "queue": [], "repeat": None,
      "radio_cw": {"wired": True}}
QSO = {"rigs": [{"id": "ic7300", "name": "IC-7300", "present": True, "connected": True, "freq": 14_285_000, "mode": "USB", "data": False}],
       "radio": "ic7300", "my": {}, "own": "N0CALL", "logsync": True,
       "qrz": {"user": "N0CALL", "set": False, "state": "no_login"}, "spots": {"n": 0, "age_s": 30, "error": None, "on": True}}
IMAGING = {"listening": True, "error": None, "decoders": {}, "images": []}
SNAPS = {"roster": {"roster": ROSTER}, "map": MAP, "cw": CW, "qso": QSO, "imaging": IMAGING}
GROUP = {"roster": "tools", "map": "tools", "cw": "tools", "qso": "radios", "imaging": "tools"}
LABEL = {"roster": "Roster", "map": "Map", "cw": "CW", "qso": "QSO", "imaging": "Imaging"}


def addon_list(names):
    return [{"name": n, "label": LABEL[n], "title": LABEL[n], "group": GROUP[n], "css": n != "imaging" or True,
             "on": True, "error": None} for n in names]


FRAME = "document.querySelector('#view-radio iframe[src*=\"r/{}/\"]')"
SHOWN = "((e) => !!e && !e.closest('[hidden]') && getComputedStyle(e).display !== 'none' && e.getBoundingClientRect().width > 0)"
BOX = "((e) => { const r = e.getBoundingClientRect(); return [r.left, r.top, r.width, r.height].map(Math.round); })"
# The Operate layout on screen: its mode (from .st-main's op-<mode> class), and
# the panes in slot order with their boxes; null off a layout.
LAID = (f"(() => {{ const m = document.querySelector('.st-main'); if (!m.classList.contains('lay-operate')) return null; "
        "const mode = [...m.classList].find((c) => c.startsWith('op-'))?.slice(3) || ''; "
        "const slots = [...m.querySelectorAll(':scope > .st-view[data-slot]')].sort((a, c) => a.dataset.slot - c.dataset.slot); "
        f"return {{mode, panes: slots.map((v) => v.dataset.pane), boxes: [{BOX}(document.querySelector('#view-radio')), ...slots.map({BOX})], "
        f"shown: slots.every({SHOWN}) && {SHOWN}(document.querySelector('#view-radio')), main: {BOX}(m)}}; }})()")
# The band strip (FT8's alone, 2026-11-30): [on screen, .st-main has its row,
# how far under the layout's top edge the radio pane starts, the strip's height].
STRIP = ("(() => { const m = document.querySelector('.st-main'), s = document.querySelector('#op-bands'); "
         f"return [{SHOWN}(s), m.classList.contains('has-strip'), "
         "Math.round(document.querySelector('#view-radio').getBoundingClientRect().top - m.getBoundingClientRect().top), "
         "Math.round(s.getBoundingClientRect().height)]; })()")
# The Operate group's members (its menu), and each drawer's.
MENU = ("((g) => [...document.querySelectorAll(`#st-nav .st-menu[data-group=\"${g}\"] a`)].map((a) => a.getAttribute('href')))")


def laid(mode, panes, timeout=10):
    """Wait for the layout to be `mode` with `panes`, shown; returns it (or the last seen)."""
    want = json.dumps([mode, panes], separators=(",", ":"))      # as JSON.stringify writes it
    b.wait(f"(() => {{ const l = {LAID}; return !!l && l.shown && JSON.stringify([l.mode, l.panes]) === {json.dumps(want)}; }})()", timeout)
    return b.js(LAID)


def overlap(a, c):
    return max(0, min(a[0] + a[2], c[0] + c[2]) - max(a[0], c[0])) * max(0, min(a[1] + a[3], c[1] + c[3]) - max(a[1], c[1]))


def frame_js(rid, expr):
    return b.js(f"(() => {{ const w = {FRAME.format(rid)}?.contentWindow; "
                f"try {{ return w && w.rrFrame ? w.eval({json.dumps(expr)}) : null; }} catch (e) {{ return 'JS error: ' + e; }} }})()")


def frame_wait(rid, expr, timeout=10):
    return testkit.wait_for(lambda: frame_js(rid, expr) is True, timeout, 0.1)


def resize(w, h=1000):
    b.call("Emulation.setDeviceMetricsOverride", width=w, height=h, deviceScaleFactor=1, mobile=False)
    b.wait(f"innerWidth === {w}", 5)


def shot(name):
    if SHOTS:
        b.screenshot(os.path.join(SHOTS, f"modes-{name}.png"))


def radio_mode(mode, data=False, freq=None):
    """Set at the simulator's panel, and wait until the station page has it."""
    d = {"mode": mode, "data": data}
    if freq:
        d["freq"] = freq
    panel(IC["web"], d)
    want = f"{mode}{'-D' if data else ''}"
    assert b.wait(f"document.querySelector('#rig-bar .rb-rig.focus .rb-mode')?.textContent === {json.dumps(want)}", 10), \
        f"the rig bar never showed {want}"


# Records what a page sends on any socket, by message type and key.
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
b.call("Page.setBypassCSP", enabled=True)      # frame_js evals in the radio's frame (as operate_page_test)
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
    b.js(SENDS)                                  # the station page's own sockets, the radios' included
    frame_js("ic7300", SENDS)
    frame_js("ic7300", "window.__opMarker = 'kept'")
    radio_mode("USB", False, 14_285_000)

    def hello(names):
        b.js("""(() => {
          if (!window.__addonSent) {
            window.__addonSent = [];
            const real = window.send;
            window.send = (m) => { if (m && m.t === 'addon') { window.__addonSent.push(m); return; } real(m); };
          }
          addons.hello(%s, %s);
        })()""" % (json.dumps(addon_list(names)), json.dumps({n: SNAPS[n] for n in names})))

    # 8 (first, before the others exist). Only CW: one plain tab, named for it.
    hello(["cw"])
    b.wait("!!document.querySelector('#st-nav > a[href=\"#/operate\"]')", 10)
    check("8. only CW on: one Operate tab, named for the mode, no group",
          b.js("[document.querySelector('#st-nav > a[href=\"#/operate\"]')?.textContent.trim(), "
               "!!document.querySelector('#st-nav .st-split[data-group=\"operate\"]')]"), ["Operate · CW", False])
    b.js("location.hash = '#/operate/cw'")
    check("  its own route is #/operate: the radio beside the CW panel",
          (b.wait("location.hash === '#/operate' && location.hash", 5), (laid("cw", ["cw"]) or {}).get("panes")), ("#/operate", ["cw"]))
    b.js("location.hash = '#/home'")

    # 1. Every mode: the Operate group, and who left the drawers.
    hello(["roster", "map", "cw", "qso", "imaging"])
    b.wait(f"{MENU}('operate').length === 5", 10)
    check("1. the Operate group: Auto, then FT8, CW, Phone, Images",
          b.js(f"{MENU}('operate')"), ["#/operate", "#/operate/digital", "#/operate/cw", "#/operate/phone", "#/operate/images"])
    check("  Operate comes first after the Shack; its label opens Auto (the radio's mode)",
          b.js("[[...document.querySelectorAll('#st-nav > *')].slice(0, 2).map((e) => e.dataset.group || e.getAttribute('href')), "
               "document.querySelector('#st-nav .st-split[data-group=\"operate\"] .st-group-tab').getAttribute('href')]"),
          [["#/home", "operate"], "#/operate"])
    # Companion (2026-12-19) is the station's own Tools item, after the add-ons.
    check("  CW, QSO and Imaging left their drawers; the Roster, the Map and Companion stay in Tools",
          (b.js(f"{MENU}('tools')"), b.js("!!document.querySelector('#st-nav a[href=\"#/qso\"], #st-nav a[href=\"#/cw\"], #st-nav a[href=\"#/imaging\"]')")),
          (["#/roster", "#/map", "#/home/companion"], False))

    # 2 and 3. #/operate follows the radio.
    b.js("location.hash = '#/operate'")
    L = laid("phone", ["qso", "map"])
    check("2. the radio in USB: #/operate is Phone (the radio, the QSO log, the Map)",
          (L and L["mode"], L and L["panes"], b.js("document.title")), ("phone", ["qso", "map"], "Operate · Phone · Test Station"))
    bx = L["boxes"]
    check("3. three panes: each at least 300 px wide, none overlapping, left to right on one row",
          ([x[2] >= 300 for x in bx], [overlap(bx[i], bx[j]) for i, j in ((0, 1), (0, 2), (1, 2))],
           bx[0][0] < bx[1][0] < bx[2][0], bx[0][1] == bx[1][1] == bx[2][1]), ([True] * 3, [0, 0, 0], True, True))
    check("  the radio frame's box is its pane's, in pane mode",
          (b.js(f"{BOX}({FRAME.format('ic7300')})") == bx[0], frame_js("ic7300", "document.documentElement.classList.contains('pane')")),
          (True, True))
    check("  the bar says Auto · Phone, and marks Phone as the radio's mode",
          b.js("[document.querySelector('#st-subnav a.on')?.textContent.trim(), "
               "[...document.querySelectorAll('#st-subnav a')].filter((a) => a.querySelector('.st-dot.ok')).map((a) => a.getAttribute('href'))]"),
          ["Auto · Phone", ["#/operate/phone"]])
    check("  no band strip beside Phone (it counts FT8): the panes start at the view's top, no empty row",
          b.js(STRIP), [False, False, 8, 0])
    shot("1600-phone")

    radio_mode("CW", False, 7_030_000)
    L = laid("cw", ["cw", "qso"])
    check("  put in CW at the radio: #/operate becomes CW (the radio, the CW panel, the QSO log)",
          (L and L["mode"], L and L["panes"], b.js("location.hash")), ("cw", ["cw", "qso"], "#/operate"))
    bx = L["boxes"]
    check("  CW's panes: none overlapping, the CW panel the widest, each at least 300 px",
          ([overlap(bx[i], bx[j]) for i, j in ((0, 1), (0, 2), (1, 2))], bx[1][2] > bx[0][2] > bx[2][2], [x[2] >= 300 for x in bx]),
          ([0, 0, 0], True, [True] * 3))
    check("  the CW panel is the real one, its steps left to its own page",
          b.js(f"[{SHOWN}(document.querySelector('#view-addon-cw .cw-headcard')), {SHOWN}(document.querySelector('#view-addon-cw .cw-macros')), "
               f"{SHOWN}(document.querySelector('#view-addon-cw .cw-guide'))]"), [True, True, False])
    # In the pane: the panel's own order (status, Send, Received), its two
    # stations stacked (cw.css would put them side by side: the window is wide).
    check("  in the pane its two stations stack, in the panel's own order",
          b.js("(() => { const q = (s) => document.querySelector('#view-addon-cw ' + s); "
               "return [getComputedStyle(q('.cw-stations')).gridTemplateColumns.split(' ').length, "
               "q('.cw-txhost').getBoundingClientRect().top < q('.cw-rxhost').getBoundingClientRect().top]; })()"), [1, True])
    check("  the radio's frame was not reloaded", frame_js("ic7300", "window.__opMarker"), "kept")
    check("  no band strip beside CW", b.js(STRIP), [False, False, 8, 0])
    shot("1600-cw")

    radio_mode("USB", True, 14_074_000)
    L = laid("digital", ["roster", "map"])
    check("  USB with data on: FT8 (the radio, the Roster, the Map)", (L and L["mode"], L and L["panes"]), ("digital", ["roster", "map"]))
    S = b.wait(f"(() => {{ const s = {STRIP}; return s[0] && s; }})()", 5) or b.js(STRIP)
    check("  FT8 has the band strip, in one row over the panes (no taller than 34 px)",
          (S[:2], 8 < S[2] <= 8 + 34 + 10, 0 < S[3] <= 34), ([True, True], True, True))
    shot("1600-ft8")
    radio_mode("USB", False, 14_074_000)
    L = laid("digital", ["roster", "map"])
    check("  plain USB on the dial JTDX reports: still FT8", L and L["mode"], "digital")
    radio_mode("USB", False, 14_285_000)
    check("  plain USB elsewhere: Phone", (laid("phone", ["qso", "map"]) or {}).get("mode"), "phone")

    # 4. A mode's own route stays put.
    b.js("location.hash = '#/operate/cw'")
    L = laid("cw", ["cw", "qso"])
    radio_mode("LSB", False, 7_200_000)
    b.wait("[...document.querySelectorAll('#st-subnav a')].some((a) => a.getAttribute('href') === '#/operate/phone' && a.querySelector('.st-dot.ok'))", 5)
    check("4. #/operate/cw stays CW when the radio goes to LSB; the bar marks Phone as the radio's",
          (b.js("location.hash"), (b.js(LAID) or {}).get("mode"),
           b.js("[...document.querySelectorAll('#st-subnav a')].filter((a) => a.querySelector('.st-dot.ok')).map((a) => a.getAttribute('href'))"),
           b.js("document.querySelector('#st-subnav a.on')?.getAttribute('href')")),
          ("#/operate/cw", "cw", ["#/operate/phone"], "#/operate/cw"))
    OTHER = f"(() => {{ const e = document.querySelector('#op-other'); return {SHOWN}(e) ? e.textContent : null; }})()"
    check("  and it says so, with the way there", b.js(OTHER), "Radio is on Phone \u00b7 Switch view")
    b.js("document.querySelector('#op-other').click()")
    laid("phone", ["qso", "map"])
    check("  which goes there, and then has nothing to say", (b.js("location.hash"), b.js(OTHER)), ("#/operate/phone", None))
    b.js("location.hash = '#/operate/cw'")
    laid("cw", ["cw", "qso"])

    # 5. Images.
    b.js("location.hash = '#/operate/images'")
    L = laid("images", ["imaging"])
    check("5. Images: the radio beside the pictures, two panes sharing the width",
          (L and L["panes"], L and overlap(L["boxes"][0], L["boxes"][1]),
           L and abs(L["boxes"][1][0] + L["boxes"][1][2] - (L["main"][0] + L["main"][2])) <= 13), (["imaging"], 0, True))
    check("  Images never says the radio disagrees (SSTV looks like Phone)", b.js(OTHER), None)
    check("  no band strip beside Images", b.js(STRIP), [False, False, 8, 0])
    shot("1600-images")

    # 6. Full page, and the Shack's card.
    b.js("location.hash = '#/operate/cw'")
    laid("cw", ["cw", "qso"])
    link = "document.querySelector('#view-addon-cw .addon-head .addon-full')"
    check("6. the CW pane's head has a Full page link", b.js(f"[{SHOWN}({link}), {link}?.getAttribute('href')]"), [True, "#/cw"])
    b.js(f"{link}.click()")
    b.wait("location.hash === '#/cw' && !document.querySelector('.st-main').classList.contains('lay')", 5)
    check("  it opens CW alone at full width, the link hidden, its steps back",
          (b.js(f"{BOX}(document.querySelector('#view-addon-cw'))") == b.js(f"{BOX}(document.querySelector('.st-main'))"),
           b.js(f"{SHOWN}({link})"), b.js(f"{SHOWN}(document.querySelector('#view-addon-cw .cw-guide'))")), (True, False, True))
    check("  there its tab is back in its drawer (Tools · CW)",
          b.js("[document.querySelector('#st-nav .st-split.on')?.dataset.group, !!document.querySelector('#st-subnav a[href=\"#/cw\"].on')]"),
          ["tools", True])
    check("  no layout left on .st-main", b.js("[document.querySelector('.st-main').className, document.querySelectorAll('[data-pane], [data-slot]').length]"),
          ["st-main", 0])
    b.js("location.hash = '#/home'")
    b.wait("!!document.querySelector('#st-cards .mc-card[data-href]')", 5)
    check("  the Shack's cards for CW, QSO and Imaging open their workspaces; the Roster's its own tab",
          b.js("[...document.querySelectorAll('#st-cards .mc-card[data-href]')].map((c) => c.dataset.href)"
               ".filter((h) => /cw|qso|phone|imag|roster/.test(h)).sort()"),
          sorted(["#/operate/cw", "#/operate/phone", "#/operate/images", "#/roster"]))

    # 7. CW off and on.
    b.js("location.hash = '#/operate/cw'")
    laid("cw", ["cw", "qso"])
    b.js("addons.event({t: 'addon', addon: 'cw', on: false})")
    check("7. CW switched off: its route falls back to #/operate (Phone: the radio is in LSB)",
          (b.wait("location.hash === '#/operate' && location.hash", 5), (laid("phone", ["qso", "map"]) or {}).get("mode")), ("#/operate", "phone"))
    check("  its mode left the bar", b.js(f"{MENU}('operate')"), ["#/operate", "#/operate/digital", "#/operate/phone", "#/operate/images"])
    b.js("addons.event({t: 'addon', addon: 'cw', on: true, snapshot: %s})" % json.dumps(CW))
    check("  on again: it is back", bool(b.wait(f"{MENU}('operate').includes('#/operate/cw')", 5)), True)

    # 9. Narrower.
    b.js("location.hash = '#/operate/cw'")
    laid("cw", ["cw", "qso"])
    resize(1200)
    b.wait(f"(() => {{ const l = {LAID}; return !!l && l.boxes[1][0] === l.boxes[2][0]; }})()", 5)
    bx = b.js(LAID)["boxes"]
    check("9. at 1200: the radio left, the CW panel over the QSO log",
          (bx[0][0] < bx[1][0], bx[1][0] == bx[2][0], bx[1][1] + bx[1][3] <= bx[2][1], [overlap(bx[i], bx[j]) for i, j in ((0, 1), (0, 2), (1, 2))]),
          (True, True, True, [0, 0, 0]))
    shot("1200-cw")
    resize(900)
    narrow = b.wait("document.querySelector('.st-main').dataset.opLayout === 'two' && "
                    f"{SHOWN}(document.querySelector('#view-addon-cw')) && !{SHOWN}(document.querySelector('#view-addon-qso'))", 5)
    check("  at 900: Operate stays on CW, the radio beside the CW panel, QSO behind the switcher",
          (bool(narrow), b.js("location.hash"), b.js(f"{SHOWN}(document.querySelector('#view-radio'))")), (True, "#/operate/cw", True))
    check("  the group keeps its modes; CW and QSO stay out of their drawers",
          (len(b.js(f"{MENU}('operate')")), "#/cw" in b.js(f"{MENU}('tools')"), b.js(f"{MENU}('radios').includes('#/qso')")), (5, False, False))
    resize(1600)
    check("  back at 1600 both panes", laid("cw", ["cw", "qso"])["shown"], True)

    # 10. A laptop screen: one pane at a time, at full height.
    PANE = f"((n) => {{ const v = document.getElementById('view-addon-' + n); return {SHOWN}(v) ? {BOX}(v) : null; }})"
    # [the switcher on screen, the pane's own name in its head, the switcher's
    # buttons with the shown ones marked *] (2026-12-12, UX build PR 5: one
    # switcher, the station's, replaced the tabs in each pane's head).
    TABS = ("((n) => { const h = document.querySelector('#view-addon-' + n + ' .addon-head'), sw = document.querySelector('#op-switch'); "
            f"return [{SHOWN}(sw), {SHOWN}(h.querySelector('.label')), "
            "[...sw.querySelectorAll('.op-sw')].map((x) => x.textContent + (x.getAttribute('aria-pressed') === 'true' ? '*' : ''))]; })")

    def one(mode, on, off, timeout=8):
        """Wait for `mode` with pane `on` beside the radio and `off` not drawn; [radio box, pane box]."""
        b.wait(f"document.querySelector('.st-main').classList.contains('op-{mode}') && !!{PANE}('{on}') && !{PANE}('{off}')", timeout)
        return [b.js(f"{BOX}(document.querySelector('#view-radio'))"), b.js(f"{PANE}('{on}')"), b.js(f"{PANE}('{off}')")]

    b.js("localStorage.removeItem('ic7300.operate.tab.digital'); localStorage.removeItem('ic7300.operate.tab.cw')")
    b.js("location.hash = '#/operate/digital'")
    laid("digital", ["roster", "map"])
    check("10. at 1600 x 1000 a pane's head has its name, and no switcher on show",
          b.js(f"{TABS}('roster')")[:2], [False, True])
    top16 = b.js("Math.round(document.querySelector('.st-main').getBoundingClientRect().top)")
    resize(1366, 700)
    rb, on, off = one("digital", "roster", "map")
    check("  at 1366 x 700: the radio and ONE pane, the mode's own (the Roster); the Map is not drawn",
          (bool(on), off, on and rb[0] < on[0] and rb[1] == on[1] and rb[3] == on[3], on and overlap(rb, on)), (True, None, True, 0))
    check("  the pane has the height: at least 420 px tall and 700 px wide (it was 232 px, stacked)",
          (on[3] >= 420, on[2] >= 700, rb[2] >= 480), (True, True, True))
    check("  the radio about 43% of the row", round(rb[2] / (rb[2] + on[2]) * 100), 43)
    check("  the switcher over the panes, Radio and the shown pane marked; the pane keeps its name",
          b.js(f"{TABS}('roster')"), [True, True, ["Radio*", "Roster*", "Map"]])
    # Folded to one chip beside the mode tabs (2026-12-22): a laptop's screen is short.
    check("  the band strip is folded to its chip", (b.js(STRIP)[0], b.js(f"{SHOWN}(document.querySelector('#op-bandchip'))")), (False, True))
    b.js("document.querySelector('#op-bandchip').click()")
    S = b.js(STRIP)
    check("  opened, it is one row", (S[:2], S[3] <= 34), ([True, True], True))
    b.js("document.querySelector('#op-bandchip').click()")
    check("  the layout starts no lower than at 1600 (the header and the rig bar are one row each)",
          b.js("Math.round(document.querySelector('.st-main').getBoundingClientRect().top)"), top16)
    shot("1366x700-ft8")
    b.js("document.querySelector('#op-switch [data-sw=\"map\"]').click()")
    rb2, on2, off2 = one("digital", "map", "roster")
    check("  the Map tab: the Map takes the pane's place, the Roster is not drawn", (on2, off2), (on, None))
    check("  the switcher marks Map; focus is on its button",
          (b.js(f"{TABS}('map')"), b.js("document.activeElement?.dataset?.sw")), ([True, True, ["Radio*", "Roster", "Map*"]], "map"))
    check("  the map draws at the pane's size",
          bool(b.wait("(() => { const w = document.querySelector('#view-addon-map .rm-wrap'); return !!w && w.getBoundingClientRect().height >= 250; })()", 5)), True)
    check("  the choice is kept for this mode, by the add-on's name", b.js("localStorage.getItem('ic7300.operate.tab.digital')"), '"map"')
    shot("1366x700-ft8-map")
    b.js("location.hash = '#/operate/cw'")
    rb3, on3, off3 = one("cw", "cw", "qso")
    check("  CW has its own choice: the CW panel first, the QSO log behind the switcher",
          (bool(on3), off3, b.js(f"{TABS}('cw')")), (True, None, [True, True, ["Radio*", "CW*", "QSO"]]))
    check("  the CW panel at least 420 px tall (it was the upper part of a stack)", on3[3] >= 420, True)
    # The README's laptop picture (tools/readme_screenshots.py): the radio in
    # CW where the CW panel is, so the two panes agree. Set at the simulator's
    # panel, as everywhere here; the route is CW's own, so the view stays.
    radio_mode("CW", False, 7_030_000)
    frame_wait("ic7300", "/^7\\.030/.test(document.querySelector('#freq')?.textContent || document.body.textContent)", 5)
    shot("1366x700-cw")
    b.js("location.hash = '#/operate/images'")
    L = laid("images", ["imaging"])
    check("  Images has one pane: the switcher is Radio and it, both shown; its name is in its head",
          (b.js(f"{TABS}('imaging')"), L["boxes"][1][3] >= 420), ([True, True, ["Radio*", "Imaging*"]], True))
    b.js("location.hash = '#/operate/digital'")
    rb4, on4, off4 = one("digital", "map", "roster")
    check("  back on FT8: still the Map", (bool(on4), off4), (True, None))
    resize(1366, 1000)
    L = laid("digital", ["roster", "map"])
    bx = L["boxes"]
    check("  at 1366 x 1000 there is the height: both panes, one over the other, and no switcher",
          (L["shown"], bx[1][0] == bx[2][0], bx[1][1] + bx[1][3] <= bx[2][1], b.js(f"{TABS}('roster')")[:2], b.js(f"{TABS}('map')")[:2]),
          (True, True, True, [False, True], [False, True]))
    resize(1280, 660)
    one("digital", "map", "roster")
    check("  at 1280 x 660 the header is one line: the station's name and the clock are not broken",
          b.js("[document.querySelector('#st-name'), document.querySelector('#utc')].map((e) => e.getBoundingClientRect().height < 30)"
               ".concat(Math.round(document.querySelector('.topbar').getBoundingClientRect().height) <= 66)"), [True, True, True])
    check("  nothing is wider than the window", b.js("document.documentElement.scrollWidth <= innerWidth"), True)
    b.js("localStorage.removeItem('ic7300.operate.tab.digital')")
    resize(1600)
    b.js("location.hash = '#/operate/cw'")
    laid("cw", ["cw", "qso"])

    # N. Nothing was sent to a radio.
    sent = b.js("window.__sent")
    check("N. the station page sent no radio a set or a key (and no add-on command went out)",
          (sorted({t for t in sent if t.startswith("set") or t in ("ptt", "tx_stop", "winlink_arm")}), b.js("window.__addonSent.length")), ([], 0))
    fsent = frame_js("ic7300", "window.__sent")
    check("  the radio's frame sent its radio nothing but its ping",
          sorted(set(fsent) - {"ping"}) if isinstance(fsent, list) else fsent, [])
    check("  and it is still the frame it was", frame_js("ic7300", "window.__opMarker"), "kept")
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
