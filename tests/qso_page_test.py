"""The QSO tab on the page (static/addons/qso.js, qso.css), in a real
browser. No server: the page's own CSS and script, a stub add-on registry,
api.send recorded and the station's answers handed in as it would send them.

  dial      the frequency, band and mode follow the radio (SSB with its
            sideband); a dial push moves them; CW makes the reports 599
  LAN       the page's own radio list (api.rigs()) is what the picker shows:
            another station's radio is in it, on its own dial, and is what a
            logged QSO carries; the entry follows the page's focus radio until
            the operator picks one by hand, and a list that moves under a
            half-typed QSO leaves the form alone
  lookup    typing a call asks once typing stops, with the dial's kHz, band
            and mode; a late answer (for an older call) is ignored
  fill      the answer fills name, QTH, grid and the POTA park; a field the
            operator typed is left alone; the card shows DXCC, history, need
  escape    text from QRZ is shown as text, never as markup
  log       Log sends the form (call, MHz, mode, sideband, reports, time on,
            parks, own refs); the answer clears the form and lists the QSO
  login     no QRZ password: the login form shows; Save sends the password
            and clears the box; logged in, the form goes away
  no sync   without the logbook sync, Log is disabled and the tab says why
  call box  the Call box is the form's biggest: larger type and wider than
            Name and QTH (the theme's input rule once out-ranked it and left
            Call the size of MHz, so calls went into the wider Name box)

    python3 tests/qso_page_test.py [screenshot-dir]
"""
import http.server
import json
import os
import shutil
import sys
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))
import testkit  # noqa: E402
from cdp_browser import Browser  # noqa: E402

MAC_CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
CHROME = (os.environ.get("CHROME") or shutil.which("chromium") or shutil.which("google-chrome")
          or (MAC_CHROME if os.path.exists(MAC_CHROME) else None))
if not CHROME:
    raise SystemExit("no chromium found (set CHROME=)")
SHOTS = sys.argv[1] if len(sys.argv) > 1 else None
fails = 0


def check(name, got, want):
    global fails
    ok = got == want
    fails += not ok
    print(f"{'ok  ' if ok else 'FAIL'} {name}" + ("" if ok else f"\n     got:  {got!r}\n     want: {want!r}"), flush=True)


css = "".join((ROOT / f).read_text() for f in ("static/app.css", "static/themes.css", "static/callcard.css",
                                                "static/addons/qso.css"))
SNAP = {"rigs": [{"id": "g90", "name": "G90", "present": True, "connected": True, "freq": 14_285_000, "mode": "USB", "data": False},
                 {"id": "qmx", "name": "QMX", "present": True, "connected": True, "freq": 7_030_000, "mode": "CW", "data": False}],
        "radio": "g90", "my": {"my_pota": "US-0001"}, "own": "N0CALL", "logsync": True,
        "qrz": {"user": "N0CALL", "set": False, "state": "no_login"},
        "spots": {"n": 3, "age_s": 30, "error": None, "on": True}}


