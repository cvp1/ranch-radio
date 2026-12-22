"""The Roster tab's table (static/addons/roster.js, roster.css), in a real
browser, from a roster the logbook sync builds out of JTDX decodes (the
needs index and decodes as in tests/map_page_test.py). No server: the page's
own CSS and script, a stub add-on registry, and send() recorded.

  hint      once there are rows, the page says a call opens its details and
            Reply asks JTDX to answer
  need      "New call" (the lowest tier, most rows) is quieter than a new
            DXCC; the rows stay in the roster's order
  controls  the Roster's checkboxes and alert select, and the Map's band and
            window selects, share one look (app.css .rr-select, .rr-check)
  narrow    at 390 px the Need column ends inside the screen: Entity, Grid,
            DF, Message, Age and (slice 05) Distance step aside, header and
            cells together; Call, To, dB and Need stay; at 1500 px every
            column shows
  inspect   a click on a callsign, or on the row's empty space, opens its
            call card and sends no Reply (2026-12-12, UX build PR 2); the
            card carries the row's distance and bearing (slice 05)
  filters   CQ only and alert sit in one "Filters" disclosure
            whose label says how many are on; open, it survives an update
  reply     each row's own Reply button ("Reply to <CALL> in JTDX") sends
            exactly one Reply with that row's key and call; a pushed update
            keeps a focused filter checkbox focused (it was replaced)
  touch     on a coarse pointer each callsign and Reply button is at least
            44 x 44 px, and none overlaps another (PR 6b)
  refuse    read-only: Reply disabled with the reason, nothing sent; the
            station's socket closed before the next snapshot: nothing sent;
            a page without static/ui/roster-actions.js: Reply unavailable

    python3 tests/roster_page_test.py [screenshot-dir]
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

import fake_jtdx as J  # noqa: E402
import logsync_cty as C  # noqa: E402
import logsync_needs as N  # noqa: E402
import logsync_roster as R  # noqa: E402
import logsync_udp as U  # noqa: E402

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


# ---- the roster, as the sync builds it: Japan worked and confirmed on 20m FT8
# in PM95, so JA5XYZ there is only a new call; VK2ABC is a new DXCC.
n = N.Needs(C.Cty((ROOT / "tests/fixtures/cty-sample.csv").read_text()))
n.add("JA1ABC", "20m", "FT8", "", "<GRIDSQUARE:4>PM95", True)
roster = R.Roster(needs=n)
roster.status(U.parse_status(J.status(dial=14_074_000, de="N0CALL", de_grid="FN31")))
for m in ("CQ JA5XYZ PM95", "N0CALL VK9NA -10", "CQ VK2ABC QF56"):
    roster.add(U.parse_decode(J.decode(msg=m)))
view = roster.view()
needs = {r["call"]: r["need"] for r in view["rows"]}
check("fixture: a new call and a new DXCC among the rows",
      (needs.get("JA5XYZ"), needs.get("VK2ABC")), ("call_band_mode", "dxcc"))

css = "".join((ROOT / f).read_text() for f in ("static/app.css", "static/themes.css", "static/addons/roster.css",
                                                "static/addons/map.css", "static/callcard.css"))


class Blank(http.server.BaseHTTPRequestHandler):
    """An empty page on a real origin: roster.js keeps its options in
    localStorage, which about:blank refuses."""

    def do_GET(self):
        body = b'<!doctype html><html><head><meta name="viewport" content="width=device-width, initial-scale=1"></head><body></body></html>'
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


web = http.server.ThreadingHTTPServer(("127.0.0.1", testkit.free_port()), Blank)
threading.Thread(target=web.serve_forever, daemon=True).start()
b = Browser(CHROME, testkit.free_port(), size="1500,1000")


def click(sel):
    """A real mouse click at the element's centre."""
    x, y = json.loads(b.js(f"(() => {{ const r = document.querySelector({json.dumps(sel)}).getBoundingClientRect(); "
                           "return JSON.stringify([r.x + r.width / 2, r.y + r.height / 2]); })()"))
    for t in ("mousePressed", "mouseReleased"):
        b.call("Input.dispatchMouseEvent", type=t, x=x, y=y, button="left", clickCount=1)


