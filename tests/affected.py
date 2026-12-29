#!/usr/bin/env python3
"""Which test runs a change touches, from the import graph and the file names
the tests mention. Nothing here runs a test unless --run.

    python3 tests/affected.py                       changed vs main: committed, staged, unstaged, untracked
    python3 tests/affected.py --base origin/main
    python3 tests/affected.py addons/logbook.py     these files, whatever git says
    python3 tests/affected.py --why                 each run with the file that pulled it in
    python3 tests/affected.py --run                 RR_ONLY=<runs> bash tests/run_all.sh

A run is picked when a changed file is
  - imported by its test, directly or through anything that test imports (ast);
  - named as a path in the test's source, or a tests/ helper's ("server.py",
    "tests/fake_civ.py": the servers, bridges and fakes a test spawns); a path
    in a source file's text (the catalog's prose) is documentation, not an edge;
  - the module the test is named after (foo.py -> foo_test, foo_*_test;
    static/addons/foo.js -> the same): the module with the LONGEST stem the
    test's name starts with, so station_id_test is station_id.py's alone and
    a change to station.py or static/station.css does not pick it by name
    (station_page_test, with no station_page module, is still station's);
  - under static/ (a page asset): every page test (*_page_test, or any test
    that drives Chromium through tests/cdp_browser.py), plus the above; but an
    add-on's own asset (static/addons/NAME.js or .css) only the page tests
    whose source names NAME: a page loads it only where that add-on is
    configured (2026-11-24: js8call.css picked all ~40 page tests, and only
    js8call_page_test ever loads it). A static/ui/ helper that no page's
    HTML loads, only add-ons' scripts, is those add-ons' asset the same way
    (2026-12-16: the Rose tab's rose-view.js, loaded by rose.js alone, had
    picked all 64 page tests). An asset the HTML does name picks only the
    tests that open a page naming it: station.js is station.html's, and a test
    that only runs the radio server never loads it. A stylesheet picks only
    the page tests that look at layout (LAYOUT): the rest read text and
    clicks, which no stylesheet changes (2026-12-22: every app.css edit ran
    all 71 page tests, 21 min of them). CI on main still runs everything.
A change to the harness itself (tests/run_all.sh, tests/ci/, requirements.txt,
constraints.txt, install.sh, .github/) picks every run, except the CI split's own files
(tests/ci/shard.py, tests/ci/durations.json): they decide which shard a run
lands on, never whether it passes, so they pick ci_shard_test alone. Deleted
files count as changed.

    import affected; affected.select(["civ.py"]) -> {"civ_safety_test": "civ.py", ...}
"""
import ast
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HARNESS = ("tests/run_all.sh", "tests/ci/", "requirements.txt", "constraints.txt", "install.sh", ".github/")
# 2026-11-20: a durations refresh picked all 136 runs through the
# tests/ci/ prefix. The split cannot change a result; ci_shard_test proves it
# still places every run exactly once.
SPLIT_ONLY = {"tests/ci/shard.py": "ci_shard_test", "tests/ci/durations.json": "ci_shard_test"}
# Docs pick nothing (README.md picks nothing), except the one a test checks:
# code_map_test holds CLAUDE.md's map to the tree (2026-11-22).
DOC_CHECKS = {"CLAUDE.md": "code_map_test"}
# A changelog fragment is checked too: changelog_fold_test folds every one
# (2026-12-18: a fragment without its ### heading passed locally, because
# nothing picked the fold test, and failed its CI shard).
DOC_PREFIX_CHECKS = {"changelog.d/": "changelog_fold_test"}
PACKAGES = ("addons", "ranch_radio")
PATH_TOKEN = re.compile(r"[\w./-]+\.(?:py|js|css|html|sh|json|csv|bin|c|swift|qml|conf|rules|plist)\b")


def rel(p):
    return str(Path(p)).replace(os.sep, "/")


# ---------------------------------------------------------------- the runs

