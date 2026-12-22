"""What this CI run has to run, as GitHub job outputs (.github/workflows/ci.yml).

  plan.py BASE    a pull request: the runs its files can affect, against BASE
                  (tests/affected.py: imports, spawned files, pages)
  plan.py         everything: a push to main, or by hand. This is the net under
                  the selection, so main is always tested whole.

  runs     the run names, space separated ("" = all of them)
  shards   JSON [1..N], one runner each: enough that a shard has about
           TARGET_S of tests, at most MAX_SHARDS (MAIN_SHARDS for everything)
  py312, macos   those lanes' tests among the runs ("" = the lane is skipped)

A base git can't compare with means everything, never nothing.
"""
import json
import os
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import affected  # noqa: E402
from ci import shard  # noqa: E402

# A free account runs 20 jobs at once: a pull request, which somebody waits on,
# may take nearly all of them; main, which nobody does, leaves room for one.
TARGET_S, MAX_SHARDS, MAIN_SHARDS = 120, 16, 8
ALWAYS = ["ci_shard_test"]          # so a change that picks nothing (README) still has one run
# The oldest Python we support (3.12): the transmit-safety and ops tests.
PY312 = ("civ_safety_test tx_level_test tx_state_test update_test installer_test modules_apply_test modules_test "
         "inventory_test hostfile_safety_test scaffold_test webguard_test security_headers_test").split()
# What differs on a Mac: launchd rendering, the installer and updater, CoreAudio.
# GitHub is often short of Mac runners (2026-12-22: over two hours' wait for a
# two-minute job), so only a change that reaches these asks for one.
MACOS = "mac_station_test station_audio_test installer_test update_test hostfile_safety_test modules_apply_test inventory_test".split()


def plan(base=None):
    names = [n for n, _ in affected.runs()]
    picked = names
    if base and subprocess.run(["git", "merge-base", base, "HEAD"], cwd=affected.ROOT, capture_output=True).returncode == 0:
        files = affected.changed_files(base)
        sel = affected.select(files)
        picked = [n for n in names if n in sel or n in ALWAYS]
    secs = json.loads(shard.DURATIONS.read_text())
    total = sum(secs.get(n, shard.DEFAULT) for n in picked)
    count = max(1, min(MAX_SHARDS if base else MAIN_SHARDS, len(picked), -(-total // TARGET_S)))
    return {"runs": "" if len(picked) == len(names) else " ".join(picked),
            "shards": json.dumps(list(range(1, count + 1))),
            "py312": " ".join(n for n in PY312 if n in picked),
            "macos": " ".join(n for n in MACOS if n in picked)}, len(picked), len(names), total


if __name__ == "__main__":
    out, n, of, total = plan(sys.argv[1] if len(sys.argv) > 1 and sys.argv[1] else None)
    print(f"{n} of {of} runs, ~{total}s of tests on {len(json.loads(out['shards']))} shard(s); "
          f"macOS: {out['macos'] or 'not needed'}")
    for k, v in out.items():
        print(f"  {k}={v}")
    if os.environ.get("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a") as f:
            f.writelines(f"{k}={v}\n" for k, v in out.items())
