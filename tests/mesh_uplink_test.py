#!/usr/bin/env python3
"""mesh_uplink.py (the node's own MQTT uplink, carried as client proxy)
against a fake MQTT broker in this process.

Checks:
  - URLs: mqtt:// and mqtts:// with a root are taken; no root, a wildcard
    root or another scheme are refused
  - the gate: only the listed channels under ROOT/2/e|c|json pass; map and
    stat pass unless map is off; anything outside the root, a wildcard topic,
    an unknown kind or an oversized payload is dropped and counted
  - default channels are none: nothing on a channel passes
  - on a real (fake) broker: CONNECT carries the user and password and no
    last will; the allowed messages arrive byte-for-byte with their retain
    flag; the uplink never SUBSCRIBEs; a publish the broker pushes is ignored
  - at most RATE_PER_MIN publishes a minute; the rest wait in the queue
  - the queue is bounded: overflow drops the oldest and is counted
  - the proxy handler takes a MqttClientProxyMessage-like object (data or text)
  - the add-on refuses "uplink" without "uplink_channels" and bad channel
    names; MeshEngine passes --uplink* through, and none without "uplink"

    python3 tests/mesh_uplink_test.py
"""
import os
import socket
import sys
import tempfile
import threading
from types import SimpleNamespace

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)

import mesh_feed  # noqa: E402
import mesh_uplink  # noqa: E402
from testkit import free_port, wait_for  # noqa: E402

mesh_uplink.RETRY_S = (0.1, 0.2)
ROOT = "msh/US/AZ"
FAILS = []


def check(name, got, want=True):
    ok = got == want
    print(("ok   " if ok else "FAIL ") + name + ("" if ok else f": got {got!r}, want {want!r}"))
    if not ok:
        FAILS.append(name)


class FakeBroker:
    def __init__(self):
        self.port = free_port()
        self.srv = socket.create_server(("127.0.0.1", self.port))
        self.connects, self.pubs, self.subs = [], [], []
        self.conn = None
        self.lock = threading.Lock()
        threading.Thread(target=self._accept, daemon=True).start()

    def _accept(self):
        while True:
            try:
                c, _ = self.srv.accept()
            except OSError:
                return
            threading.Thread(target=self._serve, args=(c,), daemon=True).start()

    def _serve(self, c):
        try:
            while True:
                kind, body = mesh_feed.read_packet(c)
                t = kind >> 4
                if t == 1:
                    self.connects.append(body)
                    c.sendall(b"\x20\x02\x00\x00")
                    self.conn = c
                elif t == 3:
                    topic, payload = mesh_feed.parse_publish(kind, body)
                    with self.lock:
                        self.pubs.append((topic, payload, bool(kind & 1)))
                elif t == 8:
                    self.subs.append(body)
                elif t == 12:
                    c.sendall(b"\xd0\x00")
                elif t == 14:
                    return
        except (OSError, ConnectionError):
            return

    def push(self, topic, payload):
        self.conn.sendall(mesh_feed.publish_packet(topic, payload))

    def close(self):
        self.srv.close()


