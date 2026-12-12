"""The CW tab's page (static/addons/cw.js, cw.css) in a real browser: no
server, the page's own CSS and scripts, a stub add-on registry.

  Receiving
  - a decoded channel: its frequency, speed, CQ, caller and text; text from
    the air is text (nothing runs, no element added)
  - Zero-beat and Tune ask api.tune for the radio frequency in CW, on its
    band, aimed at the add-on's radio
  - a callsign clicked becomes {CALL}
  Sending
  - F1 fills {MYCALL} and sends at the speed set; with {MYCALL} empty it
    says so and sends nothing
  - {NR} counts up after each use, zero-padded
  - Enter in the line sends it and clears it; typing survives text arriving
  - keys in the panel: F1 sends the macro, Esc sends abort, PgUp/PgDn speed
  - Repeat CQ on: F1 sends repeat and gap
  - the radio's word shown as text: refused and why, sending, queue
  - a radio without CW sending: says so, sends nothing

    python3 tests/cw_page_test.py
"""
import http.server
import json
import os
import shutil
import sys
import threading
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
css = "".join((ROOT / f).read_text() for f in ("static/app.css", "static/themes.css", "static/addons/cw.css"))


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
CH = {"id": 3, "hz": 700.0, "rf": 7_030_100, "wpm": 22.0, "snr_db": 18.0, "keyed": False, "credible": True,
      "quality": 0.95, "text": "CQ CQ DE N9ABC N9ABC K " + EVIL, "calls": ["N9ABC"], "de": "N9ABC", "cq": True}


def thr(c, tid=None, overs=None):
    """The add-on's received thread for a live channel c (cw_received + _heard_in)."""
    return {"id": tid if tid is not None else 100 + c["id"], "rf": c["rf"], "hz": c["hz"], "first": 1000, "last": 1000,
            "wpm": c["wpm"], "snr_db": c["snr_db"], "ch": c["id"], "calls": c["calls"], "counts": c.get("counts", {}),
            "de": c["de"], "cq": c["cq"], "name": c.get("name"),
            "overs": overs if overs is not None else [{"at": 1000, "text": c["text"]}]}


HELLO = {"radio": "IC-7300", "radio_id": "ic7300", "listening": True, "error": None, "scope_error": None,
         "scope": True, "cw_pitch": 600, "channels": [CH], "received": [thr(CH)],
         "activity": [{"hz": 7_012_000, "db": 30, "keyed": True, "busy_s": 20, "last_s": 0, "spells": 2,
                       "toggles_per_s": 2, "duty": 0.5}],
         "log": [], "tx": None, "queue": [], "repeat": None, "radio_cw": {"wired": True}}


def sent():
    return b.js("__sent.splice(0)")


def key(k, target="'.cw-txhost'"):
    setup(f"({Q})({target}).dispatchEvent(new KeyboardEvent('keydown', {{key: '{k}', bubbles: true}}))")


def set_field(k, v):
    setup(f"(() => {{ const e = ({Q})('.cw-in[data-k=\"{k}\"]'); e.value = {json.dumps(v)}; e.dispatchEvent(new Event('change')); }})()")


