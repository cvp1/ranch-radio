"""The antenna compass (2026-12-21), in headless Chromium against the real
station.py: an antennas block whose advice file carries the model's whole
patterns (antennas.py compass()). No radio runs and nothing keys: the page
only reads. Checks:

  1. GET /compass/data: the token is required when the station has one; with
     it, the patterns, the antennas and what the switch is on
  2. the page opens on ?band=40m with 10°: one trace per antenna (2), the
     antenna the switch is on marked "on now"
  3. a second elevation (60°) doubles the traces, dashed, with a key; a
     fifth elevation drops the oldest (at most four)
  4. an antenna toggled off loses its traces; the last one can't be turned off
  5. 20 m: three antennas; hover reads every shown trace at that bearing and
     names the place near it
  6. the table: a row per place, the best antenna in bold
  7. 1366x700, 1280x660, 1536x800: nothing wider than the window, the rose
     whole on screen
  8. the distance chart: each elevation chip says its first hop (km, or mi
     from the page's units toggle, saved for every tab); a dashed
     first-hop ring per shown antenna; the measured layer's dots per kind,
     its key with counts, hours and "thin" under 30; hover names the grid;
     a broken heard file costs only the dots (the page says why)
  9. the test results (the heard file's trial block): a measured arc per
     sector with enough stations; the range and test tables, each result
     beside the model's; the two day-by-day charts and which predicts better;
     Corrected moves the traces with the model kept faint; a band without
     them, and a broken block, lose only this part
  10. the advice file without patterns (re-read on change): the page says
     why, and /compass/data is 404 with the reason

    python3 tests/compass_page_test.py [screenshot-dir]
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request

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
if SHOTS:
    os.makedirs(SHOTS, exist_ok=True)

TMP = tempfile.mkdtemp(prefix="compass-test-")
HOME = os.path.join(TMP, "home")
os.makedirs(HOME)
WEB, CDP = testkit.free_port(), testkit.free_port()
TOKEN = "t0ken-for-the-test"
BASE = f"http://127.0.0.1:{WEB}"
fails = 0


def check(name, got, want):
    global fails
    ok = got == want
    fails += not ok
    print(("ok   " if ok else "FAIL ") + name + ("" if ok else f"\n     got  {got!r}\n     want {want!r}"))


def row(g, n=180):
    return [g] * n


def advice(with_patterns=True):
    a = json.load(open(os.path.join(ROOT, "tests/fixtures/antenna-advice.json")))
    if with_patterns:
        lobe = [round(5 - abs(((b * 2) % 180) - 90) / 9, 1) for b in range(180)]   # two lobes, nulls N and S
        a["patterns"] = {
            "step_deg": 2, "elevations_deg": [3, 10, 30, 60, 90],
            "bands": {
                "40m": {"efhw": {str(e): lobe for e in (3, 10, 30, 60, 90)},
                        "fan": {str(e): row(-2.0 if e < 30 else 6.0) for e in (3, 10, 30, 60, 90)}},
                "20m": {"efhw": {str(e): lobe for e in (3, 10, 30, 60, 90)},
                        "fan": {str(e): row(-1.0) for e in (3, 10, 30, 60, 90)},
                        "loop": {str(e): row(1.0 if e < 30 else -8.0) for e in (3, 10, 30, 60, 90)}}},
            "places": [{"name": "Slovenia", "bearing_deg": 35, "km": 9721},
                       {"name": "Namibia", "bearing_deg": 92, "km": 14744},
                       {"name": "Japan", "bearing_deg": 310, "km": 9900}],
            "feed": {"fan": "150 ft LMR-400 + 25 ft RG-8", "loop": "Q-section + 200 ft"},
            "note": "Pattern gain in dBi; feed-line loss not subtracted."}
    return a


def heard():
    pt = lambda g, b, km, sp, hd, wk, snr=-10: {"g": g, "b": b, "km": km, "spotted": sp, "heard": hd, "worked": wk, "snr": snr}
    return {"version": 1, "generated": "2026-12-21T19:30:00Z", "since": "2026-12-17T02:59:33Z", "note": "Test layer.",
            "bands": {"20m": {
                "loop": {"counts": {"spotted": 120, "heard": 300, "worked": 2}, "squares": {"spotted": 2, "heard": 2, "worked": 1},
                         "hours": {"spotted": 6, "heard": 6},
                         "points": [pt("IO91", 35, 8600, 100, 200, 2), pt("PM95", 310, 9800, 20, 100, 0)]},
                "fan": {"counts": {"spotted": 12, "heard": 40, "worked": 0}, "squares": {"spotted": 1, "heard": 1, "worked": 0},
                        "hours": {"spotted": 2, "heard": 2},
                        "points": [pt("DM79", 20, 900, 12, 40, 0)]}}}}


def trial():
    """The heard file's test results: the loop measured on 20 m in one sector, one test, two days of history."""
    rch = lambda n, km: {"n": n, "typical": km // 2, "far": km, "max": km + 1000}
    rng = lambda km: {**rch(60, km), "hours": 5, "sectors": [None] * 1 + [rch(50, km)] + [None] * 10,
                      "days": [{"day": "2026-12-25", **rch(30, km - 500)}, {"day": "2026-12-28", **rch(40, km)}]}
    res = {"n": 90, "db": 2.0, "lo": 1.4, "hi": 2.6, "model": 2.1}
    cor = lambda c: [{"correction_db": c, "sd_db": 3.0, "receivers": 20, "days": 1, "basis": "early"}] * 12
    return {"version": 1, "generated": "2026-12-28T22:00:00Z", "note": "Test block.", "bands": {"20m": {
        "range": {"loop": {"spotted": rng(8000), "heard": None}, "fan": {"spotted": rng(4000), "heard": None}},
        "tests": [{"a": "fan", "b": "loop", "spotted": {**res, "days": [{"day": "2026-12-28", **res}]}, "heard": {**res, "db": -0.3, "lo": -0.9, "hi": 0.2, "days": []}}],
        "history": [{"day": "2026-12-25", "n": 90, "model": 6.0, "corrected": 6.2}, {"day": "2026-12-28", "n": 95, "model": 6.01, "corrected": 6.47}],
        "correction": {"efhw": cor(0.5), "fan": cor(-1.0), "loop": cor(3.0)}}}}


ADV = os.path.join(TMP, "antenna-advice.json")
HRD = os.path.join(TMP, "antenna-heard.json")
json.dump(heard(), open(HRD, "w"))
json.dump(advice(), open(ADV, "w"))
os.makedirs(os.path.join(HOME, ".local/state/radio-remote"), exist_ok=True)
json.dump({"r1": {"antenna": "fan", "since": 1766300000}},
          open(os.path.join(HOME, ".local/state/radio-remote/antenna-state.json"), "w"))
cfg = {"name": "Test Station",
       "radios": [{"id": "r1", "name": "R1", "web": testkit.free_port(), "device": "/dev/null"}],
       "antennas": {"list": [{"id": "efhw", "label": "80 m EFHW", "bands": ["80m", "40m", "20m", "15m", "10m"]},
                             {"id": "fan", "label": "40/20 m fan dipole", "bands": ["40m", "20m"]},
                             {"id": "loop", "label": "20 m delta loop", "bands": ["20m", "15m", "10m"]}],
                    "radios": {"r1": ["efhw", "fan", "loop"]}, "advice_file": ADV, "heard_file": HRD},
       "addons_state": os.path.join(TMP, "addons.json")}
cfg_path = os.path.join(TMP, "station.json")
json.dump(cfg, open(cfg_path, "w"))


def get(path):
    try:
        with urllib.request.urlopen(BASE + path, timeout=5) as r:
            return r.status, json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}")
    except (urllib.error.URLError, OSError):
        return 0, {}                      # not up yet


