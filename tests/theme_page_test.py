"""The theme picker (static/theme.js, static/themes.css) in headless Chromium,
on a simulated radio page (tools/readme_screenshots.py):

  - a browser with no choice gets the default (Midnight blue): the <html>
    data-theme, the accent CSS variable and the theme-color meta all say so
  - the top bar's picker lists every theme, the current one ticked
  - picking one changes the accent at once and closes the menu
  - the choice outlives a reload (localStorage "rr.theme")
  - an unknown stored value falls back to the default, not to no theme
  - Mint (classic) is app.css's own palette (no override)
  - X6200 (OpenX6X00) is the radio's RF.Guru look: its gold accent, and the
    waterfall in the radio's gauss palette (theme.wfLut, sampled from
    OpenX6X00's wf_palettes.c: index 0 0x000021, 128 0x52ad1f, 255 white),
    which the page's scope takes at once; other themes keep the page's own
  - a broken --wf-stops falls back to the page's own palette, never no palette
  - distance units (rr.units, 2026-12-16): km by default; the menu's
    Distance section picks miles, which theme.units.dist formats (1,000 mi
    for 1,609.344 km; one decimal under 10 with fine), fires rr-units, is
    stored and outlives a reload; an unknown stored value is km
  - the Nexus finish (2026-12-22): in an nx theme the frequency is Nexus's
    readout colour (Ember: amber, not its teal accent), panels and page are
    flat, a selected chip is the lighter fill with an accent underline, and
    the spectrum's ground is flat; on the air the frequency is still the TX
    red; back in Midnight blue every one of them is the page's own again
  - touch (PR 6b, 2026-12-12): on a coarse pointer the lock, Listen, STOP TX
    and PTT are each at least 44 x 44 px and none overlaps another; a button
    reached by Tab shows a focus ring; with reduced motion the lock's flash
    does not animate

    python3 tests/theme_page_test.py
"""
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


STATE = """(() => ({
  theme: document.documentElement.dataset.theme,
  accent: getComputedStyle(document.documentElement).getPropertyValue('--accent').trim(),
  meta: document.querySelector('meta[name="theme-color"]').content,
  open: !!document.querySelector('.theme-menu'),
}))()"""

