"""The VARA Chat tab's page (static/addons/varachat.js, varachat.css) in a real
browser: no server, the page's own CSS and scripts, a stub add-on registry.

  - not available: says why; the mode button is disabled
  - off: says VARA HF is Pat's; Chat mode on sends mode_on
  - on, no link: radio and call shown, Pat paused; Call sends connect with
    the callsign upper-cased (button and Enter); Listen sends the minutes
  - calling: Abort sends disconnect; no text box
  - connected: who, the time left; Enter and Send send the line and clear
    the box; an empty box sends nothing; Disconnect sends disconnect
  - lines: ours under our call, theirs under theirs, system lines; text from
    the air is text (nothing runs, no element added)
  - a line arriving while typing keeps the text and the focus
  - TX shown while the radio transmits

    python3 tests/varachat_page_test.py
"""
import http.server
import json
import os
import shutil
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tests"))
import testkit  # noqa: E402
from cdp_browser import Browser  # noqa: E402

MAC_CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
CHROME = (os.environ.get("CHROME") or shutil.which("chromium") or shutil.which("google-chrome")
          or (MAC_CHROME if os.path.exists(MAC_CHROME) else None))
if not CHROME:
    raise SystemExit("no chromium found (set CHROME=)")
fails = 0


def check(name, got, want):
    global fails
    ok = got == want
    fails += not ok
    print(f"{'ok  ' if ok else 'FAIL'} {name}" + ("" if ok else f"\n     got:  {got!r}\n     want: {want!r}"), flush=True)


EVIL = "<img src=x onerror=window.__pwn=1>"
css = "".join((ROOT / f).read_text() for f in ("static/app.css", "static/themes.css", "static/addons/varachat.css"))


