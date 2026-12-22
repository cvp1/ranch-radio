"""The page's pure decision functions (static/ui/*.js), unit-tested with Node's
built-in runner (tests/ui/*.test.js). The page has no build step and no Node
dependency: these are classic scripts that put their functions on
globalThis.RRUI, and the tests `require` the real files.

Every file exercised is listed below as a literal path, so tests/affected.py
picks this run when any of them changes; the list must equal the
tests/ui/*.test.js on disk (a new test file not listed here fails). Node
missing: a failure under CI, a loud skip elsewhere (the flake-hunt image has
no Node; js_syntax_test does the same).

    python3 tests/ui_decisions_test.py
"""
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# Production files the unit tests load (edges for tests/affected.py).
PRODUCTION = [
    "static/ui/roster-actions.js",
    "static/ui/radio-context.js",
    "static/ui/operate-layout.js",
    "static/ui/operate-panels.js",
    "static/ui/bottom-nav.js",
    "static/ui/rose-view.js",
    "static/ui/antenna-advice.js",
    "static/ui/companion.js",
]
TESTS = [
    "tests/ui/antenna-advice.test.js",
    "tests/ui/bottom-nav.test.js",
    "tests/ui/companion.test.js",
    "tests/ui/operate-layout.test.js",
    "tests/ui/operate-panels.test.js",
    "tests/ui/radio-context.test.js",
    "tests/ui/roster-actions.test.js",
    "tests/ui/rose-view.test.js",
]

fails = 0


def check(name, got, want):
    global fails
    ok = got == want
    fails += not ok
    print(f"{'ok  ' if ok else 'FAIL'} {name}" + ("" if ok else f"\n     got:  {got!r}\n     want: {want!r}"), flush=True)


on_disk = sorted(p.relative_to(ROOT).as_posix() for p in (ROOT / "tests/ui").glob("*.test.js"))
check("the listed unit tests are the ones on disk", sorted(TESTS), on_disk)
check("there are some", len(TESTS) > 0, True)
check("every listed production file exists", [p for p in PRODUCTION if not (ROOT / p).is_file()], [])

node = shutil.which("node")
if not node:
    if os.environ.get("CI"):
        check("node on PATH (required under CI)", False, True)
    else:
        print("skip  no node on PATH: the unit tests did not run", flush=True)
        print("\nPASS (skipped)" if not fails else f"\n{fails} FAILED")
        sys.exit(1 if fails else 0)
else:
    try:
        r = subprocess.run([node, "--test", *TESTS], cwd=ROOT, capture_output=True, text=True, timeout=30)
        print(r.stdout[-6000:], r.stderr[-2000:], sep="\n", flush=True)
        check("node --test passes", r.returncode, 0)
    except subprocess.TimeoutExpired:
        check("node --test finished within 30 s", False, True)

print("\nPASS" if not fails else f"\n{fails} FAILED")
sys.exit(1 if fails else 0)