def shot(name):
    if SHOTS:
        b.screenshot(os.path.join(SHOTS, f"compass-{name}.png"))


TRACES = "document.querySelectorAll('#cp-chart polyline').length"
PRESSED = "(id) => [...document.querySelectorAll(`#${id} button[aria-pressed=\"true\"]`)].map((x) => x.dataset.v)"
ELEV = "(e) => document.querySelector(`#cp-elevs button[data-v=\"${e}\"]`).click()"

front = subprocess.Popen([sys.executable, "station.py", "--config", cfg_path, "--listen", str(WEB), "--token", TOKEN,
                          "--rigctl-port", str(testkit.free_port())],
                         cwd=ROOT, env=dict(os.environ, HOME=HOME), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
b = None
try:
    up = testkit.wait_for(lambda: get("/healthz")[0] in (200, 401), 20, 0.2)
    check("0. the station is up", up, True)

    # 1. the data route
    check("1. /compass/data without the token: 401", get("/compass/data")[0], 401)
    st, d = get(f"/compass/data?token={TOKEN}")
    check("   with it: patterns, antennas, the switch",
          (st, sorted(d["patterns"]["bands"]), [a["id"] for a in d["list"]], d["radios"]["r1"]["current"]),
          (200, ["20m", "40m"], ["efhw", "fan", "loop"], "fan"))

    b = Browser(CHROME, CDP, size="1366,700")
    b.goto(f"{BASE}/compass?band=40m&token={TOKEN}")
    # 2. opens on 40 m, 10 deg
    check("2. opens on 40 m at 10°, one trace per antenna",
          (b.wait(f"{TRACES} === 2 && 'ok'", 15), b.js(f"({PRESSED})('cp-bands')"), b.js(f"({PRESSED})('cp-elevs')")),
          ("ok", ["40m"], ["10"]))
    check("   the antenna the switch is on is marked",
          b.js("[...document.querySelectorAll('#cp-ants button')].map((x) => x.textContent)"),
          ["80 m EFHW", "40/20 m fan dipole · on now"])
    shot("40m-10")
    check("   the rose's labels and frame carry no stroke (app.css strokes every svg)",
          b.js("[getComputedStyle(document.querySelector('#cp-chart text')).stroke, "
               "getComputedStyle(document.querySelector('#cp-chart rect')).stroke]"), ["none", "none"])

    # 3. elevations
    b.js(f"({ELEV})('60')")
    check("3. 60° added: four traces, the second dashed, a key",
          (b.js(TRACES), b.js("[...document.querySelectorAll('#cp-chart polyline')].map((p) => p.getAttribute('stroke-dasharray'))"),
           b.js("document.querySelectorAll('#cp-dashkey span').length")),
          (4, ["", "", "7 4", "7 4"], 2))
    for e in ("3", "30", "90"):
        b.js(f"({ELEV})('{e}')")
    check("   a fifth elevation drops the oldest (10°): four shown",
          b.js(f"({PRESSED})('cp-elevs')"), ["3", "30", "60", "90"])
    b.js("[...document.querySelectorAll('#cp-elevs button')].forEach((x) => { if (x.getAttribute('aria-pressed') === 'true' && x.dataset.v !== '3') x.click(); })")
    check("   back to 3° alone", (b.js(f"({PRESSED})('cp-elevs')"), b.js(TRACES)), (["3"], 2))

    # 4. antenna toggles
    b.js("document.querySelectorAll('#cp-ants button')[1].click()")
    check("4. the fan off: its trace gone", (b.js(TRACES),
          b.js("[...document.querySelectorAll('#cp-chart polyline')].map((p) => p.dataset.ant)")), (1, ["efhw"]))
    b.js("document.querySelectorAll('#cp-ants button')[0].click()")
    check("   the last antenna can't be turned off", b.js(TRACES), 1)
    b.js("document.querySelectorAll('#cp-ants button')[1].click()")

    # 5. 20 m, hover
    b.js("[...document.querySelectorAll('#cp-bands button')].find((x) => x.textContent === '20m').click()")
    check("5. 20 m: three antennas", (b.js(TRACES), b.js("document.querySelectorAll('#cp-ants button').length")), (3, 3))
    tip = b.js("""(() => {
      const s = document.querySelector('#cp-chart'), m = s.getScreenCTM();
      const x = 360 + 150 * Math.sin(92 * Math.PI / 180), y = 300 - 150 * Math.cos(92 * Math.PI / 180);
      const p = s.createSVGPoint(); p.x = x; p.y = y; const c = p.matrixTransform(m);
      s.querySelector('rect').dispatchEvent(new PointerEvent('pointermove', {clientX: c.x, clientY: c.y, bubbles: true}));
      const t = document.querySelector('#cp-tip');
      return [t.style.display, t.querySelector('b').textContent, t.querySelectorAll('.row').length];
    })()""")
    check("   hover at 92°: a reading per shown trace, the place named", tip, ["block", "92° · Namibia", 3])
    shot("20m-hover")

    # 6. table
    b.js("[...document.querySelectorAll('#cp-views button')].find((x) => x.textContent === 'Table').click()")
    check("6. the table: a row per place, the best in bold",
          (b.js("document.querySelectorAll('#cp-table tbody tr').length"),
           b.js("document.querySelector('#cp-chart').style.display"),
           b.js("[...document.querySelectorAll('#cp-table tbody tr')].every((r) => r.querySelectorAll('td.best').length >= 1)")),
          (3, "none", True))
    b.js("[...document.querySelectorAll('#cp-views button')].find((x) => x.textContent === 'Charts').click()")

    # 7. laptop viewports
    for w, h in ((1366, 700), (1280, 660), (1536, 800)):
        b.call("Emulation.setDeviceMetricsOverride", width=w, height=h, deviceScaleFactor=1, mobile=False)
        r = b.js("(() => { const c = document.querySelector('#cp-chart').getBoundingClientRect(), "
                 "d = document.querySelector('#cp-dist').getBoundingClientRect(); "
                 "return [document.documentElement.scrollWidth <= innerWidth, c.left >= 0, c.right <= innerWidth + 0.5 && d.right <= innerWidth + 0.5, "
                 "[...document.querySelectorAll('.cp-bar')].every((e) => e.getBoundingClientRect().right <= innerWidth + 0.5)]; })()")
        check(f"7. {w}x{h}: nothing wider than the window, the rose on screen", r, [True, True, True, True])
        shot(f"{w}x{h}")

    # 8. distance
    b.call("Emulation.setDeviceMetricsOverride", width=1366, height=700, deviceScaleFactor=1, mobile=False)
    hops = b.js("Object.fromEntries([...document.querySelectorAll('#cp-elevs button')].map((x) => [x.dataset.v, x.querySelector('.hop').textContent]))")
    check("8. each elevation chip says its first hop (300 km layer): 3° ~3,200 km ... 90° local",
          (hops["3"], hops["10"], hops["30"], hops["60"], hops["90"]), ("~3,200 km", "~2,200 km", "~900 km", "local", "local"))
    check("   a dashed first-hop ring per shown antenna (20 m: three)",
          b.js("[...document.querySelectorAll('#cp-dist circle[data-hop]')].map((c) => c.dataset.hop)"), ["efhw", "fan", "loop"])
    DOTS = "[...document.querySelectorAll('#cp-dist circle[data-grid]')].map((c) => c.dataset.ant + ':' + c.dataset.grid)"
    check("   spotted dots: the loop's two squares, the fan's one",
          (b.js("document.querySelector('#cp-kindbox').hidden"), sorted(b.js(DOTS))), (False, ["fan:DM79", "loop:IO91", "loop:PM95"]))
    key = b.js("[...document.querySelectorAll('#cp-distkey div')].map((d) => d.textContent)")
    check("   the key: peak, first hop, count, squares, hours; the fan's 12 spots marked thin, efhw has none",
          key, ["80 m EFHW: peak 3°, first hop ~3,200 km · no spots on 20m yet",
                "40/20 m fan dipole: peak 3°, first hop ~3,200 km · 12 spots from 1 square in 2 h on air (thin: too few to judge)",
                "20 m delta loop: peak 3°, first hop ~3,200 km · 120 spots from 2 squares in 6 h on air"])
    b.js("[...document.querySelectorAll('#cp-kinds button')].find((x) => x.dataset.v === 'worked').click()")
    check("   worked: only the loop's IO91", b.js(DOTS), ["loop:IO91"])
    tip = b.js("""(() => {
      const s = document.querySelector('#cp-dist'), d = s.querySelector('circle[data-grid="IO91"]');
      const p = s.createSVGPoint(); p.x = +d.getAttribute('cx'); p.y = +d.getAttribute('cy');
      const c = p.matrixTransform(s.getScreenCTM());
      s.querySelector('rect').dispatchEvent(new PointerEvent('pointermove', {clientX: c.x, clientY: c.y, bubbles: true}));
      const t = document.querySelector('#cp-tip');
      return [t.style.display, t.querySelector('b').textContent, t.querySelector('.row').textContent];
    })()""")
    check("   hover a dot: the square, bearing, distance and the count", tip,
          ["block", "IO91 · 35° · 8,600 km", "20 m delta loop2 QSOs"])
    b.js("[...document.querySelectorAll('#cp-kinds button')].find((x) => x.dataset.v === 'spotted').click()")
    shot("distance")
    # Units: the station-wide km / mi pick, from the page's own toggle
    check("   units: km by default, the toggle shown",
          (b.js(f"({PRESSED})('cp-units')"), b.js("document.querySelector('#cp-unitbox').hidden")), (["km"], False))
    b.js("document.querySelector('#cp-units button[data-v=\"mi\"]').click()")
    hops = b.js("Object.fromEntries([...document.querySelectorAll('#cp-elevs button')].map((x) => [x.dataset.v, x.querySelector('.hop').textContent]))")
    check("   mi: hops rounded in miles, rings at round miles, the pick saved for every tab",
          (b.js(f"({PRESSED})('cp-units')"), hops["3"], hops["30"], hops["90"],
           b.js("[...document.querySelectorAll('#cp-dist circle[data-ring]')].map((c) => +c.dataset.ring)"),
           b.js("localStorage.getItem('rr.units')")),
          (["mi"], "~2,000 mi", "~600 mi", "local", [250, 500, 1000, 2500, 5000], "mi"))
    check("   mi: the key and the table say miles",
          (b.js("document.querySelector('#cp-distkey div').textContent.includes('first hop ~2,000 mi')"),),
          (True,))
    b.js("[...document.querySelectorAll('#cp-views button')].find((x) => x.textContent === 'Table').click()")
    check("   mi: the table's distances", b.js("[...document.querySelectorAll('#cp-table tbody tr')].map((r) => r.children[2].textContent)"),
          ["6,040 mi", "9,161 mi", "6,152 mi"])
    b.js("[...document.querySelectorAll('#cp-views button')].find((x) => x.textContent === 'Charts').click()")
    b.js("document.querySelector('#cp-units button[data-v=\"km\"]').click()")
    check("   back to km", b.js("document.querySelector('#cp-elevs button[data-v=\"3\"] .hop').textContent"), "~3,200 km")

    # 9. the test results
    check("9. no trial block: no tests section, no Gain pick",
          b.js("[document.querySelector('#cp-tests').hidden, document.querySelector('#cp-gainbox').hidden]"), [True, True])
    json.dump({**heard(), "trial": trial()}, open(HRD, "w"))
    b.goto(f"{BASE}/compass?band=20m&token={TOKEN}")
    check("   the measured arcs: one per antenna with stations there",
          (b.wait("!document.querySelector('#cp-tests').hidden && 'ok'", 10),
           b.js("[...document.querySelectorAll('#cp-dist path[data-far]')].map((p) => p.dataset.far)")), ("ok", ["fan", "loop"]))
    CELLS = "(id) => [...document.querySelectorAll(`#${id} tbody tr`)].map((r) => [...r.children].map((c) => c.textContent))"
    check("   the range table: the model's first hop beside the measured range; an antenna without says so",
          b.js(f"({CELLS})('cp-range')"),
          [["80 m EFHW", "~3,200 km", "too few stations yet"],
           ["40/20 m fan dipole", "~3,200 km", "2,000 km", "4,000 km", "5,000 km", "60", "5"],
           ["20 m delta loop", "~3,200 km", "4,000 km", "8,000 km", "9,000 km", "60", "5"]])
    check("   the test table: measured beside the model; a range across zero is a tie",
          b.js(f"({CELLS})('cp-ab')"), [["20 m delta loop vs 40/20 m fan dipole", "+2.0 dB", "+2.1 dB", "90", "−0.3 dB (tie)", "+2.1 dB", "90"]])
    check("   two day-by-day charts, no label past the edge; the correction is not oversold",
          (b.js("[...document.querySelectorAll('.cp-trend')].map((s) => s.querySelectorAll('polyline').length)"),
           b.js("[...document.querySelectorAll('.cp-trend')].every((s) => [...s.querySelectorAll('text')].every((t) => { const q = t.getBBox(); return q.x >= 0 && q.x + q.width <= 540; }))"),
           b.js("document.querySelector('#cp-verdict').textContent")),
          ([2, 2], True, "The correction does not beat the model yet; go by the model (6.47 against 6.01 dB)."))
    LOOP = "document.querySelector('#cp-chart polyline[data-ant=\"loop\"]').getAttribute('points')"
    model = b.js(LOOP)
    b.js("document.querySelector('#cp-gains button[data-v=\"corrected\"]').click()")
    check("   Corrected: the trace moves, the model alone stays as a faint line where it was",
          (b.js(LOOP) != model, b.js("document.querySelector('#cp-chart polyline[data-model=\"loop\"]').getAttribute('points')") == model), (True, True))
    shot("tests")
    b.js("[...document.querySelectorAll('#cp-bands button')].find((x) => x.textContent === '40m').click()")
    check("   40 m has none: the section and the pick go, the traces are the model's",
          b.js("[document.querySelector('#cp-tests').hidden, document.querySelector('#cp-gainbox').hidden, document.querySelectorAll('#cp-chart polyline[data-model]').length]"),
          [True, True, 0])
    bad = trial(); bad["bands"]["20m"]["history"][0]["model"] = "<b>6"
    json.dump({**heard(), "trial": bad}, open(HRD, "w"))
    b.goto(f"{BASE}/compass?band=20m&token={TOKEN}")
    check("   a broken block: the dots stay, the page says why",
          (b.wait("document.querySelectorAll('#cp-dist circle[data-grid]').length === 3 && 'ok'", 10), b.js("document.querySelector('#cp-tests').hidden"),
           b.js("[...document.querySelectorAll('#cp-notes li')].some((l) => l.textContent.startsWith('No test results: '))")), ("ok", True, True))
    open(HRD, "w").write("{not json")
    b.goto(f"{BASE}/compass?band=20m&token={TOKEN}")
    check("   a broken heard file: no dots, the rings stay, the page says why",
          (b.wait("document.querySelectorAll('#cp-dist circle[data-hop]').length === 3 && 'ok'", 10), b.js(DOTS),
           b.js("document.querySelector('#cp-kindbox').hidden"),
           b.js("[...document.querySelectorAll('#cp-notes li')].some((l) => l.textContent.includes(\"No measured layer: the heard file can't be read\"))")),
          ("ok", [], True, True))

    # 10. no patterns
    json.dump(advice(with_patterns=False), open(ADV, "w"))
    st, d = get(f"/compass/data?token={TOKEN}")
    check("10. no patterns: 404 with the reason", (st, d.get("error")),
          (404, "the advice file has no patterns (re-export it from the model)"))
    b.goto(f"{BASE}/compass?token={TOKEN}")
    check("   the page says why", b.wait("!document.querySelector('#cp-err').hidden && "
                                       "document.querySelector('#cp-err').textContent", 10),
          "No compass: the advice file has no patterns (re-export it from the model)")
finally:
    if b:
        b.close()
    front.terminate()
    try:
        front.wait(5)
    except subprocess.TimeoutExpired:
        front.kill()

print("\nPASS" if not fails else f"\n{fails} FAILED")
sys.exit(1 if fails else 0)
