"""An amplifier behind the radio (host file radios[].amp, server.py --amp
--max-drive-watts): the radio may not drive it past its cap. An XPA125B takes
5 W in at most; an X6200 can give 8 W, and its drive is settable over TCI.

Covers:
  - radio.drive_cap: rounded down so even TCI's whole-percent drive lands at
    or under the cap, across caps and rigs; None without an amp;
    Radio.validate lowers every power set to it, never raises one;
  - server.py --rig openx6200 on tests/fake_tci.py:
      * the radio's 50 % (4 W) at connect is lowered to the cap (31 %);
      * a page set to 100 % lands at the cap, with a notice;
      * the drive turned up at the radio is lowered again;
      * a radio that won't take the lower drive can't be keyed (rigctl T 1
        refused, never keyed at the radio);
      * keyed, a measured output over the cap unkeys it;
      * the negative control: the same rig with no amp keeps 50 % and takes
        100 %, so the checks above can fail the way the bug would;
  - server.py refuses --amp without --max-drive-watts, and a cap at or over
    the rig's own maximum;
  - render: the amp block becomes the two flags; a malformed one fails the
    render instead of leaving the amp unguarded.

No transmitting: the fake is all there is.

    .venv/bin/python tests/amp_drive_cap_test.py          (ONLY=<name part> to pick one)
"""
import asyncio
import json
import os
import subprocess
import sys
import time

import aiohttp

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, ROOT)
os.environ.pop("CC_OBS_TOKENS_FILE", None)

import radio  # noqa: E402
import rigs  # noqa: E402
import tci_test as T  # noqa: E402
from testkit import wait_for  # noqa: E402

AMP = ("--amp", "XPA125B", "--max-drive-watts", "2.5")
CAP_PCT = 31                     # 2.5 W of the X6200's 8 W, rounded down to TCI's whole percent
SETTLE = 1.2                     # server.AMP_SETTLE_S and a little: no key that soon after an over-cap report


def check(name, got, want):
    return T.check(name, got, want)


def check_true(name, cond, detail=""):
    return T.check_true(name, cond, detail)


def page(r, *msgs, settle=1.0):
    """Send messages over the radio's page socket; the notices it got back."""
    async def go():
        notes = []
        async with aiohttp.ClientSession() as s, s.ws_connect(f"http://127.0.0.1:{r.web}/ws") as ws:
            hello = json.loads((await ws.receive(timeout=5)).data)
            for m in msgs:
                await ws.send_str(json.dumps(m))
            end = time.monotonic() + settle
            while time.monotonic() < end:
                try:
                    msg = await ws.receive(timeout=max(0.05, end - time.monotonic()))
                except asyncio.TimeoutError:
                    break
                if msg.type == aiohttp.WSMsgType.TEXT:
                    d = json.loads(msg.data)
                    if d.get("t") == "notice":
                        notes.append(d.get("msg") or d.get("text") or "")
        return hello, notes
    return asyncio.run(go())


# -- in-process --

def test_drive_cap_math():
    check("no amp: no cap", radio.drive_cap(rigs.get("openx6200")), None)
    for rig in ("openx6200", "ic7300", "x6100", "g90"):
        caps = rigs.get(rig)
        for w in (0.5, 1, 2, 2.5, 3, 5):
            if w >= caps["max_watts"]:
                continue
            caps["max_drive_watts"] = w
            lvl = radio.drive_cap(caps)
            tci_w = round(lvl * 100 / 255) * caps["max_watts"] / 100
            civ_w = lvl / 255 * caps["max_watts"]
            check_true(f"{rig} cap {w} W: level {lvl} is at most {w} W either way",
                       tci_w <= w and civ_w <= w, f"tci {tci_w:.2f} W, civ {civ_w:.2f} W")
            check_true(f"{rig} cap {w} W: and within 3 % of it", civ_w >= w - caps["max_watts"] * 0.03,
                       f"{civ_w:.2f} W")
    caps = rigs.get("openx6200")
    caps["max_drive_watts"] = 2.5
    check("X6200 at 2.5 W: level 79 (31 %)", radio.drive_cap(caps), 79)
    r = radio.Radio(caps)
    check("validate lowers 255 to the cap", r.validate("power", 255), 79)
    check("validate lowers '200' (a string) to the cap", r.validate("power", "200"), 79)
    check("validate leaves a lower set alone", r.validate("power", 40), 40)
    check("validate leaves other levels alone", radio.Radio({**rigs.get("ic7300"), "max_drive_watts": 2.5})
          .validate("rf", 255), 255)


# -- server.py on the fake X6200 --

