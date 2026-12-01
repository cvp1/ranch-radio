"""`ranch-radio radios`: the station's radios, one line each, for the bar and JTDX.

Covers:
  - a USB radio prints id, name, device node and rigctl port (both formats);
  - a network radio (device host:port, a TCI radio) is listed with an empty
    device in both formats, not skipped: its `:` would split the bar's line;
  - a radio whose name holds the separator is still skipped, and said;
  - the bar script (linux/omarchy/radio-server) reads an empty device as "no
    node to wait for" everywhere it looked for the node.

    .venv/bin/python tests/radios_cli_test.py
"""
import json
import os
import re
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
fails = 0


def check(name, got, want):
    global fails
    ok = got == want
    fails += not ok
    print(f"{'ok  ' if ok else 'FAIL'}  {name:58} got {got!r}" + ("" if ok else f" want {want!r}"))


cfg = os.path.join(tempfile.mkdtemp(prefix="rr-radios-"), "station.json")
with open(cfg, "w") as f:
    json.dump({"radios": [
        {"id": "g90", "name": "G90", "device": "/dev/g90", "rigctl": 4533, "audio_in": "in", "audio_out": "out"},
        {"id": "x6200", "name": "X6200", "device": "radio.local:50001", "rigctl": 4542},
        {"id": "odd", "name": "Odd:Name", "device": "/dev/odd", "rigctl": 4535},
    ]}, f)


def run(fmt):
    p = subprocess.run([sys.executable, os.path.join(ROOT, "ranch-radio"), "radios", "--config", cfg, "--format", fmt],
                       capture_output=True, text=True, timeout=60)
    return p.returncode, p.stdout.splitlines(), p.stderr


rc, out, err = run("server")
check("server: exit 0", rc, 0)
check("server: the USB radio's line", out[0], "g90:G90:/dev/g90:4533")
check("server: the network radio is listed, device empty", out[1:2], ["x6200:X6200::4542"])
check("server: every line has four fields", [len(x.split(":")) for x in out], [4] * len(out))
check("server: a name holding ':' is skipped and said", ("odd" in err, any(x.startswith("odd") for x in out)),
      (True, False))
rc, out, err = run("jtdx")
check("jtdx: the USB radio's line", out[0], "g90|G90|/dev/g90||4533|in|out")
check("jtdx: the network radio is listed, device empty", out[1], "x6200|X6200|||4542||")
check("jtdx: a name holding ':' is fine there", out[2].split("|")[:2], ["odd", "Odd:Name"])

bar = open(os.path.join(ROOT, "linux/omarchy/radio-server")).read()
check("bar: an empty device counts as there", 'node_there() { [[ -z "$1" || -e "$1" ]]; }' in bar, True)
check("bar: no bare look for the device node is left", re.findall(r'-e "\$dev"', bar), [])
check("bar: the node is asked for through node_there (start, status, restart)", bar.count('node_there "$dev"'), 3)

print("FAILED" if fails else "all ok")
sys.exit(1 if fails else 0)
