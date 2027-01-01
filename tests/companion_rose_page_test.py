"""Companion's Heard rose and antenna record (2026-12-19, slice 03), in
headless Chromium against a scripted station (tests/fake_station.py) with the
real Rose add-on page script.

The Rose add-on's Heard layer (PSKReporter's reports of this station's
signal) is the same snapshot the Rose tab draws; Companion counts it for the
focus radio's band, every mode, this UTC hour and the 23 before. Fixture
(sample callsigns): 20 m has six reports in sector 13 (WNW) in the window,
40 m eighteen in sector 4 (E), 10 m none, and older cells that must not count.
Nothing transmits; no geolocation, no PSKReporter. Checks:

  H1. focus on 20 m: "20 m · Heard you · 24 h", "WNW · 6 of 6 reports",
      "PSKReporter · station-wide", one lobe, marked busiest, and the same in
      a list; a link to the Rose tab
  H2. focus on 40 m: "E · 18 of 18 reports"; 10 m: "No reports on 10 m in
      24 h" and no figure
  H3. the reason the station gives, with data kept: shown as a caveat
  H4. the Rose add-on switched off: "Rose is off", at once, no figure
  H5. on again with no Heard layer and a reason: "Reports unavailable" and why
  H6. the station link is replaced: "Waiting for reports" until the new
      hello's snapshot is in; then that snapshot, not the old one
  H7. the switch record: "Fan dipole · <age>", a band it isn't listed for is
      said, an unknown switch says "Switch unknown", a radio with no switch has
      no switch block; the model's estimate is apart, under its own heading
  H8. the antenna panel opens from Companion; nothing is sent; it links the
      antenna compass (on the radio's band) only when the view says there is one
  H9. the Rose tab's saved choices (rose.band, rose.source, ...) are unchanged
  H10. Rose not on this station: "Reports unavailable", no Rose link
  H11. the rose's drawing code fails to load: "Reports unavailable", and the
      rest of Companion still reads
  S1. (slice 06) the Shack: one line, Companion's own summary and words, with
      Open Rose and Open Companion, outside the radio cards
  S2. that line is below the on-air line, never in its place
  S3. Rose off: no line and no empty box
  W1. the Wall: the same summary, text only, nothing in it takes input
  W2. no reports on the focus radio's band: no Wall line
  H12. no command to any radio or the station throughout

    python3 tests/companion_rose_page_test.py [screenshot-dir]
"""
import datetime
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


def hour(back):
    t = datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(hours=back)
    return t.strftime("%Y-%m-%dT%H")


def heard_index(extra=()):
    """The Heard layer as the Rose add-on sends it (rose_heard view's shape)."""
    months = [hour(0), hour(23), hour(24), (datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(days=3)).strftime("%Y-%m-%d")]
    return {"bands": ["20m", "40m"], "modes": ["FT8"], "rings": [1000], "months": months, "spots": 120, "unplaced": 0,
            "cells": [[0, 0, 13, 0, 0, 4, 0, 0, 800, "N9ABC"], [0, 0, 13, 1, 0, 2, 0, 0, 700, "N9ABD"],
                      [0, 0, 4, 2, 0, 20, 0, 0, 600, "N9ABE"], [1, 0, 4, 0, 0, 18, 0, 0, 400, "N9ABF"],
                      [0, 0, 4, 3, 0, 90, 0, 0, 500, "N9ABG"], *extra]}