tmp = tempfile.mkdtemp(prefix="theme-page-")
sp = RS.free_port()
RS.stand_ins(sp)
p, port = RS.serve(f"http://127.0.0.1:{sp}", tmp)
b = Browser(RS.CHROME, RS.free_port(), size="1400,900")
url = f"http://127.0.0.1:{port}/"
try:
    b.goto(url)
    b.wait("!!document.querySelector('.theme-pick button')")
    s = b.js(STATE)
    check("no choice: the default theme", s["theme"], "midnight")
    check("  its accent", s["accent"], "#6ea8ff")
    check("  the theme-color meta follows", s["meta"], "#060a18")

    b.js("document.querySelector('.theme-pick > button').click()")
    menu = b.js("[...document.querySelectorAll('.theme-menu [data-theme-id]')].map((e) => [e.dataset.themeId, e.classList.contains('on')])")
    check("the menu lists every theme", [m[0] for m in menu],
          ["midnight", "ranch", "classic", "amber", "sandstone", "aurora", "forest", "rose", "contrast", "x6200",
           "nx-amber-lcd", "nx-green-lcd", "nx-blue-vfd", "nx-midnight", "nx-slate", "nx-lagoon",
           "nx-ember", "nx-nebula", "nx-console"])
    check("  the current one ticked", [m[0] for m in menu if m[1]], ["midnight"])

    b.js("document.querySelector('.theme-menu [data-theme-id=\"amber\"]').click()")
    s = b.js(STATE)
    check("picking Amber applies it", (s["theme"], s["accent"]), ("amber", "#ffb547"))
    check("  and closes the menu", s["open"], False)
    check("  stored", b.js("localStorage.getItem('rr.theme')"), "amber")

    b.goto(url)
    b.wait("!!document.querySelector('.theme-pick button')")
    check("a reload keeps it", b.js(STATE)["theme"], "amber")

    check("units: km by default", (b.js("theme.units.get()"), b.js("theme.units.dist(1234.4)")), ("km", "1,234 km"))
    b.js("window.__units = []; window.addEventListener('rr-units', (e) => window.__units.push(e.detail))")
    b.js("document.querySelector('.theme-pick > button').click()")
    check("  the menu's Distance section, km ticked",
          b.js("[...document.querySelectorAll('.theme-menu [data-units-id]')].map((e) => [e.dataset.unitsId, e.classList.contains('on')])"),
          [["km", True], ["mi", False]])
    b.js("document.querySelector('.theme-menu [data-units-id=\"mi\"]').click()")
    check("  picking miles: stored, rr-units fired, the menu closed",
          (b.js("localStorage.getItem('rr.units')"), b.js("window.__units"), b.js("!!document.querySelector('.theme-pick.open')")),
          ("mi", ["mi"], False))
    check("  dist in miles; fine keeps a decimal under 10; bare is the number",
          [b.js("theme.units.dist(1609.344)"), b.js("theme.units.dist(8, { fine: true })"), b.js("theme.units.dist(1609.344, { bare: true })"),
           b.js("theme.units.dist(null)")],
          ["1,000 mi", "5.0 mi", "1,000", ""])
    b.goto(url)
    b.wait("!!document.querySelector('.theme-pick button')")
    check("  a reload keeps miles", b.js("theme.units.get()"), "mi")
    b.js("localStorage.setItem('rr.units', 'furlongs')")
    check("  an unknown stored unit is km", b.js("theme.units.get()"), "km")
    b.js("localStorage.removeItem('rr.units')")

    b.js("localStorage.setItem('rr.theme', 'neon-nonsense')")
    b.goto(url)
    b.wait("!!document.querySelector('.theme-pick button')")
    check("an unknown stored theme falls back to the default", b.js(STATE)["theme"], "midnight")

    # Ranch (2026-12-19): opt-in, after Midnight blue; the default stays
    # Midnight blue; a pick leaves the waterfall and distance choices alone.
    b.js("localStorage.setItem('rr.wf', 'viridis'); localStorage.setItem('rr.units', 'mi')")
    b.js("theme.set('ranch')")
    s = b.js(STATE)
    check("Ranch: applied, its accent and theme-color", (s["theme"], s["accent"], s["meta"]), ("ranch", "#ffad6a", "#10191c"))
    check("  stored as rr.theme; rr.wf and rr.units untouched",
          [b.js(f"localStorage.getItem('{k}')") for k in ("rr.theme", "rr.wf", "rr.units")], ["ranch", "viridis", "mi"])
    b.goto(url)
    b.wait("!!document.querySelector('.theme-pick button')")
    b.js("document.querySelector('.theme-pick > button').click()")
    check("  a reload keeps Ranch, ticked in the menu",
          (b.js(STATE)["theme"], [e for e in b.js("[...document.querySelectorAll('.theme-menu [data-theme-id].on')].map((e) => e.dataset.themeId)")]),
          ("ranch", ["ranch"]))
    b.js("document.querySelector('.theme-pick > button').click()")
    check("  the served stylesheet carries the Ranch block",
          b.js("fetch('static/themes.css', {cache: 'no-store'}).then((r) => r.text()).then((t) => t.includes(':root[data-theme=\"ranch\"]'))"), True)
    b.js("localStorage.removeItem('rr.wf'); localStorage.removeItem('rr.units')")

    b.js("theme.set('classic')")
    check("Mint (classic) is app.css's own accent", b.js(STATE)["accent"], "#39e1c6")
    LUT = "((l) => [0, 128, 255].map((i) => [l[i * 3], l[i * 3 + 1], l[i * 3 + 2]]))(%s)"
    page_own = [[4, 6, 10], [23, 149, 160], [255, 250, 240]]
    check("  the waterfall: the page's own palette", b.js(LUT % "theme.wfLut()"), page_own)

    b.js("theme.set('x6200')")
    s = b.js(STATE)
    check("X6200: the radio's gold accent", (s["theme"], s["accent"], s["meta"]), ("x6200", "#e5a823", "#08090c"))
    # The radio's gauss table: 0x000021 at 0, 0x5fa91d at 128, white at 255.
    check("  the waterfall: the radio's gauss palette", b.js(LUT % "theme.wfLut()"),
          [[0, 0, 33], [95, 169, 29], [255, 255, 255]])
    check("  the page's scope took it at once", b.js(LUT % "scope.lut"), [[0, 0, 33], [95, 169, 29], [255, 255, 255]])

    b.js("document.documentElement.style.setProperty('--wf-stops', '0 1 2, nonsense')")
    check("a broken --wf-stops: the page's own palette", b.js(LUT % "theme.wfLut()"), page_own)
    b.js("document.documentElement.style.removeProperty('--wf-stops')")

    # The Nexus finish (2026-12-22). The Midnight blue pass is the control: the same probe must differ there.
    LOOK = """(() => { const css = (q) => getComputedStyle(document.querySelector(q));
      const chip = document.createElement('button'); chip.className = 'chip on'; document.body.append(chip);
      const c = getComputedStyle(chip);
      const r = { freq: css('.freq').color, glow: css('.freq').textShadow !== 'none', panel: css('.panel').backgroundImage !== 'none',
        body: css('body').backgroundImage !== 'none', radius: css('.panel').borderTopLeftRadius, chip: c.backgroundColor,
        under: /inset/.test(c.boxShadow) && /-2px/.test(c.boxShadow), scope: SCOPE_BG };
      chip.remove(); return r; })()"""
    b.js("document.head.append(Object.assign(document.createElement('style'), {textContent: '*{transition:none !important}'}))")
    b.js("document.body.classList.remove('tx'); theme.set('nx-ember')")
    check("Nexus Ember: readout amber, flat, the selection its own fill and underline", b.js(LOOK),
          {"freq": "rgb(245, 184, 61)", "glow": False, "panel": False, "body": False, "radius": "12px",
           "chip": "rgb(51, 44, 39)", "under": True, "scope": "#1a1613"})
    b.js("document.body.classList.add('tx')")
    check("  on the air the frequency is the TX red", b.js("getComputedStyle(document.querySelector('.freq')).color"), "rgb(255, 77, 94)")
    b.js("document.body.classList.remove('tx'); theme.set('midnight')")
    m = b.js(LOOK)
    check("  Midnight blue keeps the page's own look",
          [m[k] for k in ("freq", "glow", "panel", "body", "radius", "under", "scope")],
          ["rgb(110, 168, 255)", True, True, True, "16px", False, ""])

    # Touch, focus and motion (2026-12-12, UX build PR 6b), on the radio page.
    b.call("Emulation.setTouchEmulationEnabled", enabled=True, maxTouchPoints=5)
    check("touch: the page sees a coarse pointer", bool(b.wait("matchMedia('(pointer: coarse)').matches", 5)), True)
    boxes = b.js("['#btn-lock', '#btn-listen', '#tx-stop', '#ptt'].map((s) => document.querySelector(s))"
                 ".filter((e) => e && e.getClientRects().length)"
                 ".map((e) => { const r = e.getBoundingClientRect(); return ['#' + e.id, r.left, r.top, r.right, r.bottom]; })")
    check("  the lock, Listen, STOP TX and PTT are on the page", sorted(x[0] for x in boxes), ["#btn-listen", "#btn-lock", "#ptt", "#tx-stop"])
    check("  each at least 44 x 44 px", [x[0] for x in boxes if x[3] - x[1] < 44 or x[4] - x[2] < 44], [])
    check("  no two overlap", [(p[0], q[0]) for i, p in enumerate(boxes) for q in boxes[i + 1:]
                               if min(p[3], q[3]) - max(p[1], q[1]) > 0.5 and min(p[4], q[4]) - max(p[2], q[2]) > 0.5], [])
    b.call("Emulation.setTouchEmulationEnabled", enabled=False)
    b.js("document.activeElement && document.activeElement.blur()")
    for _ in range(40):                                   # Tab until a button has the focus
        b.call("Input.dispatchKeyEvent", type="keyDown", key="Tab", code="Tab", windowsVirtualKeyCode=9)
        b.call("Input.dispatchKeyEvent", type="keyUp", key="Tab", code="Tab", windowsVirtualKeyCode=9)
        if b.js("document.activeElement?.tagName === 'BUTTON'"):
            break
    check("a button reached by Tab shows a focus ring",
          b.js("(() => { const e = document.activeElement, c = getComputedStyle(e); "
               "return e.tagName === 'BUTTON' && e.matches(':focus-visible') && c.outlineStyle !== 'none' && parseFloat(c.outlineWidth) >= 2; })()"), True)
    b.call("Emulation.setEmulatedMedia", features=[{"name": "prefers-reduced-motion", "value": "reduce"}])
    check("reduced motion: the lock's flash does not animate",
          b.js("(() => { const l = document.querySelector('#btn-lock'); l.classList.add('flash'); "
               "const d = parseFloat(getComputedStyle(l).animationDuration); l.classList.remove('flash'); return d < 0.01; })()"), True)
    b.call("Emulation.setEmulatedMedia", features=[])
    check("  without it, the flash runs half a second",
          b.js("(() => { const l = document.querySelector('#btn-lock'); l.classList.add('flash'); "
               "const d = getComputedStyle(l).animationDuration; l.classList.remove('flash'); return d; })()"), "0.5s")
finally:
    b.close()
    p.terminate()
    p.wait(10)
    shutil.rmtree(tmp, ignore_errors=True)

print(f"\n{'all passed' if not fails else f'{fails} FAILED'}")
sys.exit(1 if fails else 0)