def test_connect_lowers_drive():
    r = T.Rig(*AMP)
    try:
        T.expect("the radio's 50 % at connect is lowered to the cap", lambda: r.fake.drive, CAP_PCT)
        hello, _ = page(r, settle=0.2)
        check("the page is told about the amp", (hello.get("config") or {}).get("amp"),
              {"name": "XPA125B", "max_drive_watts": 2.5})
    finally:
        r.close()


def test_page_set_capped():
    r = T.Rig(*AMP)
    try:
        T.expect("lowered at connect", lambda: r.fake.drive, CAP_PCT)
        _, notes = page(r, {"t": "set", "k": "power", "v": 255})
        T.expect("a 100 % set from the page lands at the cap", lambda: r.fake.drive, CAP_PCT)
        check_true("the page is told why", any("drive cap" in n for n in notes), repr(notes))
        page(r, {"t": "set", "k": "power", "v": 26})
        T.expect("a set under the cap goes through (10 %)", lambda: r.fake.drive, 10)
    finally:
        r.close()


def test_knob_lowered_again():
    r = T.Rig(*AMP)
    try:
        T.expect("lowered at connect", lambda: r.fake.drive, CAP_PCT)
        c = r.client()
        r.fake.drive_knob(90)
        time.sleep(0.3)                 # the radio's drive report reaches the server
        reply = c.cmd("T 1")
        check_true("keying with the knob at 90 % is refused", reply[0].startswith("RPRT -"), repr(reply))
        check("not keyed", r.fake.keyed, False)
        T.expect("the drive turned up at the radio is lowered again", lambda: r.fake.drive, CAP_PCT, timeout=5)
        time.sleep(SETTLE)
        c.cmd("T 1")
        T.expect("once it has held at the cap, it keys", lambda: r.fake.keyed, True)
        c.cmd("T 0")
        c.close()
    finally:
        r.close()


def test_stuck_drive_refuses_key():
    r = T.Rig(*AMP, fixed_drive=True)
    try:
        check_true("the server tried to lower it", wait_for(lambda: f"drive:0,{CAP_PCT}" in r.fake.log, 5))
        check("the radio kept 50 %", r.fake.drive, 50)
        c = r.client()
        reply = c.cmd("T 1")
        check_true("T 1 refused", reply[0].startswith("RPRT -"), repr(reply))
        time.sleep(0.5)
        check("never keyed at the radio", r.fake.keyed, False)
        check_true("the log says why", r.wait_log("amp: keying refused", timeout=2))
        time.sleep(7)                   # AMP_LOWER_TRIES at AMP_LOWER_EVERY_S, and then some
        n = sum(1 for line in r.fake.log if line.startswith(f"drive:0,{CAP_PCT}"))
        check_true("lowering is paced and gives up: at most 4 sets", 1 <= n <= 4, f"{n} sets")
        check_true("and says so", r.wait_log("kept its power over", timeout=2))
        reply = c.cmd("T 1")
        check_true("still refused", reply[0].startswith("RPRT -"), repr(reply))
        check("still never keyed", r.fake.keyed, False)
        c.close()
    finally:
        r.close()


def test_measured_over_unkeys():
    r = T.Rig(*AMP, tx_watts=6.0)       # the drive reads 31 %, but the radio puts out 6 W
    try:
        T.expect("lowered at connect", lambda: r.fake.drive, CAP_PCT)
        time.sleep(SETTLE)
        c = r.client()
        c.cmd("T 1")
        T.expect("keyed", lambda: r.fake.keyed, True)
        T.expect("measured 6 W over a 2.5 W cap: unkeyed", lambda: r.fake.keyed, False, timeout=4)
        check("by the server, not the radio's silence limit", r.fake.ended, ["unkeyed"])
        check_true("the log says why", r.wait_log("amp: measured 6.0 W", timeout=2))
        c.close()
    finally:
        r.close()


def test_under_cap_stays_keyed():
    r = T.Rig(*AMP)                     # drive 31 % -> 2.5 W measured
    try:
        T.expect("lowered at connect", lambda: r.fake.drive, CAP_PCT)
        time.sleep(SETTLE)
        c = r.client()
        c.cmd("T 1")
        T.expect("keyed", lambda: r.fake.keyed, True)
        time.sleep(1.5)                 # seven tx_sensors readings
        check("at the cap it stays keyed", r.fake.keyed, True)
        c.cmd("T 0")
        T.expect("unkeyed by T 0", lambda: r.fake.keyed, False)
        c.close()
    finally:
        r.close()


