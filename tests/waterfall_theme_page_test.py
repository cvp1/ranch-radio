"""The waterfall's palette, picked apart from the page's theme (headless Chromium).

The theme menu has a second list, Waterfall (2026-12-15): "Match theme" (the
theme's --wf-stops, or the page's own) or a fixed palette, kept in this
browser as "rr.wf". Against a simulated IC-7300's page, with real clicks:

  W1. the menu lists Theme, Waterfall and Distance; "Match theme" is checked by default
      and the scope draws the page's own palette (its first colour 4,6,10)
  W2. a click on Viridis: stored, checked, and the live scope's colours
      change at once (first colour 68,1,84), no reload
  W3. a new page theme (X6200) leaves the picked palette alone
  W4. "Match theme" under the X6200 theme gives that theme's palette, and the
      fixed "X6200 (gauss)" palette is the same 256 colours (the copy in
      theme.js has not drifted from themes.css)
  W5. the pick survives a reload
  W8. a Nexus theme's Match theme is its paired Nexus palette (Console: Blue)
  W6. a pick repaints the whole waterfall already drawn, not only new rows:
      every pixel of the history is its level's colour in the new palette,
      read at once after the click (operator report, 2026-12-15: "it just
      doesn't change"; the control: before the pick, history rows are in
      the old palette)
  W7. the 3D view takes a picked palette, and its own Strength ramp again
      under "Match theme"
  W9. the Ranch theme: Match theme is the page's own palette; a picked one
      stays through the change

    python3 tests/waterfall_theme_page_test.py [screenshot-dir]
"""
import os
import shutil
import socket
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tests"))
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


def shot(name):
    if SHOTS:
        b.screenshot(os.path.join(SHOTS, f"waterfall-theme-{name}.png"))


def click(sel):
    """A real click at the middle of `sel`."""
    x, y = b.js(f"(() => {{ const r = document.querySelector({sel!r}).getBoundingClientRect(); "
                f"return [r.x + r.width / 2, r.y + r.height / 2]; }})()")
    for t in ("mousePressed", "mouseReleased"):
        b.call("Input.dispatchMouseEvent", type=t, x=x, y=y, button="left", clickCount=1)


def menu_open():
    if not b.js("!!document.querySelector('.theme-menu')"):
        click(".theme-pick > button")
        b.wait("!!document.querySelector('.theme-menu')", 3)


def pick(attr, val):
    menu_open()
    sel = f".theme-menu [{attr}=\"{val}\"]"
    b.js(f"document.querySelector({sel!r}).scrollIntoView({{block: 'nearest'}})")
    click(sel)
    time.sleep(0.2)


FIRST = "Array.from(scope.lut.slice(0, 3))"
# Pixels in history rows 20..100 not drawn in the current palette (their level's colour).
STALE = ("(() => { const n = scope.n, d = scope.octx.getImageData(0, 20, n, 80).data, lut = scope.lut; let bad = 0; "
         "for (let r = 0; r < 80; r++) for (let i = 0; i < n; i++) { const v = scope.lev[(r + 20) * n + i] * 3, p = (r * n + i) * 4; "
         "if (d[p] !== lut[v] || d[p + 1] !== lut[v + 1] || d[p + 2] !== lut[v + 2]) bad++; } return bad; })()")
DEEP = "(() => { const n = scope.n; return !!scope.lev && scope.lev.subarray(100 * n, 101 * n).some((v) => v > 0); })()"
CHECKED = "document.querySelector('.theme-menu [data-wf-id][aria-checked=\"true\"]')?.dataset.wfId"

