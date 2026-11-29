"""The license class of Pat's MyCall reaches a Winlink connect (license_class.py
through PatEngine): a stand-in for callook.info on this machine answers for
fake_pat's N9ABC.

  - Amateur Extra: an HF connect in the bottom 25 kHz of 20 m (14.010 MHz,
    outside General's data) is admitted, the lane arms and the session runs;
    the lookup asked for N9ABC, once
  - Technician: 20 m data (14.105 MHz) is refused naming Technician
    privileges, the lane stays disarmed, and no session reached Pat
  - telnet never asks for a class
  - the host file's winlink.license_class ("extra") wins: 14.010 MHz is
    admitted though the lookup would say Technician, and it is never asked

    .venv/bin/python tests/winlink_license_test.py
"""
import http.server
import json
import os
import sys
import tempfile
import threading

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import testkit  # noqa: E402
import winlink_test_lib as L  # noqa: E402
from winlink_test_lib import ended, fake_log, lane_ptt_refused  # noqa: E402

fails = 0


def check(name, got, want):
    global fails
    ok = got == want
    fails += not ok
    print(f"{'ok  ' if ok else 'FAIL'}  {name:58} got {got!r}" + ("" if ok else f" want {want!r}"))


class Callook(http.server.BaseHTTPRequestHandler):
    oper = "GENERAL"
    asked = []

    def do_GET(self):
        Callook.asked.append(self.path)
        body = json.dumps({"status": "VALID", "type": "PERSON",
                           "current": {"callsign": "N9ABC", "operClass": Callook.oper}}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


look = http.server.ThreadingHTTPServer(("127.0.0.1", testkit.free_port()), Callook)
threading.Thread(target=look.serve_forever, daemon=True).start()
LOOK_URL = f"http://127.0.0.1:{look.server_address[1]}/{{call}}/json"


def start():
    state = os.path.join(tempfile.mkdtemp(prefix="wllic-"), "addons.json")   # never the user's own
    return L.start({"FAKE_PAT_TX_S": "1"}, "--addons-state", state, "--license-url", LOOK_URL)


def page_with_mycall():
    page = L.WebPage(L.WEB)
    testkit.wait_for(lambda: page.snapshot().get("mycall") == "N9ABC", 10)
    check("Pat's MyCall is known", page.snapshot().get("mycall"), "N9ABC")
    return page


def connects(flog):
    return [r for r in fake_log(flog) if r.get("route") == "connect"]


# --- Amateur Extra: the bottom of 20 m
Callook.oper, Callook.asked = "EXTRA", []
server, flog = start()
try:
    page = page_with_mycall()
    page.send({"t": "winlink_connect", "url": "ardop:///N0DAJ?bw=2000MAX&freq=14010"})
    e = page.wait(lambda e: (e.get("t") == "winlink" and e.get("armed") is True)
                  or (e.get("t") == "notice" and "privileges" in e.get("msg", "")), 10)
    check("Extra: 14.010 MHz admitted (armed)", bool(e and e.get("armed")), True)
    e = page.wait(ended, 20)
    check("Extra: the session ran", e is not None, True)
    check("the lookup asked for N9ABC, once", Callook.asked, ["/N9ABC/json"])
    page.send({"t": "winlink_connect", "url": "telnet://N9ABC:pw@127.0.0.1:1/"})
    page.wait(ended, 10)
    check("telnet: no further lookup", Callook.asked, ["/N9ABC/json"])
    page.close()
finally:
    out = L.stop(server)
check("the class is logged", "N9ABC is Amateur Extra (FCC)" in out, True)

# --- Technician: no HF data but 10 m
Callook.oper, Callook.asked = "TECHNICIAN", []
server, flog = start()
try:
    page = page_with_mycall()
    before = len(connects(flog))
    page.send({"t": "winlink_connect", "url": "ardop:///N0DAJ?bw=2000MAX&freq=14105"})
    e = page.wait(lambda e: e.get("t") == "notice" and "privileges" in e.get("msg", ""), 10)
    check("Technician: 14.105 MHz refused", e is not None, True)
    check("the refusal names Technician", "at Technician privileges" in (e or {}).get("msg", ""), True)
    check("refused: lane still disarmed", lane_ptt_refused(), True)
    check("refused: nothing reached Pat", len(connects(flog)), before)
    page.close()
finally:
    L.stop(server)

# --- the host file states the class: no lookup at all
Callook.oper, Callook.asked = "TECHNICIAN", []
state = os.path.join(tempfile.mkdtemp(prefix="wllic-"), "addons.json")
server, flog = L.start({"FAKE_PAT_TX_S": "1"}, "--addons-state", state, "--license-url", LOOK_URL,
                       "--license-class", "extra")
try:
    page = page_with_mycall()
    page.send({"t": "winlink_connect", "url": "ardop:///N0DAJ?bw=2000MAX&freq=14010"})
    e = page.wait(lambda e: (e.get("t") == "winlink" and e.get("armed") is True)
                  or (e.get("t") == "notice" and "privileges" in e.get("msg", "")), 10)
    check("license_class extra: 14.010 MHz admitted", bool(e and e.get("armed")), True)
    page.wait(ended, 20)
    check("license_class set: the lookup was never asked", Callook.asked, [])
    page.close()
finally:
    out = L.stop(server)
check("the stated class is logged", "winlink.license_class" in out, True)

look.shutdown()
print(f"\n{'all passed' if not fails else f'{fails} FAILED'}")
sys.exit(1 if fails else 0)