def main():
    # --- URLs
    check("mqtt URL", mesh_uplink.parse_url("mqtt://b/msh/US/AZ"), ("b", 1883, False, ROOT))
    check("mqtts URL", mesh_uplink.parse_url("mqtts://b:8884/msh/US"), ("b", 8884, True, "msh/US"))
    for bad in ("mqtt://b", "mqtt://b/", "mqtt://b/msh/#", "http://b/msh", "mqtt:///msh"):
        try:
            mesh_uplink.parse_url(bad)
            check(f"refuses {bad}", False)
        except ValueError:
            check(f"refuses {bad}", True)

    # --- the gate
    v = mesh_uplink.verdict
    ch = {"MediumFast"}
    check("allowed channel", v(f"{ROOT}/2/e/MediumFast/!a1b2c3d4", ROOT, ch), None)
    check("allowed channel json", v(f"{ROOT}/2/json/MediumFast/!a1b2c3d4", ROOT, ch), None)
    check("private channel", v(f"{ROOT}/2/e/HomeNet/!a1b2c3d4", ROOT, ch), "channel not allowed")
    check("PKI channel", v(f"{ROOT}/2/e/PKI/!a1b2c3d4", ROOT, ch), "channel not allowed")
    check("no channels by default", v(f"{ROOT}/2/e/MediumFast/!a1b2c3d4", ROOT, frozenset()), "channel not allowed")
    check("map passes", v(f"{ROOT}/2/map/", ROOT, ch), None)
    check("map off", v(f"{ROOT}/2/map/", ROOT, ch, map_ok=False), "map reports off")
    check("stat passes", v(f"{ROOT}/2/stat/!a1b2c3d4", ROOT, ch), None)
    check("outside root", v("msh/US/2/e/MediumFast/!x", ROOT, ch), "outside the root")
    check("root prefix trick", v(f"{ROOT}X/2/e/MediumFast/!x", ROOT, ch), "outside the root")
    check("wildcard", v(f"{ROOT}/2/e/#", ROOT, ch), "wildcard in topic")
    check("unknown kind", v(f"{ROOT}/2/admin/x", ROOT, ch), "unknown kind 'admin'")
    check("not v2", v(f"{ROOT}/1/e/MediumFast", ROOT, ch), "not a Meshtastic v2 topic")

    # --- end to end against the fake broker
    br = FakeBroker()
    cred = tempfile.NamedTemporaryFile("w", delete=False, suffix=".cred")
    cred.write("azuser\nazpass\n")
    cred.close()
    up = mesh_uplink.Uplink(f"mqtt://127.0.0.1:{br.port}/{ROOT}", cred=cred.name,
                            channels=["MediumFast"], client_id="!a1b2c3d4")
    up.start()
    check("connects", bool(wait_for(lambda: up.connected, timeout=5)))
    c = br.connects[0]
    check("CONNECT has user and password", b"azuser" in c and b"azpass" in c)
    check("CONNECT has no will", c[7] & 0x04, 0)
    check("client id is the node id", b"!a1b2c3d4" in c)
    good = (f"{ROOT}/2/e/MediumFast/!a1b2c3d4", bytes(range(40)))
    up.offer(*good)
    up.offer(f"{ROOT}/2/map/", b"mapreport", True)
    up.offer(f"{ROOT}/2/e/HomeNet/!a1b2c3d4", b"secret")
    up.offer(f"{ROOT}/2/e/MediumFast/!a1b2c3d4", b"x" * (mesh_uplink.PAYLOAD_MAX + 1))
    check("allowed messages arrive", bool(wait_for(lambda: len(br.pubs) >= 2, timeout=5)))
    check("payload byte-for-byte", br.pubs[0], (good[0], good[1], False))
    check("map report retained", br.pubs[1], (f"{ROOT}/2/map/", b"mapreport", True))
    check("private channel never sent", any(b"secret" in p[1] for p in br.pubs), False)
    check("drops counted", up.stats()["dropped"], {"channel not allowed": 1, "payload too large": 1})
    check("never subscribes", br.subs, [])
    br.push(f"{ROOT}/2/e/MediumFast/!deadbeef", b"from the internet")
    up.offer(f"{ROOT}/2/stat/!a1b2c3d4", "online")
    check("still up after a pushed publish", bool(wait_for(lambda: len(br.pubs) >= 3, timeout=5)))
    check("text payload sent as bytes", br.pubs[2][1], b"online")

    # --- proxy handler
    class Msg:
        def __init__(self, topic, data=None, text=None, retained=False):
            self.topic, self.data, self.text, self.retained = topic, data, text, retained

        def HasField(self, f):
            return f == "data" and self.data is not None
    up.on_proxy(Msg(f"{ROOT}/2/c/MediumFast/!a1b2c3d4", data=b"\x01\x02"))
    check("proxy handler forwards", bool(wait_for(lambda: len(br.pubs) >= 4, timeout=5)))
    check("proxy payload", br.pubs[3][1], b"\x01\x02")
    up.close()
    br.close()

    # --- rate cap and bounded queue (no broker: nothing drains)
    mesh_uplink.RATE_PER_MIN = 3
    br2 = FakeBroker()
    up2 = mesh_uplink.Uplink(f"mqtt://127.0.0.1:{br2.port}/{ROOT}", channels=["MediumFast"])
    for i in range(mesh_uplink.QUEUE_MAX + 5):
        up2.offer(f"{ROOT}/2/e/MediumFast/!a1b2c3d4", str(i))
    check("queue full counted", up2.stats()["dropped"].get("queue full"), 5)
    up2.start()
    wait_for(lambda: len(br2.pubs) >= 3, timeout=5)
    wait_for(lambda: False, timeout=0.6)
    check("rate cap holds the rest", len(br2.pubs), 3)
    check("oldest were the ones dropped", br2.pubs[0][1], b"5")
    up2.close()
    br2.close()
    os.unlink(cred.name)

    # --- add-on config and the engine's command line
    from addons.mesh import MeshAddon
    from mesh import MeshEngine
    for bad, why in (({"uplink": "mqtt://b/msh/US"}, "uplink without channels"),
                     ({"uplink": "mqtt://b/msh/US", "uplink_channels": "MediumFast"}, "channels as a string"),
                     ({"uplink": "mqtt://b/msh/US", "uplink_channels": ["TwelveCharsX"]}, "channel name too long")):
        try:
            MeshAddon(SimpleNamespace(), {"port": "ble:X", **bad})
            check(f"add-on refuses {why}", False)
        except ValueError:
            check(f"add-on refuses {why}", True)
    a = MeshAddon(SimpleNamespace(), {"port": "ble:X", "uplink": "mqtt://b/msh/US/AZ", "uplink_cred": "~/c",
                                      "uplink_channels": ["MediumFast"], "uplink_map": False})
    cmd = MeshEngine(None, SimpleNamespace(**{**vars(a.args), "mesh_log": None})).cmd
    check("engine passes uplink flags", [x for x in cmd if x.startswith("--uplink")],
          ["--uplink=mqtt://b/msh/US/AZ", "--uplink-cred=~/c", "--uplink-channel=MediumFast", "--uplink-no-map"])
    a = MeshAddon(SimpleNamespace(), {"port": "ble:X"})
    cmd = MeshEngine(None, SimpleNamespace(**{**vars(a.args), "mesh_log": None})).cmd
    check("no uplink, no flags", any(x.startswith("--uplink") for x in cmd), False)

    if FAILS:
        print(f"FAIL mesh_uplink_test: {len(FAILS)} failed")
        sys.exit(1)
    print("PASS mesh_uplink_test")


if __name__ == "__main__":
    main()
