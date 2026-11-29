"""CW sent from text (cw_keyer.py, cw_tx.py, civ.py's 17 frames), against a
simulated rig (--sim, never hardware) and, for the CI-V frames, a CivRadio
that is never opened.

  Refused, nothing keyed (and said why)
  - not in CW; outside the license class's privileges (General at 7.150
    MHz, Technician at 14.030); a character with no Morse; too long for
    --tx-timeout at the speed asked; a speed out of range; --no-tx; STOP TX;
    a second message while one is going out
  Sent
  - in CW at 7.030 MHz: "sending" to every page, the radio keyed, the
    transmitter held (a page's PTT refused meanwhile), "done" and unkeyed
    after its length
  Stopped, the radio's keyer first
  - STOP TX mid-message: "stopped", unkeyed; a new message refused until
    Resume, then sent
  - cw_abort; the page that sent it closing
  - read-only pages may send cw_abort (it only stops), not cw_send
  CI-V (an IC-7300 that is never opened)
  - speed, then 17 frames of at most 30 characters, words whole, prosigns
    as "^AR"; stop_cw drops the frames not yet written and queues 17 FF;
    STOP TX's drop_pending_keys drops queued CW frames too; the key-speed
    values Hamlib's table gives (6, 7, 20, 48 WPM)
  - a rig without the cw_send feature refuses (the G90)
  Host file
  - radios[].license_class renders --license-class (absent: none, General);
    a value that is not a class is refused

    python3 tests/cw_send_test.py
"""
import asyncio
import json
import os
import socket
import subprocess
import sys
import time

import aiohttp

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tests"))
import testkit  # noqa: E402

fails = 0


def check(name, ok, detail=""):
    global fails
    fails += not ok
    print(f"{'ok  ' if ok else 'FAIL'}  {name:70} {detail}")


class Page:
    def __init__(self, ws):
        self.ws, self.msgs = ws, []
        self.task = asyncio.ensure_future(self._read())

    async def _read(self):
        async for m in self.ws:
            if m.type == aiohttp.WSMsgType.TEXT:
                self.msgs.append(json.loads(m.data))

    async def send(self, m):
        await self.ws.send_str(json.dumps(m))

    def cw(self, state=None):
        return [d for d in self.msgs if d.get("t") == "cw" and (state is None or d.get("state") == state)]

    def notices(self, text):
        return [d["msg"] for d in self.msgs if d.get("t") == "notice" and text in d.get("msg", "")]

    def state(self, key):
        v = None
        for d in self.msgs:
            if d.get("t") == "hello":
                v = d["state"].get(key, v)
            elif d.get("t") == "state" and key in d.get("d", {}):
                v = d["d"][key]
        return v

    async def wait(self, pred, timeout=5.0):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            if pred():
                return True
            await asyncio.sleep(0.05)
        return False