A = {"id": "a", "name": "IC-7300", "present": True, "rigctl": 4533, "shared": True, "winlink": False, "modems": []}
B = {"id": "b", "name": "G90", "present": True, "rigctl": 4534, "shared": False, "winlink": False, "modems": []}
ROSE = {"name": "rose", "label": "Rose", "title": "Where you're worked", "group": "tools", "css": True, "on": True, "error": None}
SINCE = (datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(minutes=40)).strftime("%Y-%m-%dT%H:%M:%SZ")
ANTENNAS = {"list": [{"id": "fan", "label": "Fan dipole", "bands": ["20m", "40m"]},
                     {"id": "vert", "label": "Vertical", "bands": ["20m", "40m", "10m"]}],
            "radios": {"a": {"options": ["fan", "vert"], "current": "fan", "since": SINCE}},
            "logsync_radio": "a", "note": None, "advice_error": None,
            "advice": {"generated": "2026-12-01T00:00:00Z", "confidence": "modeled", "confidence_note": "Modeled, not yet confirmed on air",
                       "antennas": {"fan": "Fan dipole", "vert": "Vertical"}, "path_kinds": {"dx": "long paths", "regional": "short paths"},
                       "bands": {"20m": {"dx": [{"from": 270, "to": 300, "pick": "fan", "margin_db": 2.1, "gain_dbi": {"fan": 5.0, "vert": 2.9}}],
                                         "regional": [{"from": 90, "to": 120, "pick": "either", "margin_db": 0.3, "gain_dbi": {"fan": 1.0, "vert": 0.7}}]}}}}
world = {"addons": [ROSE], "rose": {"ready": True, "bands": [], "modes": [], "months": [], "cells": [], "qsos": 0, "unplaced": 0,
                                    "heard": heard_index(), "heard_why": "", "heard_call": "N0CALL"},
         "antennas": ANTENNAS, "freq": {"a": 14_074_000, "b": 7_074_000}}


def station_hello():
    return {"config": {"name": "Test Station", "addons": world["addons"]}, "radios": [A, B], "shared_port": 4532,
            "packet": {"present": False, "configured": False}, "peers": [], "antennas": world["antennas"],
            "addons": {"rose": world["rose"]} if world["addons"] else {}}


def radio_hello(rid):
    return lambda: {"state": {"freq": world["freq"][rid], "mode": "USB", "data": True, "tx": False, "connected": True, "smeter": 60},
                    "config": {"caps": {"freq": [1_800_000, 54_000_000], "max_watts": 100}, "tx_stopped": None}}


def q(sel, prop="textContent"):
    return b.js(f"(() => {{ const e = document.querySelector({json.dumps(sel)}); return e ? e.{prop} : null; }})()")


def wait_text(sel, want, timeout=10):
    b.wait(f"document.querySelector({json.dumps(sel)})?.textContent === {json.dumps(want)}", timeout)
    return q(sel)


def shot(name):
    if SHOTS:
        b.screenshot(os.path.join(SHOTS, f"{name}.png"))