try:
    b.goto(f"http://127.0.0.1:{web.server_address[1]}/")
    setup("""(() => {
      document.documentElement.dataset.theme = 'midnight';
      const s = document.createElement('style'); s.textContent = %s; document.head.appendChild(s);
      window.__impl = {}; window.addons = {register(n, impl) { window.__impl[n] = impl; }};
      document.body.innerHTML = '<div class="addon-body" id="j"></div>';
      localStorage.clear();
    })()""" % json.dumps(css))
    for f in ("static/common.js", "static/addons/cw.js"):
        setup((ROOT / f).read_text())
    setup("window.__toasts = []; window.toast = (m) => __toasts.push(m);")
    setup("window.__sent = []; window.__tunes = [];"
          " __impl.cw.mount(document.getElementById('j'), {send: (v, x) => __sent.push([v, x || null]),"
          " canTune: () => true, tune: (o) => { __tunes.push(o); return Promise.resolve({ok: true}); },"
          " rigs: () => window.__rigs || []});"
          " __impl.cw.hello(" + json.dumps(HELLO) + ")")

    ch = b.js(f"({TEXT})('.cw-ch')")
    check("a channel: frequency, speed, CQ, caller", all(w in ch for w in ("7030.10", "22 WPM", "CQ", "de N9ABC")), True)
    check("  its text, from the air, as text", EVIL in b.js(f"({TEXT})('.cw-ch .cw-text')"), True)
    check("  nothing ran, no element added", b.js("[window.__pwn, document.querySelectorAll('#j img').length]"), [None, 0])

    setup(f"({Q})('.cw-ch .cw-tune').click()")
    check("Zero-beat: api.tune at its radio frequency in CW, on 40 m, the add-on's radio",
          b.js("__tunes.splice(0)"), [{"band": "40m", "freq": 7_030_100, "mode": "CW", "radio": "ic7300"}])
    setup(f"({Q})('.cw-act .cw-tune').click()")
    check("Tune (on the band): the same, at the scope's frequency", [t["freq"] for t in b.js("__tunes.splice(0)")], [7_012_000])

    setup(f"({Q})('.cw-macro').click()")
    check("F1 with {MYCALL} empty: says so, sends nothing", (sent(), "{MYCALL}" in (b.js("__toasts.at(-1)") or "")), ([], True))
    set_field("mycall", "n0call")
    setup(f"({Q})('.cw-macro').click()")
    check("F1: {MYCALL} filled, sent at the speed set", sent(), [["send", {"text": "CQ CQ DE N0CALL N0CALL K", "wpm": 22}]])

    setup(f"({Q})('.cw-call').click()")
    check("a callsign clicked becomes {CALL}", b.js(f"({Q})('.cw-in[data-k=\"call\"]').value"), "N9ABC")
    setup("[...document.querySelectorAll('#j .cw-macro')][6].click()")
    setup("[...document.querySelectorAll('#j .cw-macro')][6].click()")
    check("{NR} counts up after each use, zero-padded", [x[1]["text"] for x in sent()],
          ["N9ABC 5NN 001", "N9ABC 5NN 002"])

    setup(f"(() => {{ const l = ({Q})('.cw-line'); l.focus(); l.value = 'tnx fer call'; }})()")
    setup("__impl.cw.event(" + json.dumps({"event": "text", "text": {"3": " QRZ"}, "channels": [{**CH, "text": "CQ QRZ"}]}) + ")")
    check("typing survives text arriving (value and focus)",
          b.js(f"[({Q})('.cw-line').value, document.activeElement === ({Q})('.cw-line')]"), ["tnx fer call", True])
    key("Enter", "'.cw-line'")
    check("Enter sends the line", sent(), [["send", {"text": "tnx fer call", "wpm": 22}]])
    check("  and clears it", b.js(f"({Q})('.cw-line').value"), "")

    key("F1")
    check("F1 in the panel sends the macro", [x[0] for x in sent()], ["send"])
    key("Escape")
    check("Esc sends abort", sent(), [["abort", None]])
    key("PageUp")
    check("PgUp: 2 WPM faster", b.js(f"({Q})('.cw-wpm').value"), "24")
    key("PageDown")
    key("PageDown")
    check("PgDn: 2 WPM slower", b.js(f"({Q})('.cw-wpm').value"), "20")

    setup(f"(() => {{ ({Q})('.cw-rep').checked = true; ({Q})('.cw-macro').click(); }})()")
    check("Repeat CQ on: F1 sends repeat and gap", sent(), [["send", {"text": "CQ CQ DE N0CALL N0CALL K", "wpm": 20,
                                                                      "repeat": 3, "gap": 8}]])

    setup("__impl.cw.event(" + json.dumps({"event": "tx", "tx": {"state": "refused", "why": "Not sent: " + EVIL},
                                             "queue": [], "repeat": None}) + ")")
    check("refused: the radio's reason, as text", b.js(f"({TEXT})('.cw-txstat')"), "Not sent: Not sent: " + EVIL)
    check("  nothing ran", b.js("[window.__pwn, document.querySelectorAll('#j img').length]"), [None, 0])
    setup("__impl.cw.event(" + json.dumps({"event": "tx", "tx": {"state": "sending", "text": "CQ TEST", "wpm": 20, "secs": 3.1},
                                             "queue": ["TU"], "repeat": None}) + ")")
    st = b.js(f"({TEXT})('.cw-txstat')")
    check("sending: what, how fast, how long; what waits", all(w in st for w in ("CQ TEST", "20 WPM", "3.1 s", "waiting: TU")), True)

    setup("__impl.cw.event(" + json.dumps({"event": "radio_cw", "radio_cw": {"wired": False}}) + ")")
    check("a radio without CW sending: says so", "isn't wired" in b.js(f"({TEXT})('.cw-txstat')"), True)
    setup(f"(() => {{ ({Q})('.cw-rep').checked = false; ({Q})('.cw-macro').click(); }})()")
    check("  and sends nothing", sent(), [])

    # --- whose call is whose, and what a key will send
    labels = b.js("[...document.querySelectorAll('#j .cw-field > span')].map((e) => e.textContent)")
    check("their station and mine, labelled apart",
          [x for x in labels if "call" in x.lower() or "name" in x.lower()], ["Their call", "Their name", "Your call", "Your name"])
    check("F1 shows what it will send", b.js(f"({TEXT})('.cw-macro .cw-prev')"), "CQ CQ DE N0CALL N0CALL K")
    check("F2 names the gap where a field is empty (your name, not set)", "NAME ‹your name› QTH" in b.js(
        "document.querySelectorAll('#j .cw-macro .cw-prev')[1].textContent"), True)

    # --- received text stays: the signal stops, comes back, the page redraws
    setup(f"({Q})('.cw-ch').__mark = 1")
    setup("__impl.cw.event(" + json.dumps({"event": "list", "channels": [], "activity": [],
                                             "received_live": [{"id": 103, "ch": None, "last": 1000}]}) + ")")
    check("its signal gone: the card and its text stay", (b.js("document.querySelectorAll('#j .cw-ch').length"),
          EVIL in b.js(f"({TEXT})('.cw-ch .cw-text')")), (1, True))
    check("  marked quiet, not live", (b.js(f"({Q})('.cw-ch').classList.contains('quiet')"),
                                       "quiet" in b.js(f"({TEXT})('.cw-ch-head')")), (True, True))
    check("  the same element, not rebuilt", b.js(f"({Q})('.cw-ch').__mark"), 1)
    back = {**CH, "id": 5, "text": "K"}
    up = {k: v for k, v in thr(CH).items() if k != "overs"}
    setup("__impl.cw.event(" + json.dumps({"event": "text", "text": {"5": "N5QQ DE N9ABC"}, "channels": [back],
                                             "received": [{**up, "ch": 5, "n": 2, "at": 1060, "text": "N5QQ DE N9ABC"}]}) + ")")
    lines = b.js("[...document.querySelectorAll('#j .cw-ch .cw-over')].map((e) => e.lastChild.textContent)")
    check("the station back: a new line on the same card, the first kept", (len(lines), lines[-1]), (2, "N5QQ DE N9ABC"))
    check("  each line has its time", b.js("document.querySelectorAll('#j .cw-ch .cw-at').length"), 2)
    check("  still the same element, now live", (b.js(f"({Q})('.cw-ch').__mark"), b.js(f"({Q})('.cw-ch').dataset.id")), (1, "5"))
    setup("__impl.cw.event(" + json.dumps({"event": "text", "text": {"5": " K"}, "channels": [back],
                                             "received": [{**up, "ch": 5, "n": 2, "at": 1060, "text": " K"}]}) + ")")
    check("  more of that over extends its line",
          b.js("[...document.querySelectorAll('#j .cw-ch .cw-said')].pop().textContent"), "N5QQ DE N9ABC K")
    # The station tidies finished words (CQTESTK7GM -> CQ TEST K7GM): the line
    # shows its whole over, not the raw piece appended.
    setup("__impl.cw.event(" + json.dumps({"event": "text", "text": {"5": " CQTESTK7GM "}, "channels": [back],
                                             "received": [{**up, "ch": 5, "n": 2, "at": 1060, "text": " CQTESTK7GM ",
                                                           "over": "N5QQ DE N9ABC K CQ TEST K7GM "}]}) + ")")
    check("  the station's tidied over replaces the line",
          b.js("[...document.querySelectorAll('#j .cw-ch .cw-said')].pop().textContent"), "N5QQ DE N9ABC K CQ TEST K7GM ")
    check("  and stays one line on the same card", (b.js("document.querySelectorAll('#j .cw-ch .cw-over').length"),
                                                    b.js(f"({Q})('.cw-ch').__mark")), (2, 1))
    setup("__impl.cw.event(" + json.dumps({"event": "received", "received": [thr(CH)]}) + ")")

    # --- the status card: frequency, mode, ready to send
    setup("__impl.cw.event(" + json.dumps({"event": "radio_cw", "radio_cw": {"wired": True, "license_class": "general"}}) + ")")
    setup("__impl.cw.event(" + json.dumps({"event": "list", "channels": [CH], "activity": [],
                                             "dial": {"freq": 7_074_000, "mode": "USB", "tx": False}}) + ")")
    hd = b.js(f"({TEXT})('.cw-headcard')")
    check("status card: frequency, mode, why it won't send", all(w in hd for w in ("7.074.000", "USB", "sending needs CW", "General")), True)
    # Its heading names what it lists (2026-12-12, UX build PR 3): it said
    # "Ready to send" over a list that could say the radio would not send.
    check("  its heading is CW setup, never a ready claim",
          (b.js(f"({Q})('.cw-ready .label').textContent"), "Ready to send" in hd, "Setup complete" in hd), ("CW setup", False, False))
    setup("__impl.cw.event(" + json.dumps({"event": "radio_cw", "radio_cw": {"wired": True}}) + ")")
    check("  no license class from the radio's server: General, said to be assumed",
          "General (assumed) privileges" in b.js(f"({TEXT})('.cw-headcard')"), True)
    setup("__impl.cw.event(" + json.dumps({"event": "radio_cw", "radio_cw": {"wired": True, "license_class": "general"}}) + ")")
    check("  a class it states: not assumed", "(assumed)" in b.js(f"({TEXT})('.cw-headcard')"), False)
    setup(f"({Q})('.cw-tocw').click()")
    check("Switch to CW: api.tune at the same frequency in CW", [(t["freq"], t["mode"]) for t in b.js("__tunes.splice(0)")],
          [(7_074_000, "CW")])
    setup("__impl.cw.event(" + json.dumps({"event": "list", "channels": [CH], "activity": [],
                                             "dial": {"freq": 7_030_000, "mode": "CW", "tx": True}}) + ")")
    check("on the air: the card says so", (b.js(f"({TEXT})('.cw-headcard')").count("ON THE AIR"),
          b.js(f"({Q})('.cw-headcard').classList.contains('onair')")), (1, True))

    # --- which radio CW sends on, beside the focus radio's pane (2026-12-12, UX build PR 4)
    check("owner: the focus radio is CW's own: no owner line", b.js(f"!!({Q})('.cw-owner')"), False)
    setup("window.__rigs = [{id: 'g90', name: 'G90', focus: true}, {id: 'ic7300', name: 'IC-7300', focus: false}];"
          " __impl.cw.rigs(window.__rigs)")
    check("  another radio has focus: the card says which radio the pane shows and which CW sends on",
          b.js(f"({TEXT})('.cw-owner')"), "Radio pane G90 · CW sends on IC-7300")
    setup("window.__rigs = [{id: 'ic7300', name: 'IC-7300', focus: true}]; __impl.cw.rigs(window.__rigs)")
    check("  the same radio again: gone", b.js(f"!!({Q})('.cw-owner')"), False)

    # --- a radio server older than CW sending
    setup("__impl.cw.event(" + json.dumps({"event": "radio_cw", "radio_cw": {}}) + ")")
    check("an old radio server: says to update", "older than this tab" in b.js(f"({TEXT})('.cw-txstat')"), True)
    setup(f"({Q})('.cw-macro').click()")
    check("  and sends nothing", sent(), [])

    # --- break-in and power
    setup("__impl.cw.event(" + json.dumps({"event": "radio_cw", "radio_cw": {"wired": True, "license_class": "general",
                                                                                "power_settable": True, "max_watts": 100}}) + ")")
    setup("__impl.cw.event(" + json.dumps({"event": "radio_set", "radio_set": {"power": 255, "bkin": 0}}) + ")")
    hd = b.js(f"({TEXT})('.cw-headcard')")
    check("break-in off: the ready list says CW won't key, and the power it sends at",
          ("Break-in off" in hd, "Sends at 25 W" in hd), (True, True))
    check("  the item marked not ready", b.js("[...document.querySelectorAll('#j .cw-check.no')].some((e) => e.textContent.includes('Break-in off'))"), True)
    sent()
    setup(f"({Q})('.cw-semi').click()")
    check("Set Semi: asks the add-on for break-in 1", sent(), [["bkin", {"v": 1}]])
    setup("__impl.cw.event(" + json.dumps({"event": "radio_set", "radio_set": {"power": 255, "bkin": 1}}) + ")")
    check("  break-in semi: ready, no button", ("Break-in Semi" in b.js(f"({TEXT})('.cw-headcard')"), b.js(f"!!({Q})('.cw-semi')")),
          (True, False))
    set_field("watts", "30")
    setup(f"({Q})('.cw-macro').click()")
    check("Send carries the power set beside the speed", [x[1].get("watts") for x in sent()], [30])
    set_field("watts", "900")
    check("  clamped to the radio's maximum", b.js("JSON.parse(localStorage.getItem('cw.tx')).watts"), 100)
    set_field("watts", "25")

    # --- macros edited in place
    setup(f"({Q})('.cw-edit').click()")
    setup(f"(() => {{ ({Q})('.cw-mlabel[data-i=\"5\"]').value = 'Rig'; ({Q})('.cw-mtext[data-i=\"5\"]').value = 'RIG IC7300 PWR 100W'; ({Q})('.cw-msave').click(); }})()")
    check("a macro edited in place and kept", b.js("JSON.parse(localStorage.getItem('cw.tx')).macros[5]"), ["Rig", "RIG IC7300 PWR 100W"])
    check("  and shown", "Rig" in b.js("document.querySelectorAll('#j .cw-macro')[5].textContent"), True)

    # --- their call and name fill from the signal you're listening to
    def lst(chs, freq=7_030_000):
        setup("__impl.cw.event(" + json.dumps({"event": "received", "received": [thr(c) for c in chs]}) + ")")
        setup("__impl.cw.event(" + json.dumps({"event": "list", "channels": chs, "activity": [],
                                                 "dial": {"freq": freq, "mode": "CW", "tx": False}}) + ")")

    def ch(i, rf, de=None, counts=None, name=None):
        return {**CH, "id": i, "rf": rf, "cq": False, "de": de, "calls": list(counts or {}), "counts": counts or {},
                "name": name, "text": "x"}
    their = f"({Q})('.cw-in[data-k=\"call\"]').value"
    set_field("call", "")
    set_field("name", "")
    lst([ch(10, 7_030_050, de="K7ZZZ", counts={"K7ZZZ": 1}, name="BOB")])
    check("the signal at the dial: their call from its DE", b.js(their), "K7ZZZ")
    check("  their name from its NAME", b.js(f"({Q})('.cw-in[data-k=\"name\"]').value"), "Bob")
    check("  marked auto, with where from", b.js(f"({TEXT})('.cw-autotag')"), "auto · 7030.05")
    check("  that card marked listening", b.js(f"({Q})('.cw-ch[data-id=\"10\"]').classList.contains('listening')"), True)
    lst([ch(10, 7_030_050, de="K7ZZZ"), ch(13, 7_032_000, de="W2FAR")])
    check("a signal 2 kHz off the dial: not the one you're listening to", b.js(their), "K7ZZZ")
    set_field("call", "w0me")
    lst([ch(10, 7_030_050, de="K7YYY")])
    check("a call you typed is kept", (b.js(their), b.js(f"({TEXT})('.cw-autotag')")), ("W0ME", "set by you"))
    lst([ch(10, 7_030_050, de="K7YYY"), ch(11, 7_031_000, counts={"N1ONE": 1, "N2TWO": 2})])
    setup(f"({Q})('.cw-ch[data-id=\"11\"] .cw-tune').click()")
    check("Zero-beat another signal: it fills again (no DE: the call heard twice)", b.js(their), "N2TWO")
    lst([ch(10, 7_030_050, de="K7YYY"), ch(11, 7_031_000, de="N0CALL", counts={"N0CALL": 3, "N2TWO": 2})])
    check("  your own call is never theirs", b.js(their), "N2TWO")
    lst([ch(12, 7_030_020, counts={"WI6ODE": 1})])
    setup(f"({Q})('.cw-ch[data-id=\"12\"] .cw-tune').click()")
    set_field("call", "")
    check("a call heard once, no DE (often a misread): not filled", b.js(their), "")
    setup(f"({Q})('.cw-ch[data-id=\"12\"] .cw-call').click()")
    check("  click it to take it anyway", (b.js(their), b.js(f"({TEXT})('.cw-autotag')")), ("WI6ODE", "set by you"))
finally:
    b.close()
    web.shutdown()

print(f"\n{'all passed' if not fails else f'{fails} FAILED'}")
sys.exit(1 if fails else 0)