def runs():
    """[(name, test path)] in tests/run_all.sh order, from the runner itself."""
    text = (ROOT / "tests/run_all.sh").read_text()
    out = [(p.stem, rel(p.relative_to(ROOT))) for p in sorted((ROOT / "tests").glob("*_test.py"))]
    for m in re.finditer(r"^run\s+(\S+)\s+\S+\s+(tests/\S+)", text, re.M):
        out.append((m.group(1), m.group(2)))
    return out


# ---------------------------------------------------------------- the graph

def _index():
    """module name -> file, for every Python file a test could import."""
    idx = {}
    for p in ROOT.glob("*.py"):
        idx[p.stem] = rel(p.relative_to(ROOT))
    for pkg in PACKAGES:
        for p in (ROOT / pkg).glob("*.py"):
            idx[pkg if p.stem == "__init__" else f"{pkg}.{p.stem}"] = rel(p.relative_to(ROOT))
    for p in (ROOT / "tests").glob("*.py"):           # tests import helpers as top-level names
        idx.setdefault(p.stem, rel(p.relative_to(ROOT)))
    for p in (ROOT / "tests/ci").glob("*.py"):
        idx.setdefault(f"ci.{p.stem}", rel(p.relative_to(ROOT)))
    return idx


def _imports(path, idx):
    """Files this Python file imports, by name, among idx."""
    try:
        tree = ast.parse((ROOT / path).read_text(), filename=path)
    except (SyntaxError, UnicodeDecodeError, OSError):
        return set()
    pkg = path.split("/")[0] if "/" in path and path.split("/")[0] in PACKAGES else ""
    names = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.update(a.name for a in node.names)
        elif isinstance(node, ast.ImportFrom):
            if node.level:                              # from . import x / from .render import y
                base = pkg if pkg else ""
                mod = f"{base}.{node.module}" if node.module and base else (node.module or base)
            else:
                mod = node.module or ""
            if mod:
                names.add(mod)
            names.update(f"{mod}.{a.name}" if mod else a.name for a in node.names)   # a submodule, maybe
    return {idx[n] for n in names if n in idx}


def _literals(path):
    """Repo files this file names as a path string."""
    try:
        text = (ROOT / path).read_text()
    except (UnicodeDecodeError, OSError):
        return set()
    out = set()
    for tok in set(PATH_TOKEN.findall(text)):
        tok = tok.lstrip("./")
        for cand in (tok, f"tests/{tok}"):
            cand = rel(cand)
            if (ROOT / cand).is_file() and cand != path and not _is_test_or_harness(cand):
                out.add(cand)
    return out


def _is_test_or_harness(path):
    """A test naming another test ("see x_test.py") or the runner is prose, not a
    dependency; only source files, fakes and fixtures are."""
    return path.endswith("_test.py") or path in ("tests/run_all.sh", "tests/flake_hunt.sh", "tests/affected.py") \
        or path.startswith("tests/ci/")


_EDGES = {}


def edges(path, idx):
    """What path reaches in one step (cached: the graph is read once per process)."""
    if path not in _EDGES:
        e = _imports(path, idx) if path.endswith(".py") else set()
        if path.startswith("tests/"):
            e |= _literals(path)
        _EDGES[path] = e
    return _EDGES[path]


def deps(path, idx, memo):
    """Everything path pulls in, transitively: imports and named files.
    memo: {path: {dep: the file it was reached through}}, for trace()."""
    if path in memo:
        return memo[path]
    via = {path: None}
    stack = [path]
    while stack:
        p = stack.pop()
        for d in edges(p, idx):
            if d not in via:
                via[d] = p
                stack.append(d)
    memo[path] = via
    return via


def trace(test, target, idx=None, memo=None):
    """The chain of files from test to target, or [] when it doesn't reach it."""
    via = deps(test, idx or _index(), memo if memo is not None else {})
    if target not in via:
        return []
    chain, p = [], target
    while p is not None:
        chain.append(p)
        p = via[p]
    return chain[::-1]


# ---------------------------------------------------------------- selection

def _stem(path):
    """The name a file's tests start with: addons/uvpro.py, static/addons/uvpro.js -> uvpro."""
    p = Path(path)
    if p.parts[0] in ("static", "addons", "ranch_radio") or len(p.parts) == 1:
        return p.stem
    return None


