"""tests/affected.py: which runs a change touches.

  - a module's own tests, by import and by name (civ.py -> civ_safety_test and
    the ic7300 rerun; addons/logbook.py -> its addon and page tests)
  - a fake a test spawns by path (tests/fake_civ.py) reaches that test
  - a page asset reaches every page test, and an add-on's script its own tests;
    an add-on's own asset reaches only the page tests that name the add-on
  - a test belongs by name to the longest module stem it starts with:
    station_id_test is station_id.py's, not station.py's or station.css's
  - a file nothing tests (README.md) picks nothing; the harness picks everything
  - prose is not an edge: the catalog names every add-on file, and a test's
    docstring names its sibling test; neither may pull in the suite
  - the run list comes from tests/run_all.sh itself, reruns included

    python3 tests/affected_test.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import affected  # noqa: E402

fails = 0


def check(name, got, want):
    global fails
    ok = got == want
    fails += not ok
    print(f"{'ok  ' if ok else 'FAIL'} {name}" + ("" if ok else f"\n     got:  {got!r}\n     want: {want!r}"))


names = [n for n, _ in affected.runs()]
check("the run list has every tests/*_test.py and the reruns",
      ("civ_safety_test" in names, "civ_safety_ic7300" in names, "rigctl_contract_g90" in names),
      (True, True, True))

civ = affected.select(["civ.py"])
check("civ.py: its safety test and the ic7300 rerun", ("civ_safety_test" in civ, "civ_safety_ic7300" in civ), (True, True))
check("  not a test that spawns no radio server", [n for n in civ if n in ("logbook_addon_test", "hostfile_safety_test", "ci_shard_test")], [])

lb = affected.select(["addons/logbook.py"])
check("addons/logbook.py: its own tests", ("logbook_addon_test" in lb, "logbook_page_test" in lb), (True, True))
check("  a handful, not the suite (the catalog's prose is not an edge)", len(lb) < 8, True)
check("  never civ_safety_test", "civ_safety_test" in lb, False)

# The logbook sync is a seam (station.py and render.py load it by name, as
# addons/__init__.py loads an add-on): a change to it is a logging change and
# must not select the transmit, rig or Winlink tests. If one of these fails, a
# static import of logsync* crept back into a file the radio server or the
# station pulls in: fix the edge, don't widen this list.
TX_FAMILY = ("civ_safety", "tx_", "rigctl_contract", "winlink_", "server_guard", "shutdown_test")
for f in ("logsync.py", "logsync_config.py", "logsync_udp.py", "logsync_ledger.py", "logsync_adif.py",
          "tests/fake_jtdx.py", "tests/fake_wavelog.py", "tests/fake_qrz.py", "tests/fake_lotw.py",
          "tests/fake_tqsl.py"):
    sel = affected.select([f])
    check(f"{f}: logsync_test, and no transmit/rig/Winlink test",
          ("logsync_test" in sel, [n for n in sel if n.startswith(TX_FAMILY)]), (True, []))
    # 13: render loads logsync_config by name to validate a host's logsync
    # block, so every render-module test (vara, js8, and bbs_only_station,
    # which renders a radio-less host: 2026-12-13) is a real consumer.
    check(f"  {f}: a handful, not the suite", len(sel) <= 13, True)


sel = affected.select(["logsync_settings.py"])
check("logsync_settings.py (the Logbook tab's settings): its own test, no transmit/rig/Winlink test",
      ("logsync_settings_test" in sel, [n for n in sel if n.startswith(TX_FAMILY)], len(sel) <= 10), (True, [], True))


for f, t in (("logsync_cty.py", "logsync_needs_test"), ("logsync_needs.py", "logsync_needs_test"),
             ("logsync_refdata.py", "logsync_needs_test"), ("tests/fixtures/cty-sample.csv", "logsync_needs_test"),
             ("logsync_roster.py", "logsync_roster_test"), ("addons/roster.py", "logsync_roster_test"),
             ("addons/map.py", "map_page_test")):
    sel = affected.select([f])
    # 11: logsync_rose (the Rose tab) is a real consumer of needs and cty, for
    # the mode labels it shares with Grids (2026-12-16).
    check(f"{f} (needs and roster): {t}, no transmit/rig/Winlink test",
          (t in sel, [n for n in sel if n.startswith(TX_FAMILY)], len(sel) <= 11), (True, [], True))


def _static_imports(path):
    import ast
    tree = ast.parse((affected.ROOT / path).read_text())
    return sorted({a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names
                   if a.name.startswith("logsync")} |
                  {n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)
                   and (n.module or "").startswith("logsync")})


check("station.py and render.py never import logsync* statically (the seam)",
      (_static_imports("station.py"), _static_imports("ranch_radio/render.py")), ([], []))

check("a fake reaches the test that spawns it", "civ_safety_test" in affected.select(["tests/fake_civ.py"]), True)
xa = affected.select(["tests/fake_xara.py"])
check("tests/fake_xara.py: the tests that spawn it", ("winlink_vara_test" in xa, "winlink_page_test" in xa), (True, True))
check("  not every testkit user (fake_pat only names it in prose)",
      [n for n in xa if n in ("mesh_test", "logsync_test", "uvpro_test", "opengd77_test")], [])

app = affected.select(["static/app.js"])
page = [n for n, _ in affected.runs() if n.endswith("_page_test")]
# The compass and the packet pages load neither app.js nor index.html.
OTHER = ["packet_messages_manage_page_test", "packet_messages_page_test", "packet_page_test",
         "packet_probe_page_test", "xss_render_page_test"]
check("the radio page's script: every page test that opens that page", [n for n in page if n not in app and n not in OTHER], [])
theme = affected.select(["static/theme.js"])
check("a script every page loads: every page test", [n for n in page if n not in theme], [])
cmp_ = affected.select(["static/compass.html", "static/compass.js"])
check("the compass page: its own test, not every test that runs a station",
      ("compass_page_test" in cmp_, [n for n in ("station_page_test", "winlink_page_test", "wall_page_test") if n in cmp_]), (True, []))
st = affected.select(["static/station.js"])
check("the station page's script: its page tests, not those of a radio server alone",
      ("station_page_test" in st, "operate_page_test" in st, "tx_level_page_test" in st, "mesh_page_test" in st), (True, True, False, False))
check("  and none of the server's own (station_audio_test, a Mac test), nor the transmit-safety test for the radio page",
      ("station_audio_test" in st, "station_audio_test" in affected.select(["station.py"]),
       "civ_safety_test" in app, "civ_safety_test" in affected.select(["server.py"])), (False, True, False, True))
css0 = affected.select(["static/app.css"])
check("a stylesheet: the page tests that measure layout, not those that only read text",
      ("operate_widths_page_test" in css0, "theme_contrast_test" in css0, "propagation_page_test" in css0, "logbook_page_test" in css0),
      (True, True, False, False))
check("  and not a test that opens no page", [n for n in app if n in ("aprs_test", "ax25_link_test", "qmx_test", "igate_test")], [])
uv = affected.select(["static/addons/uvpro.js"])
check("an add-on's script: its own tests too", ("uvpro_test" in uv, "uvpro_page_test" in uv), (True, True))
# 2026-11-24: an add-on's own CSS picked every page test (~40 browser runs),
# though a page loads it only where that add-on is configured.
js8 = affected.select(["static/addons/js8call.css"])
check("an add-on's own asset: only the page tests that load it",
      ([n for n in js8 if n.endswith("_page_test")], "js8call_addon_test" in js8), (["js8call_page_test"], True))
check("  not the page tests of other tabs", [n for n in ("mesh_page_test", "station_page_test", "winlink_page_test") if n in js8], [])
check("  the add-on registry is still every page's that loads it",
      [n for n in page if n not in affected.select(["static/addons.js"]) and n not in OTHER], [])
# 2026-12-12 (UX build, PR 280): demo_test clicks the Roster on a real page
# but isn't named *_page_test, so a change to roster.js didn't pick it and CI
# caught what the affected set missed. A test that drives Chromium
# (tests/cdp_browser.py) is a page test, whatever its name.
check("a test that drives a browser is a page test: a page asset picks it",
      ("demo_test" in app, "auth_roles_test" in app), (True, True))
check("  and an add-on's script picks it when it names the add-on",
      ("demo_test" in affected.select(["static/addons/roster.js"]),
       "demo_test" in affected.select(["static/addons/js8call.css"])), (True, False))

# The radio server is the transmitting process: a Winlink feature (its listen
# plans, the P2P directory, the Pat engine) is not on its import path. The
# server takes only winlink_tail.py (the session's station-ID tail), and
# render.py loads the features' checkers by name. If one of these fails, a
# static import crept back into server.py, render.py or winlink_tail.py: fix
# the edge, don't widen this list.
TX_FAMILY = ("civ_safety", "tx_", "rigctl_contract")
for f in ("listen_plan.py", "p2p_directory.py", "p2p_directory_config.py", "winlink.py"):
    check(f"{f}: no transmit-safety or rig-contract run",
          [n for n in affected.select([f]) if n.startswith(TX_FAMILY)], [])
check("winlink_tail.py is transmit code: it does pick civ_safety_test",
      "civ_safety_test" in affected.select(["winlink_tail.py"]), True)


def _imported(path):
    import ast
    tree = ast.parse((affected.ROOT / path).read_text())
    out = {a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
    return out | {n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) and n.module}


FEATURES = {"winlink", "listen_plan", "p2p_directory", "p2p_directory_config", "pat_config"}
check("server.py, render.py and winlink_tail.py import no Winlink feature module (the seam)",
      {f: sorted(_imported(f) & FEATURES) for f in ("server.py", "ranch_radio/render.py", "winlink_tail.py")},
      {"server.py": [], "ranch_radio/render.py": [], "winlink_tail.py": []})

# What render loads by name stays stdlib only: the radio server runs render.validate.
import subprocess  # noqa: E402
probe = (
    "import json, sys, glob\n"
    "from ranch_radio import render\n"
    "import winlink_tail\n"
    "for f in sorted(glob.glob('examples/hosts/*.json')):\n"
    "    h = render.load(f) if hasattr(render, 'load') else json.load(open(f))\n"
    "    render.validate(h); render.listen_plan(h); render.listen_hf_plan(h)\n"
    "print(sorted(m for m in ('aiohttp', 'sqlite3', 'winlink', 'p2p_directory')"
    " if m in sys.modules))\n")
r = subprocess.run([sys.executable, "-c", probe], cwd=affected.ROOT, capture_output=True, text=True)
check("render.validate over every example host loads none of aiohttp, sqlite3, winlink, p2p_directory",
      (r.returncode, r.stdout.strip(), r.stderr.strip()[-300:]), (0, "[]", ""))

# A test is named after the LONGEST module stem its name starts with
# (2026-11-19): station_id_test is station_id.py's, so a station page change
# no longer runs it by name. The import graph and path mentions are untouched.
css = affected.select(["static/station.css"])
check("static/station.css: not station_id_test (station_id.py's), still station_page_test",
      ("station_id_test" in css, "station_page_test" in css), (False, True))
stems = affected._module_stems()
check("station_id.py owns station_id_test",
      (affected._owner("station_id_test", stems), "station_id_test" in affected.select(["station_id.py"])),
      ("station_id", True))
# mesh_convs_test neither imports nor names mesh.py (--trace), so only the old
# name rule ever tied the two.
check("mesh_convs.py picks mesh_convs_test; mesh.py does not",
      ("mesh_convs_test" in affected.select(["mesh_convs.py"]), "mesh_convs_test" in affected.select(["mesh.py"])),
      (True, False))
# uvpro_test and uvpro_page_test have no longer owner (there is no uvpro_page
# module beside uvpro_bridge), and addons/uvpro.py reaches both by name alone:
# the short stem still picks them, the prefix one included.
uv_py = affected.select(["addons/uvpro.py"])
check("a test with no longer owner keeps its short stem (addons/uvpro.py -> uvpro_test, uvpro_page_test)",
      (affected._owner("uvpro_page_test", stems), "uvpro_test" in uv_py, "uvpro_page_test" in uv_py,
       "uvpro_bridge_test" in uv_py),
      ("uvpro", True, True, False))

check("README.md picks nothing", affected.select(["README.md"]), {})
check("CLAUDE.md picks only code_map_test (its map is checked)", affected.select(["CLAUDE.md"]), {"code_map_test": "CLAUDE.md"})
check("a changelog fragment picks only changelog_fold_test (every fragment is folded)",
      affected.select(["changelog.d/some-branch.md"]), {"changelog_fold_test": "changelog.d/some-branch.md"})
check("the harness picks everything", len(affected.select(["tests/run_all.sh"])), len(names))
check("the CI split's timings pick only the split's test",
      affected.select(["tests/ci/durations.json"]), {"ci_shard_test": "tests/ci/durations.json"})
check("so does the splitter", set(affected.select(["tests/ci/shard.py"])), {"ci_shard_test"})
check("the rest of tests/ci/ is still harness", len(affected.select(["tests/ci/sentinel.py"])), len(names))
check("so does requirements.txt", len(affected.select(["requirements.txt"])), len(names))
check("a module that is gone still picks by name (no hold.py, but hold_test)", "hold_test" in affected.select(["hold.py"]), True)
# A static/ui/ helper no page loads is its add-on's asset (2026-12-16): the
# Rose tab loads rose-view.js itself, so it picks its unit test, not every
# page test. A helper the page does load (roster-actions.js, station.html)
# still picks them all: the negative control.
rv = affected.select(["static/ui/rose-view.js"])
pages = lambda sel: sorted(n for n in sel if n.endswith("_page_test"))  # noqa: E731
check("static/ui/rose-view.js (loaded by rose.js alone): its unit test, and only rose.js's page tests",
      ("ui_decisions_test" in rv, pages(rv), "station_page_test" in rv),
      (True, pages(affected.select(["static/addons/rose.js"])), False))
check("  a page-loaded helper (roster-actions.js) still picks the page tests",
      "station_page_test" in affected.select(["static/ui/roster-actions.js"]), True)
check("a test naming another test is prose, not an edge", "aprs_msg_test" in affected.select(["addons/logbook.py"]), False)
check("the reason is the file that picked it", lb.get("logbook_addon_test"), "addons/logbook.py")

print(f"\n{'all passed' if not fails else f'{fails} FAILED'}")
sys.exit(1 if fails else 0)