PEAK, TITLE, SRC = "#view-companion [data-k=heard-peak]", "#view-companion [data-k=heard-title]", "#view-companion [data-k=heard-src]"
st = FakeStation(WEB, station_hello, {"a": radio_hello("a"), "b": radio_hello("b")}).start()
b = Browser(CHROME, CDP, size="480,820")
try:
    b.call("Emulation.setDeviceMetricsOverride", width=480, height=820, deviceScaleFactor=1, mobile=False)
    b.goto(URL + "#/home")
    saved = {"rose.band": '"40m"', "rose.source": '"heard"', "rose.hwin": '"d7"', "rose.view": '"range"'}
    b.js(f"(() => {{ const s = {json.dumps(saved)}; for (const [k, v] of Object.entries(s)) localStorage.setItem('ic7300.' + k, v); "
         f"localStorage.setItem('rr-focus', 'a'); }})()")
    before = b.js("JSON.stringify(Object.fromEntries(Object.keys(localStorage).filter((k) => k.includes('rose.')).sort().map((k) => [k, localStorage.getItem(k)])))")
    b.goto(URL + "?r=1#/home/companion")

    # H1. 20 m.
    check("H1 title", wait_text(TITLE, "20 m · Heard you · 24 h", 15), "20 m · Heard you · 24 h")
    check("H1 the busiest direction, in words", wait_text(PEAK, "WNW · 6 of 6 reports"), "WNW · 6 of 6 reports")
    check("H1 the source", q(SRC), "PSKReporter · station-wide")
    check("H1 one lobe, marked busiest", b.js("[...document.querySelectorAll('#view-companion .cp-lobe')].map((p) => p.classList.contains('peak'))"), [True])
    check("H1 the lobe points WNW, at the outer ring", b.js(
        "(() => { const p = document.querySelector('#view-companion .cp-lobe').getAttribute('points').split(' ')[2].split(',').map(Number); "
        "return [Math.round(Math.hypot(p[0], p[1])), p[0] < 0, p[1] < 0]; })()"), [88, True, True])
    check("H1 the busiest lobe is the theme's accent, not the attention colour", b.js(
        "(() => { const p = getComputedStyle(document.querySelector('#view-companion .cp-lobe.peak')).fill, "
        "probe = document.createElement('i'); probe.style.color = 'var(--accent)'; document.body.append(probe); "
        "const a = getComputedStyle(probe).color; probe.remove(); return p === a; })()"), True)
    check("H1 the same in a list", b.js("[...document.querySelectorAll('#view-companion .cp-sr li')].map((l) => l.textContent)"), ["WNW: 6"])
    check("H1 the figure says what it is not", "not which antenna" in (q("#view-companion .cp-r-cap") or ""), True)
    check("H1 no 'updated' time is claimed", "pdated" in (q("#view-companion #cp-reports") or ""), False)
    check("H1 a link to the Rose tab", q("#view-companion .cp-r-link", "getAttribute('href')"), "#/rose")
    shot("companion-480-heard-20m")

    # H7. The switch record and, apart, the model.
    check("H7 last recorded switch", b.wait("/^Fan dipole · \\d+ min ago$/.test(document.querySelector('#view-companion [data-k=switch]')?.textContent || '')", 5), True)
    check("H7 the model is under its own heading", q("#view-companion .cp-model summary"), "Model estimate · MODELED")
    check("H7 its sector, margin and alternative", b.js("[...document.querySelectorAll('#view-companion .cp-m-rows li')].map((l) => l.textContent)"),
          ["DX 270–300°: Fan dipole by 2.1 dB · also Vertical", "Regional 90–120°: either antenna, within the margin"])
    check("H7 the model is closed by default", b.js("document.querySelector('#view-companion .cp-model').open"), False)

    # H13. A waiting placeholder takes less space than a real scope.
    b.js("theme.set('ranch')")
    for width, height, touch in [(360, 640, True), (390, 844, True), (480, 820, True),
                                 (480, 820, False), (720, 820, False), (1366, 700, False)]:
        b.call("Emulation.setTouchEmulationEnabled", enabled=touch)
        b.call("Emulation.setDeviceMetricsOverride", width=width, height=height, deviceScaleFactor=1, mobile=touch)
        st.radio("a", scope_frame(peak=42))
        b.wait("document.querySelector('#cp-scope canvas')?.clientHeight > 0", 5)
        b.js("new Promise(done => requestAnimationFrame(() => requestAnimationFrame(() => done(true))))")
        fit = b.js("""(() => {
          const v = document.querySelector('#view-companion'), nav = document.querySelector('#st-bottom');
          const rect = s => document.querySelector(s).getBoundingClientRect();
          const bottom = Math.min(v.getBoundingClientRect().bottom, nav.clientHeight ? nav.getBoundingClientRect().top : innerHeight);
          const needs = ['.rb-stop-btn', '.cp-dial', '#cp-route [data-k=fixed]', '#cp-route [data-k=shared]'];
          if (innerWidth >= 390) needs.push('#cp-scope canvas');
          if (innerWidth === 480 || innerWidth > 760) needs.push('.cp-rose svg', '.cp-r-peak', '.cp-a-now');
          const bad = needs.filter(s => !rect(s).height || rect(s).bottom > bottom || rect(s).top < 0);
          if (innerWidth >= 360 && innerWidth <= 480 && rect('.theme-pick').top >= rect('.brand').bottom)
            bad.push('palette row');
          if (v.scrollTop || v.scrollWidth > v.clientWidth + 1) bad.push('scroll');
          if ((rect('#cp-reports').left >= rect('#cp-radio').right) !== (innerWidth > 760)) bad.push('columns');
          if (matchMedia('(pointer: coarse)').matches) {
            for (const s of ['.cp-open', '.cp-r-link', '.cp-a-edit', '.cp-use', '.cp-exit'])
              if (rect(s).width < 44 || rect(s).height < 44) bad.push(s);
          }
          return bad;
        })()""")
        check(f"H13 fit {width} touch={touch}", fit, [])
        shot(f"companion-fit-{width}-{'touch' if touch else 'mouse'}")
    # A 720 x 640 window at 200% (360 x 320 CSS pixels). Even if the
    # headers take all the space, the instrument must be scrollable.
    b.call("Emulation.setTouchEmulationEnabled", enabled=True)
    b.call("Emulation.setDeviceMetricsOverride", width=360, height=320, deviceScaleFactor=2, mobile=True)
    st.radio("b", {"t": "state", "d": {"tx": True, "po": 100}})
    b.wait("!!document.querySelector('.rb-rig.tx .rb-release:not([hidden])')", 5)
    check("H13 zoom: scroll to the expanded model with STOP and Release still reachable", b.js("""(() => {
      const v = document.querySelector('#view-companion');
      v.querySelector('.cp-model').open = true;
      v.querySelector('.cp-m-rows li').scrollIntoView({block:'center'});
      document.body.scrollTop = document.body.scrollHeight;
      const nav = document.querySelector('#st-bottom').getBoundingClientRect();
      return ['.rb-stop-btn', '.rb-rig.tx .rb-release', '.cp-m-rows li'].every(s => {
        const e = document.querySelector(s), r = e.getBoundingClientRect();
        return r.top >= 0 && r.bottom <= nav.top && e.contains(document.elementFromPoint(r.x+r.width/2, r.y+r.height/2));
      }) && v.scrollWidth <= v.clientWidth;
    })()"""), True)
    shot("companion-zoom")
    b.js("document.querySelector('.cp-model').open=false; document.querySelector('#view-companion').scrollTop=0; document.body.scrollTop=0")
    st.radio("b", {"t": "state", "d": {"tx": False}})
    b.wait("!document.querySelector('.rb-rig.tx')", 5)
    b.call("Emulation.setTouchEmulationEnabled", enabled=False)
    b.call("Emulation.setDeviceMetricsOverride", width=480, height=820, deviceScaleFactor=1, mobile=False)
    b.js("theme.set('midnight')")

    # H2. 40 m (focus B) and 10 m (A retuned at the radio).
    b.js("document.querySelector(\"#view-companion .cp-use[data-id='b']\").click()")
    check("H2 40 m", wait_text(PEAK, "E · 18 of 18 reports"), "E · 18 of 18 reports")
    check("H7 a radio with no switch: no switch block", b.wait("document.querySelector('#view-companion .cp-ant').hidden", 5), True)
    b.js("document.querySelector(\"#view-companion .cp-use[data-id='a']\").click()")
    wait_text(PEAK, "WNW · 6 of 6 reports")
    st.radio("a", {"t": "state", "d": {"freq": 28_074_000}})
    check("H2 10 m: none in the window", wait_text(PEAK, "No reports on 10 m in 24 h"), "No reports on 10 m in 24 h")
    check("H2 10 m: no figure", q("#view-companion .cp-rose", "hidden"), True)
    check("H7 a band the switch's antenna isn't listed for is said", wait_text(
        "#view-companion .cp-a-warn", "Not listed for 10m: QSOs here are logged on the Vertical, the only one that is"), "Not listed for 10m: QSOs here are logged on the Vertical, the only one that is")
    st.radio("a", {"t": "state", "d": {"freq": 14_074_000}})
    wait_text(PEAK, "WNW · 6 of 6 reports")

    # H3. A reason with data kept.
    st.station({"t": "addon", "addon": "rose", "heard_why": "PSKReporter did not answer the last poll"})
    check("H3 the caveat", wait_text("#view-companion .cp-r-caveat", "PSKReporter did not answer the last poll"),
          "PSKReporter did not answer the last poll")
    check("H3 the data still shows", q(PEAK), "WNW · 6 of 6 reports")

    # H4. Off: at once.
    st.station({"t": "addon", "addon": "rose", "on": False})
    check("H4 Rose is off", wait_text(PEAK, "Rose is off", 3), "Rose is off")
    check("H4 no figure", q("#view-companion .cp-rose", "hidden"), True)
    check("H4 no Rose link", q("#view-companion .cp-r-link", "hidden"), True)
    # H5. On, no Heard layer, a reason.
    st.station({"t": "addon", "addon": "rose", "on": True, "snapshot": {**world["rose"], "heard": None,
                "heard_why": "The Heard source is off on this station"}})
    check("H5 unavailable", wait_text(PEAK, "Reports unavailable"), "Reports unavailable")
    check("H5 and why", q("#view-companion .cp-r-caveat"), "The Heard source is off on this station")
    st.station({"t": "addon", "addon": "rose", "on": True, "snapshot": world["rose"]})
    wait_text(PEAK, "WNW · 6 of 6 reports")

    # H6. A new station link: the old snapshot waits for the new one.
    world["rose"] = {**world["rose"], "heard": heard_index(extra=[[0, 0, 2, 0, 0, 9, 0, 0, 300, "N9ABH"]])}
    st.radio("b", {"t": "state", "d": {"tx": True, "po": 100}})
    b.wait("!!document.querySelector('#rig-bar .rb-rig.tx .rb-air:not([hidden])')", 5)
    b.js("document.querySelector('.cp-model').open = true; document.querySelector('.cp-a-edit').click()")
    b.wait("!!document.querySelector('#st-ant-pop .ap-opts button:enabled')", 5)
    st.close_station(refuse=True)
    check("H6 link down: waiting, not the old count", wait_text(PEAK, "Waiting for reports", 5), "Waiting for reports")
    cached = "cached · station offline"
    check("H6 cached record retains its age", "Fan dipole · " in q(".cp-a-now") and cached in q(".cp-a-now"), True)
    check("H6 cached estimate", cached in q(".cp-model summary"), True)
    check("H6 open panel marked offline", cached in q("#st-ant-pop"), True)
    check("H6 cannot edit", b.js("document.querySelector('.cp-a-edit').disabled && "
          "document.querySelectorAll('#st-ant-pop .ap-opts button:disabled').length === 2"), True)
    b.js("document.querySelector('#st-ant-pop .ap-opts button:last-child').click()")
    check("H6 B still transmitting", q(".rb-rig.tx .rb-air", "hidden"), False)
    check("H6 open panel leaves the safety strip clear", b.js(
        "document.querySelector('#st-ant-pop').getBoundingClientRect().top >= "
        "document.querySelector('#rig-bar').getBoundingClientRect().bottom"), True)
    shot("companion-offline-panel")
    world["antennas"] = {**ANTENNAS, "advice": None,
                         "radios": {"a": {"options": ["fan", "vert"], "current": "vert", "since": SINCE}}}
    st.station_down = False
    check("H6 the new hello's snapshot", wait_text(PEAK, "NE · 9 of 15 reports", 15), "NE · 9 of 15 reports")
    check("H6 replacement record", q(".cp-a-now").startswith("Vertical · ") and cached not in q(".cp-ant"), True)
    check("H6 old advice gone", "2.1 dB" in q(".cp-model"), False)
    check("H6 open panel fresh and editable", b.js("!document.querySelector('.cp-a-edit').disabled && "
          "!!document.querySelector('#st-ant-pop .ap-opts button:enabled') && "
          "document.querySelector('#st-ant-pop .ap-now').textContent.includes('Vertical')"), True)
    check("H6 no antenna write", st.station_sent, [])
    b.js("document.dispatchEvent(new KeyboardEvent('keydown', {key: 'Escape'}))")
    check("H6 B still on air after station reconnect", q(".rb-rig.tx .rb-air", "hidden"), False)
    st.radio("b", {"t": "state", "d": {"tx": False}})
    world["antennas"] = ANTENNAS

    # H7 (unknown). The switch not known.
    st.station({"t": "antennas", "antennas": {**ANTENNAS, "radios": {"a": {"options": ["fan", "vert"], "current": None, "since": None}}}})
    check("H7 unknown switch", wait_text("#view-companion [data-k=switch]", "Switch unknown"), "Switch unknown")
    shot("companion-480-switch-unknown")
    # H8. The antenna panel, from Companion; nothing sent.
    b.js("document.querySelector('#view-companion .cp-a-edit').click()")
    check("H8 the antenna panel opens", b.wait("!document.querySelector('#st-ant-pop').hidden", 5), True)
    check("H8 no patterns: no compass link", b.js("!!document.querySelector('#st-ant-pop .ap-compass')"), False)
    b.js("document.dispatchEvent(new KeyboardEvent('keydown', {key: 'Escape'}))")
    # The antenna compass (2026-12-21): linked when the view says there is one, on the radio's band.
    st.station({"t": "antennas", "antennas": {**ANTENNAS, "compass": True}})
    b.wait("document.querySelector('#view-companion [data-k=switch]')?.textContent.includes('Fan dipole') || true", 5)
    b.js("document.querySelector('#view-companion .cp-a-edit').click()")
    check("H8 compass in the view: the panel links it, on the radio's band, in a new tab",
          b.wait("(() => { const a = document.querySelector('#st-ant-pop .ap-compass'); "
                 "return a && [a.getAttribute('href'), a.target].join(' '); })()", 5), "compass?band=20m _blank")
    b.js("document.dispatchEvent(new KeyboardEvent('keydown', {key: 'Escape'}))")
    check("H8 no antenna write", st.station_sent, [])

    # H9. The Rose tab's choices are as they were.
    after = b.js("JSON.stringify(Object.fromEntries(Object.keys(localStorage).filter((k) => k.includes('rose.')).sort().map((k) => [k, localStorage.getItem(k)])))")
    check("H9 the Rose tab's saved choices are unchanged", after, before)
    # S1-S3 (slice 06). The Shack: one line, Companion's own summary; Open
    # Rose and Open Companion beside it, outside the cards.
    DIR = "document.querySelector('#mc-dir .mc-dir-text')?.textContent || ''"
    b.js("location.hash = '#/home/companion'")
    b.wait("!document.querySelector('#view-companion').hidden", 5)
    b.wait(f"document.querySelector({json.dumps(PEAK)})?.textContent.includes('reports')", 10)
    cp_peak = q(PEAK)
    cp_title = q(TITLE)
    b.js("location.hash = '#/home'")
    check("S1 the Shack says where the station was heard, as Companion does", b.wait(
        f"({DIR}) === {json.dumps(f'{cp_title}: {cp_peak} · PSKReporter · station-wide')}", 10) and True, True)
    check("S1 Open Rose and Open Companion, outside the cards",
          b.js("[!document.querySelector('#mc-dir .mc-dir-rose').hidden, document.querySelector('#mc-dir .mc-dir-rose').getAttribute('href'), "
               "document.querySelector('#mc-companion').textContent, !!document.querySelector('#mc-companion').closest('#st-cards'), "
               "!!document.querySelector('#mc-dir').closest('#st-cards')]"),
          [True, "#/rose", "Open Companion", False, False])
    check("S2 it sits below what is on the air, not in its place", b.js(
        "(() => { const a = document.querySelector('#mc-air').getBoundingClientRect(), d = document.querySelector('#mc-dir').getBoundingClientRect(); "
        "return d.top >= a.bottom - 1; })()"), True)
    st.station({"t": "addon", "addon": "rose", "on": False})
    check("S3 Rose off: no line, no empty box", b.wait("document.querySelector('#mc-dir').hidden", 5) and True, True)
    st.station({"t": "addon", "addon": "rose", "on": True, "snapshot": world["rose"]})
    b.wait("!document.querySelector('#mc-dir').hidden", 10)
    shot("shack-480-direction")
    check("S2 key 1 still opens the first card", b.js(
        "(() => { const h = document.querySelector('#st-cards .mc-card[data-href]').dataset.href; "
        "document.dispatchEvent(new KeyboardEvent('keydown', {key: '1', bubbles: true})); return location.hash === h; })()"), True)
    b.js("location.hash = '#/home'")

    # W1-W2 (slice 06). The Wall: the same line, text only, when it has reports.
    b.call("Emulation.setDeviceMetricsOverride", width=1366, height=768, deviceScaleFactor=1, mobile=False)
    b.js("location.hash = '#/wall'")
    b.wait("document.body.classList.contains('wall')", 5)
    check("W1 the Wall shows the same summary", b.wait(
        f"document.querySelector('#wall-dir').textContent === ({DIR})", 10) and True, True)
    check("W1 display only: nothing in it takes input", b.js(
        "document.querySelector('#wall-dir').querySelectorAll('a, button, input, [tabindex]').length"), 0)
    st.radio("a", {"t": "state", "d": {"freq": 28_074_000}})
    check("W2 no reports on the band: no line", b.wait("document.querySelector('#wall-dir').hidden", 5) and True, True)
    shot("wall-1366-no-direction")
    # Watch first, then retune: the header as it was when the line appeared.
    b.js("(() => { const d = document.querySelector('#wall-dir'); window.__wallAgree = undefined; "
         "const o = new MutationObserver(() => { if (!d.hidden) { o.disconnect(); "
         "window.__wallAgree = document.querySelector('#wall-radio').textContent.includes('14.074'); } }); "
         "o.observe(d, {attributes: true}); })()")
    st.radio("a", {"t": "state", "d": {"freq": 14_074_000}})
    b.wait("window.__wallAgree !== undefined", 5)
    check("W2 the line and the header agree the moment it shows", b.js("window.__wallAgree ?? 'never shown'"), True)
    shot("wall-1366-direction")
    check("W3 not a live region: changing counts are not announced", b.js(
        "!document.querySelector('#wall-dir').closest('[aria-live], [role=status], [role=log], [role=alert]')"), True)
    canv = "document.querySelectorAll('canvas').length"
    n0 = b.js(canv)
    b.call("Emulation.setDeviceMetricsOverride", width=1920, height=1080, deviceScaleFactor=1, mobile=False)
    check("W3 1920 x 1080: shown, same canvases", b.wait(
        f"getComputedStyle(document.querySelector('#wall-dir')).display !== 'none' && {canv} === {n0}", 5) and True, True)
    b.call("Emulation.setDeviceMetricsOverride", width=1366, height=700, deviceScaleFactor=1, mobile=False)
    check("W3 too short to fit (1366 x 700): not drawn", b.wait(
        "getComputedStyle(document.querySelector('#wall-dir')).display === 'none'", 5) and True, True)
    b.js("location.hash = '#/home/companion'")
    b.call("Emulation.setDeviceMetricsOverride", width=480, height=820, deviceScaleFactor=1, mobile=False)

    # H12.
    check("H12 no command to any radio", st.commands(), [])
    check("H12 no command to the station", st.station_sent, [])