def test_no_amp_control():
    r = T.Rig()
    try:
        time.sleep(1.0)
        check("no amp: the radio's 50 % is left alone", r.fake.drive, 50)
        hello, _ = page(r, {"t": "set", "k": "power", "v": 255})
        T.expect("no amp: a 100 % set goes through", lambda: r.fake.drive, 100)
        check("no amp: none on the page", (hello.get("config") or {}).get("amp"), None)
        c = r.client()
        c.cmd("T 1")
        T.expect("no amp: keys at 8 W", lambda: r.fake.keyed, True)
        time.sleep(1.0)
        check("no amp: stays keyed at 8 W", r.fake.keyed, True)
        c.cmd("T 0")
        c.close()
    finally:
        r.close()


def test_bad_flags_refused():
    for extra, why in ((("--amp", "XPA125B"), "--amp needs --max-drive-watts"),
                       (("--max-drive-watts", "8"), "under the rig's 8 W")):
        p = subprocess.run([sys.executable, "server.py", "--rig", "openx6200", "--sim", *extra],
                           cwd=ROOT, capture_output=True, text=True, timeout=30)
        check_true(f"{' '.join(extra)}: refused at start", p.returncode != 0 and why in p.stderr,
                   p.stderr[-200:])


def sim_7300(*extra):
    """server.py --rig ic7300 --sim (it has an ATU) with its rigctl port; (proc, lines, rigctl port)."""
    import threading
    from testkit import free_port
    rport, web = free_port(), free_port()
    proc = subprocess.Popen([sys.executable, "server.py", "--rig", "ic7300", "--sim", "--no-audio",
                             "--listen", str(web), "--host", "127.0.0.1", "--rigctl-host", "127.0.0.1",
                             "--rigctl-port", str(rport), "-v", *extra],
                            cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    lines = []
    threading.Thread(target=lambda: lines.extend(proc.stdout), daemon=True).start()
    wait_for(lambda: any("rigctl listener on" in line for line in lines), 30)
    return proc, lines, rport


def test_radio_atu_refused_with_amp():
    for amp in (True, False):
        extra = ("--auto-tune", *AMP) if amp else ("--auto-tune",)
        proc, lines, rport = sim_7300(*extra)
        try:
            ignored = any("--auto-tune ignored: an amplifier" in line for line in lines)
            check(f"amp {amp}: auto-tune switched off", ignored, amp)
            c = T.Client(rport)
            time.sleep(1.0)
            reply = c.cmd("G TUNE")[0]
            if amp:
                check_true("amp: rigctl G TUNE refused", reply.startswith("RPRT -"), reply)
                check_true("amp: and says why", wait_for(
                    lambda: any("ATU tune refused" in line and "in line" in line for line in lines), 3))
            else:
                check("no amp (control): rigctl G TUNE tunes", reply, "RPRT 0")
            c.close()
        finally:
            proc.terminate()
            proc.wait(timeout=10)


# -- render --

def test_render_amp_block():
    from ranch_radio import render
    base = {"host": "mac-shack", "os": "macos", "repo": "/Users/you/ranch-radio",
            "python": "/Users/you/ranch-radio/.venv/bin/python",
            "radios": [{"id": "x6200", "name": "X6200", "rig": "openx6200", "device": "x6200.local:50001",
                        "web": 7311, "rigctl": 4542}]}
    h = json.loads(json.dumps(base))
    h["radios"][0]["amp"] = {"name": "XPA125B", "max_drive_watts": 2.5}
    args = render.server_args(h, h["radios"][0], str)
    i = args.index("--amp") if "--amp" in args else -1
    check("the amp block becomes the flags", args[i:i + 4] if i >= 0 else None,
          ["--amp", "XPA125B", "--max-drive-watts", "2.5"])
    check_true("no amp block: no flags", "--amp" not in render.server_args(base, base["radios"][0], str))
    for bad in ({"name": "XPA125B"}, {"name": "XPA125B", "max_drive_watts": 0},
                {"name": "XPA125B", "max_drive_watts": "2.5"}, {"name": "XPA 125B", "max_drive_watts": 2.5},
                {"name": "XPA125B", "max_drive_watts": 2.5, "max_drive": 2.5}, "XPA125B"):
        h = json.loads(json.dumps(base))
        h["radios"][0]["amp"] = bad
        try:
            render.check_values(h)
            check_true(f"refused: {bad!r}", False)
        except render.HostError:
            check_true(f"refused: {bad!r}", True)


if __name__ == "__main__":
    only = os.environ.get("ONLY")
    for name, fn in list(globals().items()):
        if name.startswith("test_") and (not only or only in name):
            print(f"-- {name}")
            fn()
    print("FAIL" if T.fails else "ok", f"({T.fails} failed)")
    sys.exit(1 if T.fails else 0)
