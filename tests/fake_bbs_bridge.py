#!/usr/bin/env python3
"""A stand-in for mesh_bridge.py on the BBS's own node: the same JSON-lines
protocol, no radio.

    fake_bbs_bridge.py PORT [--key NAME=PATH ...]

On start: connected, info (this node !0000b055, "BBS"), a node list (BASE
!0000beef, RDG !0000cafe), then BASE sends the BBS a DM: "S rdg Gate / it is
open", a channel message (not a DM: the BBS must ignore it), a reaction (ignored),
and RDG is heard (an "rx"; one heard over MQTT too, which must not count).
Every "send" is answered "sent" with a packet id, then an ack: ok, except
to !0000dead (NO_RESPONSE). Each command received goes to $FAKE_BBS_LOG.
"""
import argparse
import json
import os
import sys
import time


def emit(**d):
    sys.stdout.write(json.dumps(d) + "\n")
    sys.stdout.flush()


def main():
    p = argparse.ArgumentParser()
    p.add_argument("port")
    p.add_argument("--key", action="append", default=[])
    p.parse_args()
    emit(ev="status", connected=True, error=None)
    emit(ev="info", me={"num": 0x0000b055, "id": "!0000b055", "long": "Test BBS node", "short": "BBS"},
         channels=[{"index": 0, "name": "LongFast", "role": "PRIMARY", "key_ok": None}], link="serial")
    emit(ev="nodes", nodes=[{"id": "!0000b055", "shortName": "BBS", "me": True},
                            {"id": "!0000beef", "shortName": "BASE"}, {"id": "!0000cafe", "shortName": "RDG"},
                            {"id": "!0000dead", "shortName": "TRK"}])
    time.sleep(0.2)
    emit(ev="msg", id=2001, **{"from": "!0000beef"}, to="!0000b055", ch=0, dm=True,
         text="S rdg Gate / it is open", snr=7.5, rssi=-90, hops=0)
    emit(ev="msg", id=2002, **{"from": "!0000beef"}, to="^all", ch=0, dm=False,
         text="L", snr=7.5, rssi=-90, hops=0)
    emit(ev="msg", id=2003, **{"from": "!0000beef"}, to="!0000b055", ch=0, dm=True,
         text="👍", snr=7.5, rssi=-90, hops=0, reply_id=2001, emoji=True)
    time.sleep(0.2)
    emit(ev="rx", **{"from": "!0000cafe"}, port="POSITION_APP", hops=0, mqtt=True)
    emit(ev="rx", **{"from": "!0000cafe"}, port="POSITION_APP", hops=0, mqtt=False)
    next_id = 7000
    for line in sys.stdin:
        m = json.loads(line)
        if os.environ.get("FAKE_BBS_LOG"):
            with open(os.environ["FAKE_BBS_LOG"], "a") as f:
                f.write(json.dumps(m) + "\n")
        if m.get("cmd") == "send":
            next_id += 1
            emit(ev="sent", ref=m["ref"], id=next_id)
            ok = m.get("to") != "!0000dead"
            emit(ev="ack", id=next_id, ok=ok, by=m.get("to"), reason=None if ok else "NO_RESPONSE")
    return 0


if __name__ == "__main__":
    sys.exit(main())