finally:
    b.close()

# H10. No Rose on this station; H11. its drawing code fails to load.
world["addons"] = []
b = Browser(CHROME, testkit.free_port(), size="480,820")
try:
    b.goto(URL + "#/home/companion")
    check("H10 no Rose: unavailable", wait_text(PEAK, "Reports unavailable", 15), "Reports unavailable")
    check("H10 no Rose link", q("#view-companion .cp-r-link", "hidden"), True)
finally:
    b.close()
world["addons"] = [ROSE]
b = Browser(CHROME, testkit.free_port(), size="480,820")
try:
    b.call("Network.enable")
    b.call("Network.setBlockedURLs", urls=["*/static/ui/rose-view.js"])
    b.goto(URL + "#/home/companion")
    check("H11 the helper missing: unavailable", wait_text(PEAK, "Reports unavailable", 15), "Reports unavailable")
    check("H11 why", q("#view-companion .cp-r-caveat"), "The rose's drawing code didn't load")
    check("H11 the rest still reads", b.wait("document.querySelector('#view-companion [data-k=fixed]')?.textContent === 'Fixed IC-7300 4533'", 5), True)
    check("H12 no command", st.commands(), [])
finally:
    b.close()
    st.stop()

print("\nPASS" if not fails else f"\n{fails} FAILED")
sys.exit(1 if fails else 0)
