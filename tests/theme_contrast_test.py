"""Theme contrast by token pairs (2026-12-12, UX build PR 6b): every theme's
colours, read from the stylesheets themselves (classic is app.css's :root,
the others themes.css), checked with the WCAG 2 contrast ratio:

  - text and muted text on the page and on a panel (the panel's translucent
    fill composited over the page): at least 4.5:1, ordinary text
  - the accent on the page and on a panel: at least 3:1, as the opportunity
    dot (station.css .st-dot.opp) and a focus ring are graphics that must be
    seen, not read (WCAG 1.4.11)
  - a theme's own readout colour (the Nexus themes' frequency) on the page and
    on a panel, and text on its selected fill: at least 4.5:1

Dim (--dim) is decoration (placeholders, separators), not checked. Pure:
reads two files, no browser.

    python3 tests/theme_contrast_test.py
"""
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
fails = 0


def check(name, got, want):
    global fails
    ok = got == want
    fails += not ok
    print(f"{'ok  ' if ok else 'FAIL'}  {name:64} got {got!r}" + ("" if ok else f" want {want!r}"), flush=True)


def blocks(css, selector_re):
    """{name: {var: value}} for each block whose selector matches."""
    out = {}
    css = re.sub(r"/\*.*?\*/", "", css, flags=re.S)       # a comment before a selector is not part of it
    for m in re.finditer(r"([^{}]+)\{([^{}]*)\}", css):
        sel = m.group(1).strip()
        g = re.fullmatch(selector_re, sel)
        if not g:
            continue
        name = g.group(1) if g.groups() else "classic"
        vals = dict(re.findall(r"(--[\w-]+)\s*:\s*([^;]+);", m.group(2)))
        out.setdefault(name, {}).update({k: v.strip() for k, v in vals.items()})
    return out


def rgba(v):
    v = v.strip()
    if v.startswith("#"):
        h = v[1:]
        if len(h) == 3:
            h = "".join(c * 2 for c in h)
        return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16), 1.0)
    m = re.fullmatch(r"rgba?\(([^)]*)\)", v)
    parts = [p.strip() for p in m.group(1).split(",")]
    a = float(parts[3]) if len(parts) > 3 else 1.0
    return (float(parts[0]), float(parts[1]), float(parts[2]), a)


def over(top, bottom):
    a = top[3]
    return tuple(top[i] * a + bottom[i] * (1 - a) for i in range(3)) + (1.0,)


def lum(c):
    def ch(x):
        x /= 255
        return x / 12.92 if x <= 0.03928 else ((x + 0.055) / 1.055) ** 2.4
    return 0.2126 * ch(c[0]) + 0.7152 * ch(c[1]) + 0.0722 * ch(c[2])


def ratio(a, b):
    la, lb = sorted((lum(a), lum(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


# The formula itself, on pairs with known answers.
check("formula: white on black is 21:1", round(ratio(rgba("#fff"), rgba("#000")), 2), 21.0)
check("formula: #777 on white is about 4.48:1", round(ratio(rgba("#777777"), rgba("#ffffff")), 2), 4.48)

app = open(os.path.join(ROOT, "static/app.css")).read()               # literal paths: tests/affected.py follows them
themes_css = open(os.path.join(ROOT, "static/themes.css")).read()
classic = blocks(app, r":root")["classic"]
themes = {"classic": classic}
for name, vals in blocks(themes_css, r':root\[data-theme="([\w-]+)"\]').items():
    themes[name] = {**classic, **vals}
check("every theme found (classic and themes.css's)", len(themes) >= 7, True)

for name, t in sorted(themes.items()):
    bg = rgba(t["--bg"])
    panel = over(rgba(t["--panel"]), bg)
    worst = {}
    for tok, need in (("--text", 4.5), ("--muted", 4.5), ("--accent", 3.0)):
        c = rgba(t[tok])
        worst[tok] = round(min(ratio(c, bg), ratio(c, panel)), 2)
        check(f"{name}: {tok} on the page and a panel >= {need}", worst[tok] >= need, True)
    if "--readout" in t:
        r = rgba(t["--readout"])
        check(f"{name}: --readout on the page and a panel >= 4.5", min(ratio(r, bg), ratio(r, panel)) >= 4.5, True)
        check(f"{name}: text on the selected fill >= 4.5", ratio(rgba(t["--text"]), rgba(t["--sel-bg"])) >= 4.5, True)
    print(f"      {name}: " + ", ".join(f"{k[2:]} {v}" for k, v in worst.items()), flush=True)

print("\nPASS" if not fails else f"\n{fails} FAILED")
sys.exit(1 if fails else 0)
