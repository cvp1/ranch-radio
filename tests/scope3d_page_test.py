"""The scope's level window and the 3D waterfall (static/common.js scopeLevels /
scopeFloor, static/scope3d.js, static/app.js wf3d) in headless Chromium, on a
simulated IC-7300 page (tools/readme_screenshots.py, --sim: a scope):

  - levels: no scope_levels is the page's own window (3 under, 72); a radio's
    (the X6200's 5 under, 48, 8-bin groups) is taken; a broken one is ignored;
    the 8-bin floor is of power means (a carrier in one group lifts it)
  - 3D, the waterfall alone: a flat floor with one carrier, pushed as rows,
    draws the carrier standing up above the floor (coloured pixels over the
    carrier, none over the quiet band in the same rows) and the newest trace
    in the accent red; the noise floor is cut away (a flat band draws nothing)
  - the page: a radio without scope_3d starts in 2D with the 3D button off;
    the button turns 3D on (the waterfall canvas draws it) and the choice
    outlives a reload, per radio; with no scope (audio spectrum) it is off

    python3 tests/scope3d_page_test.py
"""
import json
import os
import shutil
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tests"))
sys.path.insert(0, os.path.join(ROOT, "tools"))
from cdp_browser import Browser  # noqa: E402
import readme_screenshots as RS  # noqa: E402

fails = 0


def check(name, got, want):
    global fails
    ok = got == want
    fails += not ok
    print(f"{'ok  ' if ok else 'FAIL'}  {name:58} got {got!r}" + ("" if ok else f" want {want!r}"))


LEVELS = """JSON.stringify([
  scopeLevels(null), scopeLevels({scope_levels: {below: 5, range: 48, group: 8}}),
  scopeLevels({scope_levels: {below: 'x', range: 0}}),
  Math.round(scopeFloor(Uint8Array.from({length: 64}, () => 40), 8)),
  Math.round(scopeFloor(Uint8Array.from({length: 64}, (_, i) => i < 8 ? 100 : 40), 8)),
  Math.round(scopeFloor(Uint8Array.from({length: 64}, (_, i) => i % 8 ? 40 : 70), 8)),
])"""

# A 3D picture of 40 rows of a flat floor (40) with a carrier 30 dB up at bins
# 500-503 of 1024, on a 600 x 240 canvas; what is drawn over the carrier's
# column and over a quiet column, in the trace rows above the floor.
PICTURE = """(() => {
  const w = new scope3d.Waterfall3D(), N = 1024, cv = document.createElement('canvas');
  cv.width = 600; cv.height = 240;
  const flat = new Uint8Array(N).fill(40), sig = Uint8Array.from({length: N}, (_, i) => i >= 500 && i < 504 ? 70 : 40);
  const view = {start: 0, end: 100000, cx: 300, range: 48, refs: [], label: String, mono: 'monospace', panel: [8, 9, 12]};
  const lo = 35, range = 48;
  // pixels that are not the background (its floor grid and walls): what the traces drew
  const lit = (img, x, y0, y1) => { let n = 0; const bg = w.bg.data; for (let y = y0; y < y1; y++) { const i = (y * 600 + x) * 4;
    if (Math.abs(img.data[i] - bg[i]) + Math.abs(img.data[i + 1] - bg[i + 1]) + Math.abs(img.data[i + 2] - bg[i + 2]) > 24) n++; } return n; };
  for (let r = 0; r < 40; r++) w.push(0, 100000, flat, lo, range);
  const c = cv.getContext('2d');
  w.draw(c, 600, 240, 1, view);
  const flatImg = c.getImageData(0, 0, 600, 240);
  w.clear();
  for (let r = 0; r < 40; r++) w.push(0, 100000, sig, lo, range);
  c.clearRect(0, 0, 600, 240);
  w.draw(c, 600, 240, 1, view);
  const img = c.getImageData(0, 0, 600, 240);
  const xs = Math.round(501.5 / N * 600);
  // the accent red of the newest trace at the carrier's top
  let red = 0; for (let y = 0; y < 220; y++) { const i = (y * 600 + xs) * 4; if (img.data[i] > 200 && img.data[i + 1] < 120 && img.data[i + 2] < 90) red++; }
  return JSON.stringify({carrier: lit(img, xs, 20, 200), quiet: lit(img, 100, 20, 200),
    flatCarrierCol: lit(flatImg, xs, 20, 200), red: red > 0});
})()"""

tmp = tempfile.mkdtemp(prefix="scope3d-page-")
sp = RS.free_port()
RS.stand_ins(sp)
p, port = RS.serve(f"http://127.0.0.1:{sp}", tmp, rig="ic7300")
b = Browser(RS.CHROME, RS.free_port(), size="1400,1000")
url = f"http://127.0.0.1:{port}/"
try:
    b.goto(url)
    b.wait("typeof scope !== 'undefined' && scope.n > 0", 30)
    lv = json.loads(b.js(LEVELS))
    check("levels: none is the page's own window", lv[0], {"below": 3, "range": 72, "group": 1, "radio": False})
    check("  the X6200's is taken", lv[1], {"below": 5, "range": 48, "group": 8, "radio": True})
    check("  a broken one is ignored", lv[2]["radio"], False)
    check("  floor of a flat line", lv[3], 40)
    check("  a carrier filling one group of eight: the 25th percentile stays", lv[4], 40)
    check("  a peak in every group lifts the power-mean floor", lv[5] > 50, True)

    pic = json.loads(b.js(PICTURE))
    check("3D: the carrier stands up (pixels over its column)", pic["carrier"] > 20, True)
    check("  the quiet band beside it: the floor cut away", pic["quiet"] < 6, True)
    check("  a flat band: nothing over that column", pic["flatCarrierCol"] < 6, True)
    check("  the newest trace in the accent red", pic["red"], True)

    s = json.loads(b.js("JSON.stringify({on: wf3d.on(), btn: document.querySelector('#btn-3d').classList.contains('on'), "
                        "shown: getComputedStyle(document.querySelector('#btn-3d')).display !== 'none'})"))
    check("page: no scope_3d starts in 2D, the button shown and off", s, {"on": False, "btn": False, "shown": True})
    b.js("document.querySelector('#btn-3d').click()")
    check("  the button turns 3D on", b.js("wf3d.on() && document.querySelector('#btn-3d').classList.contains('on')"), True)
    check("  the waterfall draws it", bool(b.wait("scope.d3.rows.length > 3", 10)), True)
    b.js("window.__beforeReload = true; location.reload()")
    b.wait("!window.__beforeReload && document.readyState === 'complete' && typeof wf3d !== 'undefined'", 20)
    check("  a reload keeps it, for this radio", b.js("wf3d.on()"), True)
    check("  stored by the radio's id", b.js("Object.keys(localStorage).filter((k) => k.startsWith('rr.wf3d.'))"),
          [b.js("'rr.wf3d.' + (CAPS.id || CAPS.name)")])
    check("no scope (audio spectrum): never 3D", b.js("(() => { const c = CAPS; CAPS = {...c, scope: false}; "
                                                       "const v = wf3d.on(); CAPS = c; return v; })()"), False)
finally:
    b.close()
    p.terminate()
    p.wait(10)
    shutil.rmtree(tmp, ignore_errors=True)

print(f"\n{'all passed' if not fails else f'{fails} FAILED'}")
sys.exit(1 if fails else 0)