def _module_stems():
    """Every stem a module file gives (_stem): top-level *.py, addons/, ranch_radio/, static/."""
    paths = list(ROOT.glob("*.py")) + [p for pkg in PACKAGES for p in (ROOT / pkg).glob("*.py")]
    paths += [p for p in (ROOT / "static").rglob("*") if p.is_file()]
    return {p.stem for p in paths}


def _owner(name, stems):
    """The module a run is named after: the LONGEST stem its name starts with.
    station_id_test is station_id.py's, not station.py's (2026-11-19: the
    shorter stem also claimed it, so a station.css change ran station_id_test)."""
    hits = [s for s in stems if name == f"{s}_test" or name.startswith(f"{s}_")]
    return max(hits, key=len, default=None)


def _names_addon(test, name):
    """Whether a test's source names the add-on: its host block, its tab, its
    asset path. Unreadable: True (keep the edge; a missed run is the worse error)."""
    try:
        text = (ROOT / test).read_text()
    except (OSError, UnicodeDecodeError):
        return True
    return re.search(rf"(?<![\w-]){re.escape(name)}(?![\w-])", text) is not None


def _ui_helper_owners(c):
    """For a static/ui/ helper no static/*.html loads: the add-ons whose
    static/addons/*.js name it (it is theirs alone). None when a page loads
    it, or it isn't under static/ui/ (every page test keeps the edge)."""
    if not c.startswith("static/ui/"):
        return None
    name = c.split("/", 1)[1]                 # "ui/rose-view.js", as a page or add-on names it
    pages = sorted((ROOT / "static").glob("*.html"))
    try:
        if any(name in p.read_text() for p in pages):
            return None
        return {p.stem for p in sorted((ROOT / "static" / "addons").glob("*.js")) if name in p.read_text()}
    except (OSError, UnicodeDecodeError):
        return None


SERVES = {"server.py": {"index.html"}, "tnc_hub.py": {"packet.html"},
          "station.py": {"station.html", "index.html"}}   # the station frames the radio's page
# The compass is a page of its own that no other page frames: only a test that goes to /compass opens it
# (2026-12-28: compass.html picked every test that runs a station).
LAYOUT = re.compile(r"getBoundingClientRect|getClientRects|getComputedStyle|elementFromPoint|offset(?:Width|Height|Top|Left|Parent)"
                    r"|client(?:Width|Height)|scroll(?:Width|Height|Top|IntoView)|dispatchMouse")


def _pages_naming(c):
    """The static/*.html that name this asset; None when none does (a script
    loads it, or nothing: the caller keeps every page test)."""
    if not c.startswith("static/") or c.startswith("static/addons/"):
        return None
    if c.endswith(".html"):
        return {Path(c).name}
    out = {p.name for p in (ROOT / "static").glob("*.html") if re.search(rf"static/{re.escape(c[7:])}(?![\w.-])", p.read_text())}
    return out or None


def _opens(test, idx, memo):
    """The pages a test opens: those it (or its helpers) names, and those of
    the servers it runs. None when it says neither (keep the edge)."""
    reach = deps(test, idx, memo)
    out = {page for srv, pages in SERVES.items() if srv in reach for page in pages}
    for f in [f for f in reach if f.startswith("tests/") and f.endswith(".py")]:
        out |= {f"{n}.html" for n in re.findall(r"\b(index|station|packet|compass)\.html", (ROOT / f).read_text())}
        if re.search(r"/compass\b(?!/data)", (ROOT / f).read_text()):
            out.add("compass.html")
    return out or None


def _page_of_a_module(c):
    """static/station.css beside station.py: by name alone it is only the page
    tests' (2026-12-22: it picked station_audio_test, a test of the server's
    audio, and with it a Mac). An add-on's script keeps its add-on's tests."""
    p = Path(c)
    return p.parts[:-1] == ("static",) and (ROOT / f"{p.stem}.py").is_file()


def _reads_layout(test):
    try:
        return LAYOUT.search((ROOT / test).read_text()) is not None
    except (OSError, UnicodeDecodeError):
        return True