def setup(expr):
    """A step the checks stand on: a script error here is the test's, so stop."""
    r = b.js(expr)
    if isinstance(r, str) and r.startswith("JS error"):
        raise SystemExit(f"setup failed: {r}")
    return r


try:
    b.goto(f"http://127.0.0.1:{web.server_address[1]}/")
    setup("""(() => {
      document.documentElement.dataset.theme = 'midnight';
      const s = document.createElement('style'); s.textContent = %s; document.head.appendChild(s);
      document.body.style.margin = '0';
      window.esc = (s) => String(s ?? '').replace(/[&<>"]/g, (c) => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;'}[c]));
      window.toast = () => {}; window.__sent = []; window.send = (m) => window.__sent.push(m);
      window.__impl = {}; window.addons = {register(n, impl) { window.__impl[n] = impl; }};
      document.body.innerHTML = '<div class="panel addon addon-roster"><div class="addon-body" id="rs"></div></div>' +
        '<div class="panel addon addon-map"><div class="addon-body" id="mapbox" style="height:300px"></div></div>';
    })()""" % json.dumps(css))
    setup("window.rrAuth = {role: 'operator'}")
    setup((ROOT / "static/ui/roster-actions.js").read_text())
    setup((ROOT / "static/callcard.js").read_text())
    setup((ROOT / "static/basemaps.js").read_text() + "; window.basemaps = basemaps;")
    setup((ROOT / "static/addons/map.js").read_text())
    setup((ROOT / "static/addons/roster.js").read_text())
    setup("__impl.roster.mount(document.getElementById('rs')); __impl.roster.hello(" + json.dumps({"roster": view}) + ")")
    setup("__impl.map.mount(document.getElementById('mapbox')); "
         "__impl.map.hello({map: {me: 'FN31', band: '20m', showing: '20m', grids: {}, decodes: []}, pota: []})")
    b.wait("document.querySelectorAll('#rs .rs-row').length === 3 && !!document.querySelector('#mapbox .rm-band')", 10)

    SHOWN = "((e) => !!e && getComputedStyle(e).display !== 'none' && e.getBoundingClientRect().width > 0)"
    check("hint: what a call and Reply do, on the page",
          b.js(f"(() => {{ const h = [...document.querySelectorAll('#rs *')].find((e) => e.children.length === 0 && "
               "/Select a call for details/.test(e.textContent)); "
               f"return h ? [{SHOWN}(h), h.textContent] : null; }})()"),
          [True, "Select a call for details. Reply asks JTDX to answer."])

    NEED = ("(c) => { const r = [...document.querySelectorAll('#rs .rs-row')].find((x) => x.dataset.call === c); "
            "const t = r.querySelectorAll('td')[[...r.closest('table').querySelectorAll('th')].findIndex((h) => h.textContent === 'Need')]; "
            "const s = getComputedStyle(t); return [t.textContent, Number(s.fontWeight), s.color]; }")
    new_call, dxcc = b.js(f"({NEED})('JA5XYZ')"), b.js(f"({NEED})('VK2ABC')")
    dim = b.js("(() => { const e = document.createElement('i'); e.style.color = 'var(--dim)'; document.body.append(e); "
               "const c = getComputedStyle(e).color; e.remove(); return c; })()")
    check("need: 'New call' is quieter than 'New DXCC' (lighter, in the dim colour)",
          (new_call[0], dxcc[0], new_call[1] < dxcc[1], new_call[2]), ("New call", "New DXCC", True, dim))
    check("  the rows stay in the roster's order",
          b.js("[...document.querySelectorAll('#rs .rs-row')].map((r) => r.dataset.call)"), [r["call"] for r in view["rows"]])

    LOOK = ("(s) => { const e = document.querySelector(s), c = getComputedStyle(e); "
            "return [c.borderTopLeftRadius, c.fontFamily, c.backgroundColor, c.height]; }")
    looks = {s: b.js(f"({LOOK})('{s}')") for s in ("#rs .rs-alert", "#mapbox .rm-band", "#mapbox .rm-win")}
    plain = b.js("(() => { const e = document.createElement('select'); document.body.append(e); const c = getComputedStyle(e); "
                 "const r = [c.borderTopLeftRadius, c.fontFamily, c.backgroundColor, c.height]; e.remove(); return r; })()")
    check("controls: the Roster's alert and the Map's band and window selects look alike",
          len({json.dumps(v) for v in looks.values()}), 1)
    check("  and not like a bare select", looks["#rs .rs-alert"] != plain, True)
    accent = b.js("(() => { const e = document.createElement('i'); e.style.color = 'var(--accent)'; document.body.append(e); "
                  "const c = getComputedStyle(e).color; e.remove(); return c; })()")
    check("  the Roster's checkboxes take the theme's accent",
          b.js("[...document.querySelectorAll('#rs input[type=checkbox]')].map((e) => getComputedStyle(e).accentColor)"),
          [accent])

    COLS = ("[...document.querySelectorAll('#rs .rs-t th')].filter((h) => getComputedStyle(h).display !== 'none')"
            ".map((h) => h.textContent)")
    ALL = ["Call", "To", "Entity", "Grid", "Distance", "dB", "DF", "Need", "Message", "Age"]
    check("wide (1500 px): every column", b.js(COLS), ALL)
    BRG = ("(() => { const e = document.querySelector('#rs .rs-c-brg'); "
           "return [getComputedStyle(e).display, /^[\\d,]+ km \\d+°$/.test(e.parentElement.textContent)]; })()")
    FITS = "(() => { const t = document.querySelector('#rs .rs-t'); return t.scrollWidth <= t.parentElement.clientWidth; })()"
    check("  the distance has its bearing", b.js(BRG), ["inline", True])
    # In between (2026-11-30): a pane beside the radio on a laptop is about
    # 730 px, where all ten columns ran off its edge. The raw message and its
    # age go first.
    b.call("Emulation.setDeviceMetricsOverride", width=800, height=700, deviceScaleFactor=1, mobile=False)
    if not b.wait("matchMedia('(width: 800px)').matches", 5):
        raise SystemExit("setup failed: the page did not take the 800 px viewport")
    check("a pane on a laptop (800 px): every column but the raw message and its age",
          b.js(COLS), [c for c in ALL if c not in ("Message", "Age")])
    check("  the table ends inside it, the bearing still there", (b.js(FITS), b.js(BRG)), (True, ["inline", True]))
    # Beside the radio and the Map at 1920 (2026-12-22): 460 px. The entity is
    # back; the long need names ("Grid on band") still end inside.
    b.call("Emulation.setDeviceMetricsOverride", width=480, height=700, deviceScaleFactor=1, mobile=False)
    if not b.wait("matchMedia('(width: 480px)').matches", 5):
        raise SystemExit("setup failed: the page did not take the 480 px viewport")
    check("beside the Map on a wide screen (480 px): the entity stays, the bearing goes",
          (b.js(COLS), b.js(BRG)[0]), (["Call", "To", "Entity", "Distance", "dB", "Need"], "none"))
    check("  every row's Need ends inside, and the entity has some room",
          b.js("(() => { const p = document.querySelector('#rs .rs-t').parentElement.getBoundingClientRect(); return [...document.querySelectorAll('#rs .rs-row')].map((r) => "
               "{ const n = document.createRange(); n.selectNodeContents(r.querySelector('td.rs-need')); return n.getBoundingClientRect().right <= p.right && r.querySelector('td.rs-c-entity').clientWidth >= 50; }).every(Boolean); })()"), True)
    b.call("Emulation.setDeviceMetricsOverride", width=390, height=844, deviceScaleFactor=2, mobile=True)
    # The layout viewport (what CSS lays out in), not innerWidth: a phone zooms out
    # to fit a too-wide page, which is the very thing the checks below look for.
    if not b.wait("matchMedia('(width: 390px)').matches", 5):
        raise SystemExit("setup failed: the page did not take the 390 px viewport")
    # Slice 05 (2026-12-19): in a pane 360 px or narrower Distance steps aside
    # first, header and cells together (the call card has it), so Reply keeps
    # its spacing; the columns stay labelled.
    check("narrow (390 px): Call, To, dB and Need; Distance in the call card", b.js(COLS), ["Call", "To", "dB", "Need"])
    check("  every row has as many visible cells as the header",
          b.js("(() => { const vis = (e) => getComputedStyle(e).display !== 'none'; "
               "const h = [...document.querySelectorAll('#rs .rs-t th')].filter(vis).length; "
               "return [...document.querySelectorAll('#rs .rs-row')].every((r) => [...r.children].filter(vis).length === h); })()"), True)
    edge = b.js("(() => { const h = [...document.querySelectorAll('#rs .rs-t th')].find((x) => x.textContent === 'Need'); "
                "return Math.ceil(h.getBoundingClientRect().right); })()")
    check("  the Need column ends inside the screen", (edge <= 390, edge > 0), (True, True))
    # Narrower still (2026-11-30: a 388 px pane beside the radio and the Map
    # cut Need off): the bearing gives way, its number still in the page.
    check("  the bearing gives way to it; the table ends inside the screen", (b.js(BRG), b.js(FITS)), (["none", True], True))
    if SHOTS:
        b.screenshot(os.path.join(SHOTS, "roster-narrow.png"))
    b.call("Emulation.clearDeviceMetricsOverride")
    # The desk width back before any click by position: under load the clicks
    # below landed on the next row, or on the page, while it was still 390 px.
    if not b.wait("matchMedia('(width: 1500px)').matches && document.querySelector('#rs .rs-t').getBoundingClientRect().width > 1000", 10):
        raise SystemExit("setup failed: the page did not go back to 1500 px")

    tab = b.js("__impl.roster.tab()")
    check("tab: a new DXCC is an opportunity dot with its text, never the TX dot (2026-12-12, PR 3)",
          (tab.get("dot"), tab.get("title")),
          ("opp", next(f"{r['call']}: new DXCC" for r in view["rows"] if r["need"] == "dxcc")))
    key = next(r["key"] for r in view["rows"] if r["call"] == "VK2ABC")
    ROW = "#rs .rs-row[data-call=\"VK2ABC\"]"
    POP = "document.querySelector('.cc-pop')"
    sent = lambda: json.loads(b.js("JSON.stringify(window.__sent)"))  # noqa: E731
    replies = lambda: [m for m in sent() if m.get("do") == "reply"]  # noqa: E731
    click(f"{ROW} .rs-callbtn")
    check("inspect: a callsign click opens its call card",
          b.wait(f"{POP} && !{POP}.hidden && {POP}.querySelector('.cc-call')?.textContent", 5), "VK2ABC")
    check("  and sends no Reply (only the read-only lookup)", (replies(), [m["do"] for m in sent()]), ([], ["lookup"]))
    check("  focus moves into the card", b.js(f"{POP}.contains(document.activeElement)"), True)
    vk = next(r for r in view["rows"] if r["call"] == "VK2ABC")
    check("  the card carries the row's distance and bearing (slice 05: narrow panes drop the column)",
          b.js(f"{POP}.querySelector('.cc-dist')?.textContent"), f"Distance {vk['km']:,} km · {vk['bearing']}°")
    b.js("document.dispatchEvent(new KeyboardEvent('keydown', {key: 'Escape'}))")
    check("  Escape closes it and focus returns to the callsign",
          (b.js(f"{POP}.hidden"), b.js(f"document.activeElement === document.querySelector('{ROW} .rs-callbtn')")), (True, True))
    click(f"{ROW} .rs-need")
    check("  a click on the row's empty space inspects too, no Reply",
          (b.wait(f"{POP} && !{POP}.hidden", 5), replies()), (True, []))
    b.js("callcard.close()")

    check("reply: each row has its own Reply button, named for the call",
          b.js(f"document.querySelector('{ROW} .rs-reply')?.getAttribute('aria-label')"), "Reply to VK2ABC in JTDX")
    check("  enabled for a fresh CQ from an operator's page", b.js(f"document.querySelector('{ROW} .rs-reply').disabled"), False)
    click(f"{ROW} .rs-reply")
    check("  a click sends exactly one Reply, that row's key and call",
          replies(), [{"t": "addon", "addon": "roster", "do": "reply", "key": key, "call": "VK2ABC"}])
    check("  and opens no card", b.js(f"!{POP} || {POP}.hidden"), True)

    # The filters (slice 05): one labelled disclosure; how many are on in its label.
    SUM = "document.querySelector('#rs .rs-filters > summary').textContent"
    check("filters: one disclosure, closed, labelled", (b.js(SUM), b.js("document.querySelector('#rs .rs-filters').open")), ("Filters", False))
    b.js("document.querySelector('#rs .rs-filters > summary').click()")
    b.js("document.querySelector('#rs .rs-o[data-o=\"cq\"]').click()")
    check("  one on: said in its label", b.js(SUM), "Filters · 1 on")
    b.js("document.querySelector('#rs .rs-o[data-o=\"cq\"]').click()")
    check("  none on again", b.js(SUM), "Filters")
    # Needed only (2026-12-22): out of the filters, one press; the band
    # strip's needs (DXCC and grids) and whoever calls you, not every "New call".
    ND = "document.querySelector('#rs .rs-needed')"
    SHOW = "[...document.querySelectorAll('#rs .rs-row')].map((r) => r.dataset.call)"
    STRONG = {"dxcc", "dxcc_band", "dxcc_mode", "grid", "grid_band", "grid_mode"}
    every = b.js(SHOW)
    b.js(ND + ".click()")
    check("needed only: outside the filters, pressed, and only strong needs or calls to you",
          (b.js(f"[!!{ND}.closest('.rs-filters'), {ND}.getAttribute('aria-pressed')]"), sorted(b.js(SHOW))),
          ([False, "true"], sorted(r["call"] for r in view["rows"] if r["need"] in STRONG or r.get("to_me"))))
    check("  kept in this browser", b.js("JSON.parse(localStorage.getItem('roster.opts')).needs"), True)
    b.js(ND + ".click()")
    check("  off: every row again", (b.js(ND + ".getAttribute('aria-pressed')"), b.js(SHOW)), ("false", every))
    b.js("document.querySelector('#rs .rs-o[data-o=\"cq\"]').focus()")
    box = b.js("window.__box = document.querySelector('#rs .rs-o[data-o=\"cq\"]'); true")
    b.js("__impl.roster.event({roster: " + json.dumps(view) + "})")
    check("focus: a pushed update keeps the focused filter checkbox (same node, still focused)",
          b.js("[document.activeElement === window.__box, window.__box.isConnected]"), [True, True])
    press_space = ("(() => { const e = document.activeElement; e.click(); return e === window.__box && e.isConnected && "
                   "document.activeElement === e; })()")
    check("  and through its own toggle", b.js(press_space), True)
    check("  the open filters stay open through the update", b.js("document.querySelector('#rs .rs-filters').open"), True)
    b.js("window.__box.click()")

    n = len(sent())
    b.js("rrAuth.role = 'readonly'; dispatchEvent(new Event('rr:auth'))")
    check("read-only: Reply disabled, with the reason",
          b.js(f"(() => {{ const r = document.querySelector('{ROW} .rs-reply'); return [r.disabled, r.title]; }})()"),
          [True, "Read-only: unlock to operate."])
    b.js(f"document.querySelector('{ROW} .rs-reply').click()")
    check("  a click sends nothing", sent()[n:], [])
    b.js("rrAuth.role = 'operator'; dispatchEvent(new Event('rr:auth'))")
    check("  operator again: enabled", b.js(f"document.querySelector('{ROW} .rs-reply').disabled"), False)

    b.js("dispatchEvent(new Event('rr:station-closed'))")
    check("reconnect: the socket closed, Reply disabled until the next snapshot",
          b.js(f"document.querySelector('{ROW} .rs-reply').disabled"), True)
    b.js(f"(() => {{ const r = document.querySelector('{ROW} .rs-reply'); r.disabled = false; r.click(); }})()")
    check("  even a forced click sends nothing (decided again at the click)", sent()[n:], [])
    b.js("__impl.roster.hello(" + json.dumps({"roster": view}) + ")")
    check("  the next snapshot: enabled again", b.js(f"document.querySelector('{ROW} .rs-reply').disabled"), False)

    # Touch (2026-12-12, UX build PR 6b): on a coarse pointer every callsign
    # and Reply button is at least 44 x 44 px, and no two of them overlap.
    b.call("Emulation.setTouchEmulationEnabled", enabled=True, maxTouchPoints=5)
    check("touch: the page sees a coarse pointer", bool(b.wait("matchMedia('(pointer: coarse)').matches", 5)), True)
    boxes = b.js("[...document.querySelectorAll('#rs .rs-callbtn, #rs .rs-reply')].filter((e) => e.getClientRects().length)"
                 ".map((e) => { const r = e.getBoundingClientRect(); return [e.className, r.left, r.top, r.right, r.bottom]; })")
    small = [x[0] for x in boxes if x[3] - x[1] < 44 or x[4] - x[2] < 44]
    over = [(p[0], q[0]) for i, p in enumerate(boxes) for q in boxes[i + 1:]
            if min(p[3], q[3]) - max(p[1], q[1]) > 0.5 and min(p[4], q[4]) - max(p[2], q[2]) > 0.5]
    check("  every callsign and Reply button at least 44 x 44 px", (len(boxes) >= 6, small), (True, []))
    check("  no two of them overlap", over, [])
    b.call("Emulation.setTouchEmulationEnabled", enabled=False)
    b.wait("!matchMedia('(pointer: coarse)').matches", 5)

    # A page whose decision script failed to load: Reply unavailable, never a row reply.
    b.goto(f"http://127.0.0.1:{web.server_address[1]}/")
    setup("""(() => {
      window.esc = (s) => String(s ?? '').replace(/[&<>"]/g, (c) => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;'}[c]));
      window.toast = () => {}; window.__sent = []; window.send = (m) => window.__sent.push(m);
      window.rrAuth = {role: 'operator'};
      window.__impl = {}; window.addons = {register(n, impl) { window.__impl[n] = impl; }};
      document.body.innerHTML = '<div class="panel addon addon-roster"><div class="addon-body" id="rs"></div></div>';
    })()""")
    setup((ROOT / "static/callcard.js").read_text())
    setup((ROOT / "static/addons/roster.js").read_text())
    setup("__impl.roster.mount(document.getElementById('rs')); __impl.roster.hello(" + json.dumps({"roster": view}) + ")")
    b.wait("document.querySelectorAll('#rs .rs-row').length === 3", 10)
    check("no decision script: Reply disabled on every row",
          b.js("[...document.querySelectorAll('#rs .rs-reply')].map((r) => r.disabled)"), [True, True, True])
    b.js(f"(() => {{ const r = document.querySelector('{ROW} .rs-reply'); r.disabled = false; r.click(); "
         f"document.querySelector('{ROW} .rs-c-age').click(); }})()")
    check("  a forced click and a row click send no Reply", replies(), [])
finally:
    b.close()
    web.shutdown()

print(f"\n{'all ok' if not fails else f'{fails} FAILED'}", flush=True)
sys.exit(1 if fails else 0)