class Blank(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        body = b'<!doctype html><html><head></head><body></body></html>'
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


web = http.server.ThreadingHTTPServer(("127.0.0.1", testkit.free_port()), Blank)
threading.Thread(target=web.serve_forever, daemon=True).start()
b = Browser(CHROME, testkit.free_port(), size="1200,900")


def setup(expr):
    r = b.js(expr)
    if isinstance(r, str) and r.startswith("JS error"):
        raise SystemExit(f"setup failed: {r}")
    return r


def sent():
    return json.loads(b.js("JSON.stringify(window.__sent)"))


def v(sel):
    return b.js(f"document.querySelector({json.dumps(sel)}).value")


def text(sel):
    return b.js(f"document.querySelector({json.dumps(sel)}).textContent.trim()")


def typein(sel, value):
    b.js(f"(() => {{ const e = document.querySelector({json.dumps(sel)}); e.value = {json.dumps(value)};"
         " e.dispatchEvent(new Event('input', {bubbles: true})); })()")


def click(sel):
    """A real mouse click at the element's centre, as the operator's would land."""
    x, y = json.loads(b.js(f"(() => {{ const r = document.querySelector({json.dumps(sel)}).getBoundingClientRect(); "
                           "return JSON.stringify([r.x + r.width / 2, r.y + r.height / 2]); })()"))
    for t in ("mousePressed", "mouseReleased"):
        b.call("Input.dispatchMouseEvent", type=t, x=x, y=y, button="left", clickCount=1)


def event(m):
    b.js(f"__impl.qso.event({json.dumps(m)})")


def mount(snap, rigs=None):
    """The panel, as the registry mounts it. rigs: the page's own radio list
    (station.js api.rigs()); None is a page that keeps none (a radio's page)."""
    setup(f"window.__rigs = {json.dumps(rigs)};")
    setup("document.getElementById('qb').innerHTML = ''; window.__sent = [];"
          "__impl.qso.mount(document.getElementById('qb'), {send: (verb, extra) => window.__sent.push({do: verb, ...(extra || {})}),"
          " rigs: () => window.__rigs});"
          f"__impl.qso.hello({json.dumps(snap)})")


def rigs(list_):
    """The page's radio list moved (addons.js rigsMoved -> the rigs() hook)."""
    setup(f"window.__rigs = {json.dumps(list_)}; __impl.qso.rigs(window.__rigs)")


def options(sel):
    return json.loads(b.js("JSON.stringify([...document.querySelectorAll(%s)].map((o) => [o.value, o.textContent]))"
                           % json.dumps(f"{sel} option")))


try:
    b.goto(f"http://127.0.0.1:{web.server_address[1]}/")
    setup("""(() => {
      document.documentElement.dataset.theme = 'midnight';
      const s = document.createElement('style'); s.textContent = %s; document.head.appendChild(s);
      window.esc = (s) => String(s ?? '').replace(/[&<>"]/g, (c) => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;'}[c]));
      window.toast = () => {}; window.__sent = [];
      window.__impl = {}; window.addons = {register(n, impl) { window.__impl[n] = impl; }};
      document.body.innerHTML = '<div class="panel addon addon-qso"><div class="addon-body" id="qb"></div></div>';
    })()""" % json.dumps(css))
    setup((ROOT / "static/addons/qso.js").read_text())
    mount(SNAP)

    box = """(sel) => { const e = document.querySelector(sel), r = e.getBoundingClientRect();
      return [Math.round(r.width), parseFloat(getComputedStyle(e).fontSize)]; }"""
    call, name, qth, mhz = (b.js(f"({box})({json.dumps(sel)})") for sel in
                            (".qso-call", '.qso-f[data-k="name"]', '.qso-f[data-k="qth"]', ".qso-mhz"))
    check("call box: larger type than Name, QTH and MHz", call[1] > max(name[1], qth[1], mhz[1]), True)
    check("call box: wider than Name and QTH", call[0] > max(name[0], qth[0]), True)
    check("call box: an accent border, not the plain one",
          b.js("(() => { const c = getComputedStyle(document.querySelector('.qso-call')), "
               "n = getComputedStyle(document.querySelector('.qso-f[data-k=name]')); "
               "return c.borderTopColor !== n.borderTopColor && parseFloat(c.borderTopWidth) >= 2; })()"), True)
    check("dial: from the radio", (v(".qso-mhz"), v(".qso-mode"), text(".qso-dial")),
          ("14.28500", "SSB", "14.28500 MHz · 20m · SSB (USB)"))
    check("dial: the boxes follow, not typed", b.js("document.querySelector('.qso-mhz').disabled"), True)
    event({"event": "rigs", "rigs": [{**SNAP["rigs"][0], "freq": 7_200_000, "mode": "LSB"}, SNAP["rigs"][1]]})
    check("dial: a push moves it", text(".qso-dial"), "7.20000 MHz · 40m · SSB (LSB)")
    b.js("(() => { const s = document.querySelector('.qso-radio'); s.value = 'qmx'; s.dispatchEvent(new Event('change')); })()")
    check("dial: another radio, CW, reports 599", (v(".qso-mode"), v(".qso-rsts"), v(".qso-rstr")), ("CW", "599", "599"))
    b.js("(() => { const s = document.querySelector('.qso-radio'); s.value = 'g90'; s.dispatchEvent(new Event('change')); })()")
    check("dial: back to phone, reports 59", (v(".qso-mode"), v(".qso-rsts")), ("SSB", "59"))
    LOG = "document.querySelector('.qso-log')"
    check("Log: off until there is a call", b.js(LOG + ".disabled"), True)
    event({"event": "rigs", "rigs": [{**SNAP["rigs"][0], "freq": 14_074_000, "mode": "USB", "data": True}, SNAP["rigs"][1]]})
    check("dial: FT8 reports dB, so 59 is not put there", (v(".qso-mode"), v(".qso-rsts"), v(".qso-rstr"),
          b.js("document.querySelector('.qso-rsts').placeholder")), ("FT8", "", "", "dB"))
    typein(".qso-rsts", "-07")
    event({"event": "rigs", "rigs": SNAP["rigs"]})
    check("dial: back to phone, 59 again, and a typed report is kept", (v(".qso-rsts"), v(".qso-rstr")), ("-07", "59"))
    typein(".qso-call", "N9ABC")
    check("Log: a call turns it on", b.js(LOG + ".disabled"), False)
    b.js("document.querySelector('.qso-clear').click()")
    check("  and clearing the form turns it off", (b.js(LOG + ".disabled"), v(".qso-rsts")), (True, "-07"))
    mount(SNAP)

    # The page's own radio list: a radio on another station on the LAN
    # (station_peers.py, <radio>@<peer>) with the dial this page watches it on.
    # Without it the picker had this host's radios only and the entry followed
    # a local radio's dial (the G90's 14.074 logged while the network radio on
    # the other station was on 14.237; found on the LAN 2026-12-05).
    LAN = [{"id": "g90", "name": "G90", "present": True, "remote": None, "focus": False,
            "connected": True, "freq": 14_285_000, "mode": "USB", "data": False},
           {"id": "x6200@mac-shack", "name": "X6200 (mac-shack)", "present": True, "remote": "mac-shack", "focus": True,
            "connected": True, "freq": 14_237_000, "mode": "USB", "data": False},
           {"id": "qmx", "name": "QMX", "present": False, "remote": None, "focus": False,
            "connected": False, "freq": None, "mode": None, "data": False}]
    mount(SNAP, LAN)
    check("LAN: the picker is the page's list, the other station's radio in it",
          options(".qso-radio"),
          [["g90", "G90"], ["x6200@mac-shack", "X6200 (mac-shack)"], ["qmx", "QMX (absent)"]])
    check("LAN: the entry is for the focus radio, on its own dial",
          (v(".qso-radio"), text(".qso-dial")), ("x6200@mac-shack", "14.23700 MHz · 20m · SSB (USB)"))
    rigs([{**LAN[0], "focus": True}, {**LAN[1], "focus": False}, LAN[2]])
    check("LAN: the focus moves and the entry follows", (v(".qso-radio"), v(".qso-mhz")), ("g90", "14.28500"))
    b.js("(() => { const s = document.querySelector('.qso-radio'); s.value = 'x6200@mac-shack';"
         " s.dispatchEvent(new Event('change')); })()")
    rigs([{**LAN[0], "focus": True}, {**LAN[1], "focus": False, "freq": 14_240_000}, LAN[2]])
    check("LAN: picked by hand, a focus move leaves it alone (its new dial still follows)",
          (v(".qso-radio"), v(".qso-mhz")), ("x6200@mac-shack", "14.24000"))
    typein(".qso-call", "N9ABC")
    typein('.qso-f[data-k="name"]', "Patricia")
    rigs([{**LAN[0], "focus": True}, {**LAN[1], "focus": False, "freq": 14_240_000},
          {**LAN[2], "present": True, "connected": True, "freq": 7_030_000, "mode": "CW"}])
    check("LAN: a radio coming back mid-QSO leaves the form alone",
          (v(".qso-call"), v('.qso-f[data-k="name"]'), options(".qso-radio")[2]),
          ("N9ABC", "Patricia", ["qmx", "QMX"]))
    b.js("document.querySelector('.qso-log').click()")
    lan_log = [m for m in sent() if m["do"] == "log"]
    check("LAN: the QSO carries the LAN radio's dial",
          (len(lan_log), lan_log[-1]["qso"]["mhz"], lan_log[-1]["qso"]["mode"]), (1, "14.24000", "SSB"))
    b.wait("window.__sent.some((m) => m.do === 'lookup')", 5)   # drain the typed call's lookup timer
    mount(SNAP)
    check("no page list: the station's own rigs are the picker, as on a radio's page",
          (options(".qso-radio"), v(".qso-mhz")), ([["g90", "G90"], ["qmx", "QMX"]], "14.28500"))

    check("login: no QRZ password, the form shows", b.js("document.querySelector('.qso-login').hidden"), False)
    check("login: and the link that would toggle nothing is not shown",
          b.js("document.querySelector('.qso-login-link').offsetParent === null"), True)
    check("my station: the sticky ref is there", v('.qso-my-f[data-k="my_pota"]'), "US-0001")

    typein(".qso-call", "n9a")
    typein(".qso-call", "n9abc")
    b.wait("window.__sent.some((m) => m.do === 'lookup')", 5)
    look = [m for m in sent() if m["do"] == "lookup"]
    check("lookup: once, after typing stops", len(look), 1)
    check("lookup: the call, upper-cased, with the dial", (look[0]["call"], look[0]["khz"], look[0]["band"], look[0]["mode"]),
          ("N9ABC", 14285, "20m", "SSB"))
    check("time on: set when the call was first typed", bool(b.js("document.querySelector('.qso-ton').dataset.auto")), True)

    typein('.qso-f[data-k="name"]', "Patricia")
    event({"event": "lookup", "id": "q0", "call": "W1AW", "qrz": {"name": "Wrong"}})
    check("late: an older call's answer is ignored", v('.qso-f[data-k="qth"]'), "")
    event({"event": "lookup", "id": look[0]["id"], "call": "N9ABC",
           "dxcc": {"dxcc": 291, "name": "United States", "cont": "NA", "cq": 4, "itu": 7},
           "qsos": [{"date": "2026-10-01", "band": "40m", "mode": "SSB", "confirmed": True}],
           "pota": [{"ref": "US-1234", "name": "A Park", "loc": "US-IL", "khz": 14285, "mode": "SSB", "age_s": 120, "on_freq": True}],
           "pota_ref": "US-1234", "spots_age_s": 30, "qrz_state": "ok",
           "qrz": {"name": "Pat <img src=x id=pwn>", "qth": "Springfield", "state": "IL", "county": "Sangamon",
                   "country": "United States", "grid": "EN59AX", "dxcc": "291"},
           "need": {"level": "grid", "reasons": []}, "qrz_login": SNAP["qrz"]})
    check("fill: QTH, state, grid, park", (v('.qso-f[data-k="qth"]'), v('.qso-f[data-k="state"]'), v('.qso-f[data-k="grid"]'),
                                           v('.qso-f[data-k="pota"]')), ("Springfield", "IL", "EN59AX", "US-1234"))
    check("fill: a typed name is left alone", v('.qso-f[data-k="name"]'), "Patricia")
    card = text(".qso-card")
    check("card: DXCC, history, need", ("United States" in card, "worked 1×" in card, "New grid" in card), (True, True, True))
    check("escape: QRZ's text is never markup", b.js("!!document.getElementById('pwn')"), False)
    check("spots: the park is offered, marked on the dial", text(".qso-park"), "US-1234 ●")
    if SHOTS:
        b.screenshot(os.path.join(SHOTS, "qso-filled.png"))

    b.js("document.querySelector('.qso-log').click()")
    lg = [m for m in sent() if m["do"] == "log"]
    check("log: one request", len(lg), 1)
    f = lg[0]["qso"]
    check("log: the form", (f["call"], f["mhz"], f["mode"], f["sideband"], f["rst_sent"], f["pota"], f["my_pota"], f["name"],
                            f["country"], f["dxcc"]),
          ("N9ABC", "14.28500", "SSB", "USB", "59", "US-1234", "US-0001", "Patricia", "United States", "291"))
    check("log: the time on, HH:MM:SS", len(f["time_on"]), 8)
    event({"event": "logged", "id": lg[0]["id"], "qid": 7, "what": "new", "call": "N9ABC", "band": "20m", "mode": "USB", "time": "1500"})
    check("log: the form is cleared", (v(".qso-call"), v('.qso-f[data-k="name"]'), v('.qso-f[data-k="pota"]')), ("", "", ""))
    check("log: the own ref stays", v('.qso-my-f[data-k="my_pota"]'), "US-0001")
    check("log: listed", text(".qso-done td:nth-child(2)"), "N9ABC")
    check("log: the status says it waits to send", "waiting to send" in text(".qso-status"), True)
    event({"event": "logged", "id": "l9", "error": "frequency: a number in MHz"})
    check("log: an error is shown", text(".qso-status"), "frequency: a number in MHz")

    event({"event": "login", "qrz_login": {"user": "N0CALL", "set": True, "state": "bad_login",
                                           "says": "Username/password incorrect <b id=pwn2>"}})
    check("login: refused, QRZ's own words shown as text",
          ("QRZ says: “Username/password incorrect <b id=pwn2>”" in text(".qso-login"), b.js("!!document.getElementById('pwn2')")),
          (True, False))
    b.js("document.querySelector('.qso-qp').value = 'hunter2'; document.querySelector('.qso-qgo').click()")
    li = [m for m in sent() if m["do"] == "login"]
    check("login: sent with the password", (len(li), li[0]["user"], li[0]["password"]), (1, "N0CALL", "hunter2"))
    check("login: the box is cleared as it is sent", v(".qso-qp"), "")
    event({"event": "login", "qrz_login": {"user": "N0CALL", "set": True, "state": "ok"}})
    check("login: logged in, the form goes away", b.js("document.querySelector('.qso-login').hidden"), True)
    check("login: the link to change it shows", (b.js("document.querySelector('.qso-login-link').offsetParent !== null"),
                                                 text(".qso-login-link")), (True, "Change QRZ login"))
    click(".qso-login-link")
    check("login: a real click on the link opens the form, cursor in the password",
          (b.js("document.querySelector('.qso-login').hidden"), b.js("document.activeElement.className"),
           text(".qso-login-link")), (False, "qso-qp", "Close QRZ login"))
    b.js("document.querySelector('.qso-qp').value = 'newpass'")
    b.call("Input.dispatchKeyEvent", type="keyDown", key="Enter", code="Enter", windowsVirtualKeyCode=13)
    li = [m for m in sent() if m["do"] == "login"]
    check("login: Enter in the password box sends it", (len(li), li[-1]["password"]), (2, "newpass"))
    click(".qso-login-link")
    check("login: a second click closes it", b.js("document.querySelector('.qso-login').hidden"), True)
    check("login: the page did not navigate", b.js("location.hash"), "")
    check("tab: ok, no badge for a QSO logged (a badge means it needs you)",
          json.loads(b.js("JSON.stringify(__impl.qso.tab())")), {"dot": "ok", "title": "Log a contact"})
    check("card: the session's count is on the Shack card instead",
          json.loads(b.js("JSON.stringify(__impl.qso.card())"))["lines"], ["1 logged this session"])

    mount({**SNAP, "logsync": False})
    check("no sync: Log disabled, and said", (b.js("document.querySelector('.qso-log').disabled"),
                                              "isn't running" in text(".qso-warn")), (True, True))
    if SHOTS:
        b.screenshot(os.path.join(SHOTS, "qso-nosync.png"))
finally:
    b.close()
    web.shutdown()

print(f"\n{'all passed' if not fails else f'{fails} FAILED'}")
sys.exit(1 if fails else 0)
