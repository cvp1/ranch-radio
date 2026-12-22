"""CI's package install (tests/ci/apt_install.sh) with stand-in `sudo` and
`apt-get` on PATH: nothing is installed, no network. On 2026-11-30 a CI shard
died in setup because one repository on the runner image (not one these
packages come from) answered 403 to `apt-get update`.

  the update works: update, then install, no warning
  the update fails once: tried again, then install, no warning
  the update fails twice: a warning, and the install still runs and decides
  the install fails: the script fails with its exit code
  no package named: usage, and nothing is run

    python3 tests/ci_apt_install_test.py
"""
import os
import stat
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPT = os.path.join(ROOT, "tests", "ci", "apt_install.sh")
TMP = tempfile.mkdtemp(prefix="apt-install-test-")
fails = 0


def check(name, got, want):
    global fails
    ok = got == want
    fails += not ok
    print(f"{'ok  ' if ok else 'FAIL'}  {name:62} got {got!r}" + ("" if ok else f" want {want!r}"))


def tool(name, body):
    path = os.path.join(TMP, name)
    with open(path, "w") as f:
        f.write(f"#!/usr/bin/env bash\n{body}\n")
    os.chmod(path, os.stat(path).st_mode | stat.S_IXUSR)


# sudo runs what it is given; apt-get writes each call down and answers with
# the next exit code from UPDATE_RCS (for update) or INSTALL_RC (for install).
tool("sudo", 'exec "$@"')
tool("apt-get", '''echo "$*" >> "$CALLS"
if [[ "$1" == update ]]; then
  n=$(grep -c '^update' "$CALLS"); rc=$(echo "$UPDATE_RCS" | cut -d, -f"$n")
  [[ "${rc:-0}" == 0 ]] || echo "E: Failed to fetch https://packages.example.invalid/ 403 Forbidden" >&2
  exit "${rc:-0}"
fi
exit "${INSTALL_RC:-0}"''')


def run(update_rcs="0", install_rc="0", args=("libhamlib-utils",)):
    """(exit code, apt-get's calls, the script's output) for one run."""
    calls = os.path.join(TMP, "calls")
    open(calls, "w").close()
    env = dict(os.environ, PATH=TMP + os.pathsep + os.environ["PATH"], CALLS=calls, UPDATE_RCS=update_rcs,
               INSTALL_RC=install_rc, RR_APT_RETRY_S="0")
    r = subprocess.run(["bash", SCRIPT, *args], env=env, capture_output=True, text=True, timeout=30)
    return r.returncode, open(calls).read().split("\n")[:-1], r.stdout + r.stderr


INSTALL = "install -y -qq libhamlib-utils"
rc, calls, out = run()
check("the update works: update, then install", (rc, calls), (0, ["update -qq", INSTALL]))
check("  no warning", "::warning::" in out, False)

rc, calls, out = run("100,0")
check("the update fails once: tried again, then install", (rc, calls), (0, ["update -qq", "update -qq", INSTALL]))
check("  no warning", "::warning::" in out, False)

rc, calls, out = run("100,100")
check("the update fails twice: the install still runs, and the job goes on",
      (rc, calls), (0, ["update -qq", "update -qq", INSTALL]))
check("  with a warning that says the update had errors", "::warning::apt-get update reported errors" in out, True)
check("  and apt's own error is in the log", "403 Forbidden" in out, True)

rc, calls, out = run("100,100", install_rc="100")
check("the install fails: the script fails with its exit code", (rc, calls[-1]), (100, INSTALL))

rc, calls, out = run(args=("libhamlib-utils", "jq"))
check("every package named is installed", calls[-1], "install -y -qq libhamlib-utils jq")

rc, calls, out = run(args=())
check("no package named: usage, and nothing is run", (rc, calls, "usage:" in out), (2, [], True))

# The workflow uses it wherever it installs system packages, and nowhere runs
# a bare update whose failure would end the job.
wf = open(os.path.join(ROOT, ".github", "workflows", "ci.yml")).read()
check("ci.yml installs through the script, in the one job that installs",
      (wf.count("bash tests/ci/apt_install.sh "), "apt-get update" in wf), (1, False))

print("\nPASS" if not fails else f"\n{fails} FAILED")
sys.exit(1 if fails else 0)
