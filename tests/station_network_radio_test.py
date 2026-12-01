"""A network radio (host:port, no device node) is listed as present.

The station takes a radio as connected when its device node exists and its
server answers. A TCI radio's `device` is `host:port` (OpenX6X00 on a Xiegu
X6200), which is no path: only its server answering can say it is there.

Covers:
  - a radio whose device is host:port, server answering: present;
  - a radio whose device is a /dev/ node that isn't there, server answering:
    not present (the check a USB radio keeps);
  - a radio with no device, server answering: present (as before).

No radio, no Pat: three listening sockets stand in for the radios' servers.

    .venv/bin/python tests/station_network_radio_test.py
"""
import json
import os
import socket
import subprocess
import sys
import tempfile
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)

from testkit import free_port, wait_for  # noqa: E402

fails = 0


def check(name, got, want):
    global fails
    ok = got == want
    fails += not ok
    print(f"{'ok  ' if ok else 'FAIL'}  {name:58} got {got!r}" + ("" if ok else f" want {want!r}"))


def listener():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    s.listen(8)
    return s


socks = [listener() for _ in range(3)]
ports = [s.getsockname()[1] for s in socks]
WEB = free_port()
TMP = tempfile.mkdtemp(prefix="rr-netradio-")
cfg = {
    "name": "mac-test",
    "radios": [
        {"id": "net", "name": "Net", "device": "radio.local:50001", "web": ports[0], "rigctl": free_port()},
        {"id": "usb", "name": "Usb", "device": "/dev/ranch-radio-test-no-such-node", "web": ports[1],
         "rigctl": free_port()},
        {"id": "bare", "name": "Bare", "web": ports[2], "rigctl": free_port()},
    ],
    "addons_state": os.path.join(TMP, "addons.json"),
}
cfg_path = os.path.join(TMP, "station.json")
with open(cfg_path, "w") as f:
    json.dump(cfg, f)
front = subprocess.Popen([sys.executable, "station.py", "--config", cfg_path, "--listen", str(WEB),
                          "--rigctl-port", "0"], cwd=ROOT,
                         stdout=open(os.path.join(TMP, "station.log"), "w"), stderr=subprocess.STDOUT)


def radios():
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{WEB}/api/radios", timeout=2) as r:
            return {x["id"]: x["present"] for x in json.load(r)["radios"]}
    except (OSError, ValueError):
        return None


try:
    wait_for(lambda: (radios() or {}).get("bare"), 15)
    got = radios()
    check("the station answers /api/radios", got is not None, True)
    got = got or {}
    check("host:port device, server answering: present", got.get("net"), True)
    check("/dev/ node missing, server answering: not present", got.get("usb"), False)
    check("no device, server answering: present", got.get("bare"), True)
finally:
    front.terminate()
    try:
        front.wait(5)
    except subprocess.TimeoutExpired:
        front.kill()
    for s in socks:
        s.close()
    if fails:
        print(open(os.path.join(TMP, "station.log")).read()[-1500:])

print("FAILED" if fails else "all ok")
sys.exit(1 if fails else 0)
