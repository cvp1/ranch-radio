"""A post office with no radio: `ranch-radio init --no-radio` writes a host
file with no radios, render gives it a station (and the updater) only, and
that station runs the BBS.

  - init --no-radio --dry-run: a host file with "radios": [] and a station
    block, nothing written, nothing about a serial port; plain init with no
    radio found still stops and says so (unchanged)
  - render: the station and the updater, no radio service, on macOS and Linux
  - station.py with no radios and the BBS on (the fake bridge): it serves
    /healthz, and the BBS connects and answers a DM

    python3 tests/bbs_only_station_test.py
"""
import json
import os
import subprocess
import sys
import tempfile
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))
import testkit  # noqa: E402
from ranch_radio import render  # noqa: E402
from ranch_radio.cli import artifacts  # noqa: E402
from ranch_radio.init import host_file  # noqa: E402

fails = 0


def check(name, got, want):
    global fails
    ok = got == want
    fails += not ok
    print(f"{'ok  ' if ok else 'FAIL'} {name}" + ("" if ok else f"\n     got:  {got!r}\n     want: {want!r}"))


tmp = Path(tempfile.mkdtemp())
home = tmp / "home"
home.mkdir()
env = {**os.environ, "HOME": str(home)}
r = subprocess.run([sys.executable, str(ROOT / "ranch-radio"), "init", "--no-radio", "--host", "po-box", "--dry-run"],
                   env=env, capture_output=True, text=True)
check("init --no-radio --dry-run: succeeds", r.returncode, 0)
check("init --no-radio: radios [] and a station block, says what's next",
      ('"radios": []' in r.stdout, '"station"' in r.stdout, "ranch-radio add bbs" in r.stdout), (True, True, True))
check("init --no-radio --dry-run: nothing written", list(home.rglob("*.json")), [])

for os_name in ("macos", "linux"):
    h = host_file(os_name, "po-box", str(ROOT), None, None)
    h["addons"] = {"bbs": {"enabled": True, "port": "tcp:192.168.1.50"}}
    render.validate(h)
    paths = [a.path for a in artifacts(h, home=f"/{'Users' if os_name == 'macos' else 'home'}/you")]
    want = (["Library/LaunchAgents/org.ranch-radio.station.plist", ".config/radio-remote/station.json",
             "Library/LaunchAgents/org.ranch-radio.update.plist"] if os_name == "macos" else
            [".config/systemd/user/station.service", ".config/radio-remote/station.json",
             ".config/systemd/user/ranch-radio-update.service", ".config/systemd/user/ranch-radio-update.timer"])
    check(f"render {os_name}: the station and the updater only", sorted(paths), sorted(want))

web = testkit.free_port()
cfg = tmp / "station.json"
log = tmp / "bridge.jsonl"
cfg.write_text(json.dumps({"name": "po-box", "radios": [], "addons_state": "", "addons": {"bbs": {
    "enabled": True, "port": "usb:BBSNODE", "python": sys.executable,
    "bridge": str(ROOT / "tests" / "fake_bbs_bridge.py"), "db": str(tmp / "bbs.sqlite"),
    "key": str(tmp / "keys" / "mail.key"), "name": "Test BBS"}}}))
p = subprocess.Popen([sys.executable, "station.py", "--config", str(cfg), "--host", "127.0.0.1", "--listen", str(web),
                      "--rigctl-port", "0"], cwd=ROOT, env={**env, "FAKE_BBS_LOG": str(log)},
                     stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
try:
    def health():
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{web}/healthz", timeout=2) as r:
                return r.status
        except Exception:                                   # noqa: BLE001 - not up yet
            return None
    check("station with no radios: serves /healthz", testkit.wait_for(lambda: health() == 200, 30), True)
    check("station with no radios: the BBS answers a DM", testkit.wait_for(
        lambda: log.exists() and "Mail 1 to RDG" in log.read_text(), 20), True)
finally:
    p.terminate()
    try:
        out, _ = p.communicate(timeout=10)
    except subprocess.TimeoutExpired:
        p.kill()
        out, _ = p.communicate()
    if fails:
        print(out[-3000:])

print(f"\n{'all passed' if not fails else f'{fails} FAILED'}")
sys.exit(1 if fails else 0)