def select(changed):
    """{run name: the changed file that picked it} ("*" when the harness changed)."""
    changed = [rel(c) for c in changed]
    all_runs = runs()
    for c in changed:
        if c not in SPLIT_ONLY and any(c == h or c.startswith(h) for h in HARNESS):
            return {name: c for name, _ in all_runs}
    idx = _index()
    memo = {}
    picked = {SPLIT_ONLY[c]: c for c in changed if c in SPLIT_ONLY}
    picked.update({DOC_CHECKS[c]: c for c in changed if c in DOC_CHECKS})
    picked.update({t: c for c in changed for pre, t in DOC_PREFIX_CHECKS.items()
                   if c.startswith(pre) and c.endswith(".md")})
    # A page test drives Chromium: named *_page_test, or importing the browser
    # helper (2026-12-12: demo_test clicks the Roster, and a roster.js change
    # didn't pick it).
    page_tests = {name for name, test in all_runs
                  if name.endswith("_page_test") or "tests/cdp_browser.py" in deps(test, idx, memo)}
    # A changed module that is gone (or new) still names its tests.
    stems = _module_stems() | {s for s in map(_stem, changed) if s}
    owner = {name: _owner(name, stems) for name, _ in all_runs}
    for c in changed:
        stem = _stem(c)
        owners = _ui_helper_owners(c)
        naming = _pages_naming(c)
        for name, test in all_runs:
            if name in picked:
                continue
            if c in deps(test, idx, memo):
                picked[name] = c
            elif stem and owner[name] == stem and (name in page_tests or not _page_of_a_module(c)):
                picked[name] = c
            elif c.startswith("static/") and name in page_tests:
                if c.startswith("static/addons/") and not _names_addon(test, Path(c).stem):
                    continue
                if owners is not None and not any(_names_addon(test, a) for a in owners):
                    continue
                if naming is not None and not naming & (_opens(test, idx, memo) or naming):
                    continue
                if c.endswith(".css") and not _reads_layout(test):
                    continue
                picked[name] = c
    return {name: picked[name] for name, _ in all_runs if name in picked}


def changed_files(base):
    def git(*a):
        return subprocess.run(["git", "-C", str(ROOT), *a], capture_output=True, text=True).stdout.split("\n")
    files = set()
    merge_base = git("merge-base", base, "HEAD")[0].strip()
    if merge_base:
        files.update(git("diff", "--name-only", merge_base, "HEAD"))
    files.update(git("diff", "--name-only", "HEAD"))
    files.update(git("ls-files", "--others", "--exclude-standard"))
    return sorted(f for f in files if f)


def main(argv=None):
    import argparse
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("files", nargs="*", help="changed files (default: what git says changed vs --base)")
    p.add_argument("--base", default="main")
    p.add_argument("--why", action="store_true", help="show the file that picked each run")
    p.add_argument("--trace", metavar="RUN", help="the chain of files from that run's test to each changed file")
    p.add_argument("--run", action="store_true", help="run them with tests/run_all.sh")
    a = p.parse_args(argv)
    files = a.files or changed_files(a.base)
    if not files:
        print("nothing changed", file=sys.stderr)
        return 0
    if a.trace:
        test = dict(runs()).get(a.trace)
        if not test:
            print(f"no run {a.trace!r}", file=sys.stderr)
            return 2
        for f in files:
            chain = trace(test, rel(f))
            print(" -> ".join(chain) if chain else f"{test} does not reach {f}")
        return 0
    picked = select(files)
    if not picked:
        print(f"no test runs touch: {' '.join(files)}", file=sys.stderr)
        return 0
    everything = len(picked) == len(runs())
    for name, why in picked.items():
        print(f"{name}  <- {why}" if a.why else name)
    if a.run:
        env = dict(os.environ)
        if not everything:
            env["RR_ONLY"] = " ".join(picked)
        print(f"-- running {'everything' if everything else str(len(picked)) + ' run(s)'}", file=sys.stderr)
        return subprocess.run(["bash", "tests/run_all.sh"], cwd=ROOT, env=env).returncode
    return 0


if __name__ == "__main__":
    sys.exit(main())