async def run(scenario, extra=()):
    port, web = testkit.free_port(), testkit.free_port()
    env = dict(os.environ)
    env.pop("CC_OBS_TOKENS_FILE", None)
    proc = subprocess.Popen([sys.executable, "server.py", "--sim", "--rig", "ic7300", "--no-audio",
                             "--listen", str(web), "--rigctl-port", str(port), "--tx-timeout", "20", *extra],
                            cwd=ROOT, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    try:
        for _ in range(80):
            try:
                socket.create_connection(("127.0.0.1", port), timeout=0.2).close()
                break
            except OSError:
                await asyncio.sleep(0.1)
        async with aiohttp.ClientSession() as s:
            async with s.ws_connect(f"http://127.0.0.1:{web}/ws") as ws:
                page = Page(ws)
                await asyncio.sleep(3.5)              # past the post-connect arming window
                await scenario(page, lambda: s.ws_connect(f"http://127.0.0.1:{web}/ws"))
                page.task.cancel()
    finally:
        proc.terminate()
        out = proc.communicate(timeout=10)[0]
    check("no server traceback", "Traceback" not in out, out[-600:] if "Traceback" in out else "")
    return out


async def tune(page, freq, mode):
    await page.send({"t": "sim_panel", "d": {"freq": freq, "mode": mode}})
    await asyncio.sleep(0.3)


async def refused(page, text, wpm, words):
    """Refused for `words`, and nothing new started sending."""
    n, sending = len(page.cw("refused")), len(page.cw("sending"))
    await page.send({"t": "cw_send", "text": text, "wpm": wpm})
    ok = await page.wait(lambda: len(page.cw("refused")) > n, 3)
    why = page.cw("refused")[-1]["why"] if ok else ""
    return ok and words.lower() in why.lower() and len(page.cw("sending")) == sending, why


async def main():
    # --- refusals, then a message sent and released
    async def basic(page, _new):
        await tune(page, 7_030_000, "USB")
        ok, why = await refused(page, "CQ TEST", 25, "put it in CW")
        check("not in CW: refused", ok, why)
        await tune(page, 7_150_000, "CW")
        ok, why = await refused(page, "CQ TEST", 25, "outside a General")
        check("General at 7.150 MHz (the 40 m gap): refused", ok, why)
        await tune(page, 7_030_000, "CW")
        ok, why = await refused(page, "CQ # TEST", 25, "no Morse for '#'")
        check("a character with no Morse: refused, named", ok, why)
        ok, why = await refused(page, "CQ TEST " * 12, 6, "transmit limit")
        check("too long for --tx-timeout 20 at 6 WPM: refused", ok, why)
        ok, why = await refused(page, "CQ TEST", 99, "6..48 WPM")
        check("speed out of range: refused", ok, why)
        check("  nothing keyed by any of those", page.state("tx") is not True)

        await page.send({"t": "cw_send", "text": "CQ TEST DE N0CALL K", "wpm": 30})
        sent = await page.wait(lambda: page.cw("sending"), 3)
        check("in CW at 7.030: sending, to the page", sent)
        check("  the radio keyed", await page.wait(lambda: page.state("tx") is True, 2))
        ok, why = await refused(page, "TEST", 30, "still going out")
        check("  a second message meanwhile: refused", ok, why)
        await page.send({"t": "set", "k": "tx", "v": True})
        check("  a page's PTT meanwhile: refused (another operator)",
              await page.wait(lambda: page.notices("Another operator is transmitting"), 2))
        secs = page.cw("sending")[0]["secs"] if sent else 0
        done = await page.wait(lambda: page.cw("done"), secs + 4)
        check(f"  done after its length ({secs} s), unkeyed",
              done and await page.wait(lambda: page.state("tx") is False, 2))
        # Anyone may unkey (server.key): a page's PTT key-up ends a CW message
        # too, the keyer first: the safe direction.
        await page.send({"t": "cw_send", "text": "CQ CQ DE N0CALL K", "wpm": 18})
        await page.wait(lambda: len(page.cw("sending")) >= 2, 3)
        await page.send({"t": "set", "k": "tx", "v": False})
        check("  a page's key-up mid-message: stopped, unkeyed",
              await page.wait(lambda: page.cw("stopped"), 2) and await page.wait(lambda: page.state("tx") is False, 1.5))
    await run(basic)

    # --- STOP TX mid-message, then Resume
    async def stop(page, _new):
        await tune(page, 7_030_000, "CW")
        await page.send({"t": "cw_send", "text": "CQ CQ DE N0CALL K", "wpm": 18})
        await page.wait(lambda: page.cw("sending"), 3)
        await asyncio.sleep(0.5)
        await page.send({"t": "tx_stop"})
        check("STOP TX mid-message: stopped", await page.wait(lambda: page.cw("stopped"), 2),
              repr([(d.get("t"), d.get("state"), d.get("why") or d.get("msg")) for d in page.msgs
                    if d.get("t") in ("cw", "notice", "tx_stop")]))
        check("  unkeyed at once", await page.wait(lambda: page.state("tx") is False, 1.5))
        ok, why = await refused(page, "TEST", 25, "STOP TX")
        check("  a new message refused until Resume", ok, why)
        await page.send({"t": "tx_resume"})
        await asyncio.sleep(0.3)
        await page.send({"t": "cw_send", "text": "TEST", "wpm": 25})
        check("  after Resume: sent", await page.wait(lambda: page.cw("sending"), 3))
    await run(stop)

    # --- cw_abort, and the sending page closing
    async def abort(page, new):
        await tune(page, 7_030_000, "CW")
        await page.send({"t": "cw_send", "text": "CQ CQ DE N0CALL K", "wpm": 18})
        await page.wait(lambda: page.cw("sending"), 3)
        await page.send({"t": "cw_abort"})
        check("cw_abort: stopped, unkeyed", await page.wait(lambda: page.cw("stopped"), 2)
              and await page.wait(lambda: page.state("tx") is False, 1.5))
        async with new() as ws2:
            other = Page(ws2)
            await asyncio.sleep(0.3)
            await other.send({"t": "cw_send", "text": "CQ CQ DE N0CALL K", "wpm": 18})
            await page.wait(lambda: len(page.cw("sending")) >= 1, 3)
            await asyncio.sleep(0.3)
            other.task.cancel()
        check("the page that sent it closes: stopped",
              await page.wait(lambda: any("closed" in d.get("why", "") for d in page.cw("stopped")), 3))
        check("  unkeyed", await page.wait(lambda: page.state("tx") is False, 1.5))
    await run(abort)

    # --- --no-tx, and a Technician
    async def notx(page, _new):
        await tune(page, 7_030_000, "CW")
        ok, why = await refused(page, "TEST", 25, "--no-tx")
        check("--no-tx: refused", ok, why)
    await run(notx, ("--no-tx",))

    # --- break-in, the power for CW, a radio that never keys
    async def keying(page, _new):
        await tune(page, 7_030_000, "CW")
        check("the IC-7300's break-in is in its state (the sim: semi)", page.state("bkin") == 1, repr(page.state("bkin")))
        await page.send({"t": "set", "k": "bkin", "v": 0})
        await page.wait(lambda: page.state("bkin") == 0, 2)
        ok, why = await refused(page, "TEST", 25, "break-in is off")
        check("break-in off: refused, saying how to fix it", ok and "Semi" in why, why)
        await page.send({"t": "set", "k": "bkin", "v": 1})
        await page.wait(lambda: page.state("bkin") == 1, 2)
        await page.send({"t": "cw_send", "text": "TEST", "wpm": 25})
        check("Set Semi (a set of bkin 1): then sent", await page.wait(lambda: page.cw("sending"), 3))
        await page.wait(lambda: page.cw("done"), 6)

        base = page.state("power")
        n = len(page.cw("refused"))
        await page.send({"t": "cw_send", "text": "TEST", "wpm": 25, "watts": 500})
        await page.wait(lambda: len(page.cw("refused")) > n, 3)
        why = page.cw("refused")[-1]["why"]
        check("power out of range: refused, naming the radio's 1..100 W", "1..100 W" in why, why)
        seen = []
        await page.send({"t": "cw_send", "text": "TEST TEST", "wpm": 25, "watts": 25})
        await page.wait(lambda: page.state("tx") is True, 3)
        seen.append(page.state("power"))
        check("25 W asked: the radio's power set to 64/255 while it sends", seen == [64], f"{seen} (was {base})")
        await page.wait(lambda: page.cw("done") and len(page.cw("done")) >= 2, 8)
        check("  and put back to what it was once receiving",
              await page.wait(lambda: page.state("power") == base, 8), f"{page.state('power')} vs {base}")

        await page.send({"t": "cw_send", "text": "TEST TEST TEST", "wpm": 20, "watts": 25})
        await page.wait(lambda: page.state("power") == 64, 3)
        await page.send({"t": "set", "k": "power", "v": 200})
        await page.wait(lambda: len(page.cw("done")) >= 3, 10)
        await asyncio.sleep(1.0)
        check("  power changed by someone meanwhile: theirs stands, not put back", page.state("power") == 200,
              repr(page.state("power")))

        await page.send({"t": "sim_panel", "d": {"bkin": None}})     # reads fine, never keys
        await asyncio.sleep(0.3)
        n = len(page.cw("stopped"))
        await page.send({"t": "cw_send", "text": "CQ CQ DE N0CALL K", "wpm": 18})
        stopped = await page.wait(lambda: len(page.cw("stopped")) > n, 5)
        why = page.cw("stopped")[-1]["why"] if stopped else ""
        check("a radio that never keys: stopped within KEY_WAIT_S, saying so", stopped and "didn't key" in why, why)
        check("  the transmitter released", await page.wait(lambda: page.state("tx") is False, 1.5))
        await page.send({"t": "sim_panel", "d": {"bkin": 1}})
        await asyncio.sleep(0.3)
        await page.send({"t": "cw_send", "text": "TEST", "wpm": 25})
        check("  break-in back on: sent again (the refusal held nothing)", await page.wait(
            lambda: len(page.cw("sending")) >= 5, 3), str(len(page.cw("sending"))))
    await run(keying)

    async def tech(page, _new):
        await tune(page, 14_030_000, "CW")
        ok, why = await refused(page, "TEST", 25, "outside a Technician")
        check("Technician at 14.030 MHz: refused", ok, why)
        await tune(page, 7_030_000, "CW")
        await page.send({"t": "cw_send", "text": "TEST", "wpm": 25})
        check("Technician at 7.030 MHz: sent", await page.wait(lambda: page.cw("sending"), 3))
    await run(tech, ("--license-class", "technician"))


asyncio.run(main())

# --- read-only pages
import server  # noqa: E402
check("read-only pages may send cw_abort (it only stops), not cw_send",
      ("cw_abort" in server.Station.READONLY_OK, "cw_send" in server.Station.READONLY_OK), "")
check("  (as a pair)", "cw_abort" in server.Station.READONLY_OK and "cw_send" not in server.Station.READONLY_OK)

# --- CI-V frames, on an IC-7300 that is never opened
import civ  # noqa: E402
import rigs  # noqa: E402


async def civ_frames():
    r = civ.CivRadio(rigs.PROFILES["ic7300"], "/dev/null")
    await r.send_cw("CQ CQ CQ DE N0CALL N0CALL N0CALL <AR> PSE K", 20)
    q = [f for k, f in r._ordered if k == "cw"]
    check("speed first: 14 0C 00 84 (20 WPM)", q and q[0][4:8] == bytes([0x14, 0x0C, 0x00, 0x84]), q[0].hex(" ") if q else "")
    texts = [f[5:-1].decode() for f in q[1:]]
    check("then the first 17 frame (the rest are paced)", texts == ["CQ CQ CQ DE N0CALL N0CALL "], repr(texts))
    await asyncio.sleep(0)
    check("frames of at most 30, words whole, prosigns ^AR",
          civ.cw_frames("CQ CQ CQ DE N0CALL N0CALL N0CALL <AR> PSE K") == ["CQ CQ CQ DE N0CALL N0CALL ", "N0CALL ^AR PSE K"])
    await r.stop_cw()
    q = [f for k, f in r._ordered if k == "cw"]
    check("stop_cw: frames not yet written dropped, 17 FF queued",
          [f[4:-1].hex() for f in q] == ["140c0084", "17ff"], [f[4:-1].hex() for f in q])
    check("  the paced rest cancelled", r._cw_task is None)
    r2 = civ.CivRadio(rigs.PROFILES["ic7300"], "/dev/null")
    await r2.send_cw("TEST", 25)
    dropped = r2.drop_pending_keys()
    check("STOP TX's drop_pending_keys drops a queued CW frame",
          (dropped, [f[4] for k, f in r2._ordered if k == "cw"]) == (1, [0x14]))
    check("key speed: Hamlib's 6, 7, 20, 48 WPM -> 0, 7, 84, 250",
          [civ.cw_key_speed(w) for w in (6, 7, 20, 48)] == [0, 7, 84, 250])
    try:
        civ.cw_frames("CQ <SN>")
        check("a prosign the keyer is not known to send: refused", True)
    except ValueError:
        check("a prosign the keyer is not known to send: refused", False)
    try:
        civ.cw_frames("CQ ' K")
        check("a character the keyer is not known to send: refused", False)
    except ValueError as e:
        check("a character the keyer is not known to send: refused, named", "'" in str(e), str(e))
    r3 = civ.CivRadio(rigs.PROFILES["ic7300"], "/dev/null")
    check("break-in polled on the IC-7300 (16 47)", (0x16, b"\x47") in r3._slow_polls)
    check("  not on a rig without bkin (the G90)",
          (0x16, b"\x47") not in civ.CivRadio(rigs.PROFILES["g90"], "/dev/null")._slow_polls)
    r3._handle(bytes([0xE0, 0x94, 0x16, 0x47, 0x00]))
    check("  its reply read: 00 is off", r3.state["bkin"] == 0, repr(r3.state["bkin"]))
    await r3.set("bkin", 1)
    q = [f for k, f in r3._cmds.items() if k == "bkin"]
    check("  set semi: 16 47 01", q and q[0][4:-1].hex() == "164701", q[0].hex(" ") if q else "")
    r3._last_written = r3._frame(0x17, b"TEST")
    r3._handle(bytes([0xE0, 0x94, civ.NG]))
    r3._last_written = r3._frame(0x14, b"\x0a\x00\x64")
    r3._handle(bytes([0xE0, 0x94, civ.NG]))
    check("an NG reply to a 17 frame counts as a refused CW frame; to anything else, not", r3.cw_ng == 1, str(r3.cw_ng))
    check("only the IC-7300 has cw_send (the G90 does not)",
          ("cw_send" in rigs.PROFILES["ic7300"]["features"], "cw_send" in rigs.PROFILES["g90"]["features"],
           "cw_send" in rigs.PROFILES["ic705"]["features"]) == (True, False, False))


asyncio.run(civ_frames())

# --- the host file: radios[].license_class -> --license-class
import copy  # noqa: E402

from ranch_radio import render  # noqa: E402

h = render.load(os.path.join(ROOT, "examples", "hosts", "mac-shack.json"))
r0 = h["radios"][0]
check("no license_class in the host file: no --license-class (the server's default, General)",
      "--license-class" not in render.server_args(h, r0, lambda x: x))
h2 = copy.deepcopy(h)
h2["radios"][0]["license_class"] = "extra"
argv = render.server_args(h2, h2["radios"][0], lambda x: x)
check("license_class extra: --license-class extra",
      argv[argv.index("--license-class") + 1:argv.index("--license-class") + 2] == ["extra"] if "--license-class" in argv else False)
h3 = copy.deepcopy(h)
h3["radios"][0]["license_class"] = "ham"
try:
    render.check_values(h3)
    check("a license_class that is not one: refused", False)
except render.HostError as e:
    check("a license_class that is not one: refused, named", "license_class" in str(e), str(e))
print(f"\n{'all passed' if not fails else f'{fails} FAILED'}")
sys.exit(1 if fails else 0)
