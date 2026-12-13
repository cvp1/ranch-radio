"""The BBS post office's sked through the real Winlink engine (winlink.py's
post_message, read_box, connect), in a real station with fake Pat
(tests/fake_pat.py) and the fake BBS bridge. Nothing on air: the peer is
reached over telnet, which keys no radio.

  - "sked now" from the operator's page puts the batch in Pat's outbox:
    to the peer's call, P2P only, subject "RRBBS v1 ranch>town 0"
  - and starts the session itself, with no page owning it (the sked's
    case): /api/connect with the peer's URL; the batch goes and leaves
    Pat's outbox; the BBS says the sked is done, nothing degraded
  - an HF peer: the batch goes in Pat's outbox, the operator is told, and
    no session starts

    python3 tests/bbs_winlink_test.py
"""
import json
import os
import sys
import tempfile
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, ROOT)
os.chdir(ROOT)

import bbs_seal  # noqa: E402
import testkit  # noqa: E402
import winlink_test_lib as lib  # noqa: E402
from winlink_test_lib import WebPage as Page  # noqa: E402

fails = 0


def check(name, got, want):
    global fails
    ok = got == want
    fails += not ok
    print(f"{'ok  ' if ok else 'FAIL'} {name}" + ("" if ok else f"\n     got:  {got!r}\n     want: {want!r}"))


tmp = tempfile.mkdtemp()
KEY = os.path.join(tmp, "peer", "pair.key")
bbs_seal.load_key(KEY, create=True)
PEER_URL = "telnet://N9ABC:pw@127.0.0.1:1/N0XYZ"      # fake Pat is N9ABC; the peer post office is N0XYZ
bbs = {"enabled": True, "port": "usb:BBSNODE", "python": sys.executable,
       "bridge": os.path.join(ROOT, "tests", "fake_bbs_bridge.py"), "db": os.path.join(tmp, "bbs.sqlite"),
       "key": os.path.join(tmp, "keys", "mail.key"), "name": "Test BBS", "sysops": ["!0000beef"],
       "post_office": {"name": "ranch", "peers": [
           {"name": "town", "addr": f"127.0.0.1:{testkit.free_port()}", "key": KEY,
            "winlink": {"call": "N0XYZ", "url": PEER_URL, "role": "call"}},
           {"name": "mesa", "addr": f"127.0.0.1:{testkit.free_port()}", "key": KEY,
            "winlink": {"call": "N0MSA", "url": "ardop:///N0MSA?freq=7101.5", "role": "call"}}]}}
addons_file = os.path.join(tmp, "addons.json")
with open(addons_file, "w") as f:
    json.dump({"bbs": bbs}, f)

os.environ["FAKE_BBS_LOG"] = os.path.join(tmp, "bridge.jsonl")
p, logf = lib.start({"FAKE_PAT_P2P": "N0XYZ", "FAKE_PAT_NO_PTT": "1"}, "--addons", addons_file, "--winlink-session-max", "60")
try:
    page = Page(lib.WEB)

    def pat(route):
        return [e for e in lib.fake_log(logf) if e.get("route") == route]

    page.send({"t": "addon", "addon": "bbs", "do": "sked_now", "peer": "town"})
    ok = testkit.wait_for(lambda: pat("compose"), 15)
    c = pat("compose")[0]["fields"] if ok else {}
    check("sked now: the batch in Pat's outbox, to the peer's call, P2P only",
          (c.get("to"), c.get("subject"), bool(c.get("p2ponly"))), ("N0XYZ", "RRBBS v1 ranch>town 0", True))
    check("sked now: in the clear, says so", "anyone listening can read it" in c.get("body", ""), True)
    check("sked now: the session starts with no page owning it, to the peer's URL",
          testkit.wait_for(lambda: any(PEER_URL.split("@")[1] in str(e.get("url", "")) for e in pat("connect")), 15),
          True)
    def pat_out():
        with urllib.request.urlopen(f"http://127.0.0.1:{lib.PATP}/api/mailbox/out", timeout=3) as r:
            return [m for m in json.loads(r.read()) if m.get("Subject", "").startswith("RRBBS")]
    check("sked now: the batch went: out of Pat's outbox", testkit.wait_for(lambda: not pat_out(), 20), True)
    check("sked now: nothing degraded about the sked",
          testkit.wait_for(lambda: "sked" not in urllib.request.urlopen(
              f"http://127.0.0.1:{lib.WEB}/healthz", timeout=3).read().decode(), 5), True)

    n_connect = len(pat("connect"))
    page.send({"t": "addon", "addon": "bbs", "do": "sked_now", "peer": "mesa"})
    check("HF peer: the batch in Pat's outbox",
          testkit.wait_for(lambda: any(e["fields"].get("to") == "N0MSA" for e in pat("compose")), 15), True)
    check("HF peer: the operator is told to call",
          bool(page.wait(lambda e: "call them from the Winlink page" in e.get("msg", ""), 10)), True)
    check("HF peer: no session starts", len(pat("connect")), n_connect)
finally:
    lib.stop(p)

print(f"\n{'all passed' if not fails else f'{fails} FAILED'}")
sys.exit(1 if fails else 0)