web, rig = testkit.free_port(), testkit.free_port()
env = dict(os.environ)
env.pop("CC_OBS_TOKENS_FILE", None)
p = subprocess.Popen([sys.executable, "server.py", "--sim", "--rig", "ic7300",
                      "--listen", str(web), "--host", "127.0.0.1",
                      "--rigctl-port", str(rig), "--rigctl-host", "127.0.0.1"],
                     cwd=ROOT, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
for _ in range(600):
    try:
        socket.create_connection(("127.0.0.1", web), timeout=0.2).close()
        break
    except OSError:
        time.sleep(0.1)
b = Browser(CHROME, testkit.free_port(), size="1500,1000")
try:
    b.goto(f"http://127.0.0.1:{web}/")
    b.js("localStorage.removeItem('rr.wf'); localStorage.setItem('rr.theme', 'midnight')")
    b.goto(f"http://127.0.0.1:{web}/?r=1")
    b.wait("document.querySelector('#conn b')?.textContent === 'Connected'")

    # W1. Both lists; Match theme by default; the page's own palette.
    menu_open()
    check("W1. the menu has Theme, Nexus, Waterfall and Distance lists",
          b.js("[...document.querySelectorAll('.theme-menu .theme-head')].map((e) => e.textContent)"), ["Theme", "Nexus", "Waterfall", "Distance"])
    check("W1. eleven waterfall palettes", b.js("document.querySelectorAll('.theme-menu [data-wf-id]').length"), 11)
    check("W1. Match theme is checked by default", b.js(CHECKED), "theme")
    check("W1. the scope draws the page's own palette", b.js(FIRST), [4, 6, 10])
    shot("menu")

    # W2. Viridis: stored, checked, the live scope changes at once.
    pick("data-wf-id", "viridis")
    check("W2. stored in this browser", b.js("localStorage.getItem('rr.wf')"), "viridis")
    check("W2. the live scope takes it at once", b.js(FIRST), [68, 1, 84])
    menu_open()
    check("W2. Viridis is checked", b.js(CHECKED), "viridis")
    check("W2. the theme is unchanged", b.js("document.documentElement.dataset.theme"), "midnight")
    click(".theme-pick > button")       # close
    time.sleep(1)
    shot("viridis")

    # W3. A new page theme leaves the picked palette alone.
    pick("data-theme-id", "x6200")
    check("W3. the theme changed", b.js("document.documentElement.dataset.theme"), "x6200")
    check("W3. the waterfall stays Viridis", b.js(FIRST), [68, 1, 84])

    # W4. Match theme under X6200 is that theme's palette; the fixed copy matches it.
    pick("data-wf-id", "theme")
    check("W4. Match theme: the X6200 theme's palette", b.js(FIRST), [0, 0, 33])
    theme_lut = b.js("Array.from(theme.wfLut())")
    pick("data-wf-id", "x6200")
    check("W4. the fixed X6200 palette is the theme's, all 256 colours", b.js("Array.from(theme.wfLut())") == theme_lut, True)

    # W8. A Nexus theme's Match theme is its paired Nexus palette: Console -> Blue.
    pick("data-theme-id", "nx-console")
    check("W8. the theme changed", b.js("document.documentElement.dataset.theme"), "nx-console")
    pick("data-wf-id", "theme")        # W4 left the fixed X6200 palette picked
    check("W8. Match theme under Console: Nexus's Blue", b.js(FIRST), [0, 0, 16])
    blue_lut = b.js("Array.from(theme.wfLut())")
    pick("data-wf-id", "blue")
    check("W8. the fixed Blue palette is Console's, all 256 colours", b.js("Array.from(theme.wfLut())") == blue_lut, True)
    pick("data-wf-id", "theme")
    click(".theme-pick > button")       # close
    time.sleep(1)
    shot("nexus-console")

    # W6. A pick repaints the history at once.
    b.wait(DEEP, 40)                    # rows 20..100 hold real lines, not the blank
    pick("data-wf-id", "ranch")
    time.sleep(0.5)
    check("W6. the control: history all in the current palette", b.js(STALE), 0)
    b.js("theme.wfSet('gray')")         # the same path as the click, then read before the next frame lands
    check("W6. right after a pick, the whole history is in the new palette", b.js(STALE), 0)
    check("W6. and it is the new palette", b.js(FIRST), [0, 0, 0])

    # W7. The 3D view.
    pick("data-wf-id", "viridis")
    check("W7. 3D takes a picked palette", b.js("scope.d3.pal[0]"), [68, 1, 84])
    pick("data-wf-id", "theme")
    check("W7. Match theme: 3D's own Strength ramp", b.js("scope.d3.pal === scope3d.PAL"), True)

    # W9. The Ranch theme (2026-12-19) brings no palette of its own: under
    # Match theme, the page's own; a picked palette stays; the waterfall
    # palette that shares the name is not chosen for it.
    b.js("theme.set('ranch')")
    check("W9. Ranch, Match theme: the page's own palette", (b.js("theme.wfGet()"), b.js(FIRST)), ("theme", [4, 6, 10]))
    pick("data-wf-id", "viridis")
    b.js("theme.set('midnight'); theme.set('ranch')")
    check("W9. a picked palette survives a change to Ranch", (b.js("theme.wfGet()"), b.js(FIRST)), ("viridis", [68, 1, 84]))
    pick("data-wf-id", "theme")
    b.js("theme.set('midnight')")

    # W5. The pick survives a reload.
    pick("data-wf-id", "inferno")
    b.goto(f"http://127.0.0.1:{web}/?r=2")
    b.wait("typeof scope === 'object' && !!scope.lut", 10)
    check("W5. after a reload: still Inferno", (b.js("theme.wfGet()"), b.js(FIRST)), ("inferno", [0, 0, 4]))
finally:
    b.close()
    p.terminate()
    out = p.communicate(timeout=10)[0]
check("no server traceback", "Traceback" in out, False)

print("\nPASS" if not fails else f"\n{fails} FAILED")
sys.exit(1 if fails else 0)