class Blank(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        body = b"<!doctype html><html><head></head><body></body></html>"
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


Q = "(s) => document.querySelector('#j ' + s)"
TEXT = "(s) => (document.querySelector('#j ' + s)?.textContent || '')"
TEXTS = "(s) => [...document.querySelectorAll('#j ' + s)].map((e) => e.textContent)"
ON = {"mode": "on", "link": None, "radio": "IC-7300", "mycall": "N0CALL", "peer": None, "since": None,
      "until": None, "buffer": 0, "ptt": False, "session_max_s": 900, "idle_max_s": 600, "ready": None, "lines": []}


def state(**kw):
    setup("__impl.varachat.event(" + json.dumps({"event": "state", **kw}) + ")")


def line(kind, text, frm=None):
    rec = {"ts": time.time(), "kind": kind, "text": text, **({"from": frm} if frm else {})}
    setup("__impl.varachat.event(" + json.dumps({"event": "line", "line": rec}) + ")")


def sent():
    return b.js("__sent.splice(0)")


try:
    b.goto(f"http://127.0.0.1:{web.server_address[1]}/")
    setup("""(() => {
      document.documentElement.dataset.theme = 'midnight';
      const s = document.createElement('style'); s.textContent = %s; document.head.appendChild(s);
      window.__impl = {}; window.addons = {register(n, impl) { window.__impl[n] = impl; }};
      document.body.innerHTML = '<div class="addon-body" id="j"></div>';
    })()""" % json.dumps(css))
    for f in ("static/common.js", "static/addons/varachat.js"):
        setup((ROOT / f).read_text())
    setup("window.__toasts = []; window.toast = (m) => __toasts.push(m);")   # the page's toast needs its container
    setup("window.__sent = []; __impl.varachat.mount(document.getElementById('j'), {send: (v, x) => __sent.push([v, x || null])});"
          " __impl.varachat.hello({mode: 'off', ready: 'no radio here has VARA HF through xara', lines: []})")
    check("not available: says why", "no radio here has VARA HF through xara" in b.js(f"({TEXT})('.vc-state')"), True)
    check("not available: the mode button is disabled", b.js(f"({Q})('.vc-mode').disabled"), True)

    setup("__impl.varachat.hello({mode: 'off', ready: null, lines: []})")
    check("off: VARA HF is Pat's", "VARA HF belongs to Winlink (Pat)" in b.js(f"({TEXT})('.vc-state')"), True)
    setup(f"({Q})('.vc-mode').click()")
    check("off: Chat mode on sends mode_on", sent(), [["mode_on", None]])

    setup("__impl.varachat.hello(" + json.dumps(ON) + ")")
    st = b.js(f"({TEXT})('.vc-state')")
    check("on: radio, call, Pat paused", all(w in st for w in ("IC-7300", "N0CALL", "Pat's VARA HF is paused")), True)
    check("on: the button turns it off", b.js(f"({TEXT})('.vc-mode')"), "Chat mode off")
    setup(f"(() => {{ const c = ({Q})('.vc-call'); c.value = 'n9abc'; c.dispatchEvent(new Event('input')); }})()")
    setup(f"({Q})('.vc-connect').click()")
    check("Call sends connect, upper-cased", sent(), [["connect", {"call": "N9ABC"}]])
    setup(f"({Q})('.vc-call').dispatchEvent(new KeyboardEvent('keydown', {{key: 'Enter'}}))")
    check("Enter in the call box sends connect too", sent(), [["connect", {"call": "N9ABC"}]])
    setup(f"(() => {{ ({Q})('.vc-min').value = '15'; ({Q})('.vc-listen').click(); }})()")
    check("Listen sends the minutes", sent(), [["listen", {"minutes": 15}]])

    state(link="calling", peer="N9ABC", since=time.time())
    check("calling: says so", "calling N9ABC" in b.js(f"({TEXT})('.vc-state')"), True)
    check("calling: no text box", b.js(f"!({Q})('.vc-text')"), True)
    setup(f"({Q})('.vc-disc').click()")
    check("calling: Abort sends disconnect", sent(), [["disconnect", None]])

    state(link="connected", peer="N9ABC", since=time.time())
    check("connected: a toast says so", b.js("__toasts.at(-1)"), "VARA Chat: connected to N9ABC")
    st = b.js(f"({TEXT})('.vc-state')")
    check("connected: who, and the time left", ("connected to N9ABC" in st, "14:5" in st or "15:00" in st), (True, True))
    setup(f"(() => {{ const t = ({Q})('.vc-text'); t.focus(); t.value = 'hello there'; t.dispatchEvent(new Event('input')); }})()")
    setup(f"({Q})('.vc-text').dispatchEvent(new KeyboardEvent('keydown', {{key: 'Enter'}}))")
    check("Enter sends the line", sent(), [["send", {"text": "hello there"}]])
    check("...and clears the box", b.js(f"({Q})('.vc-text').value"), "")
    setup(f"({Q})('.vc-send').click()")
    check("an empty box sends nothing", sent(), [])

    line("tx", "hello there")
    line("rx", "N9ABC: hi back", "N9ABC")
    line("rx", EVIL, "N9ABC")
    line("sys", "Connected to N9ABC.")
    check("lines: ours under our call, theirs under theirs",
          b.js(f"({TEXTS})('.vc-line .vc-who')"), ["N0CALL", "N9ABC", "N9ABC"])
    check("lines: a system line has no sender", b.js(f"({Q})('.vc-line.vc-sys .vc-who') === null"), True)
    check("air text is text: the characters show", EVIL in b.js(f"({TEXTS})('.vc-line').join('|')"), True)
    check("air text is text: no element added", b.js("document.querySelectorAll('#j img').length"), 0)
    check("air text is text: nothing ran", b.js("window.__pwn === undefined"), True)

    setup(f"(() => {{ const t = ({Q})('.vc-text'); t.focus(); t.value = 'half a'; t.dispatchEvent(new Event('input')); }})()")
    line("rx", "more from them", "N9ABC")
    check("a line while typing keeps the text", b.js(f"({Q})('.vc-text').value"), "half a")
    check("...and the focus", b.js(f"document.activeElement === ({Q})('.vc-text')"), True)

    state(ptt=True)
    check("TX shown while transmitting", b.js(f"({TEXT})('.vc-tx-on')"), "TX")
    setup(f"({Q})('.vc-disc').click()")
    check("Disconnect sends disconnect", sent(), [["disconnect", None]])
finally:
    b.close()
    web.shutdown()

print(f"\n{'all passed' if not fails else f'{fails} FAILED'}")
sys.exit(1 if fails else 0)
