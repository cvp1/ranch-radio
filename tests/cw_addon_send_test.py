"""The CW add-on's sending side (addons/cw.py): what it hands the radio
server and when, against a fake radio whose control socket answers cw_send
the way cw_keyer.py does (sending, then done; refused for text with
REFUSE). The gates themselves are the radio server's (tests/cw_send_test.py).

  - Send goes to the radio as {"t": "cw_send", text, wpm}, words squeezed
  - typed ahead while one goes out: waits, then goes after "done", in order;
    at most QUEUE_MAX wait
  - a refusal from the radio clears everything waiting
  - a repeated CQ: sent `repeat` times, gap apart; repeat and gap bounded;
    stopped by Stop (cw_abort to the radio), by a refusal, and when a
    station is decoded near our frequency between repeats (answered)
  - the control socket closing clears the queue and the repeat
  - read: the radio's cw snapshot from its hello (wired, license class)
  - a radio server older than CW sending (no cw in its hello): Send is
    refused with why, nothing goes to the radio
  - no word back about a message in ASK_S: it's given up on, the queue
    cleared, and cw_abort sent

    python3 tests/cw_addon_send_test.py
"""
import asyncio
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))
from aiohttp import WSMsgType, web  # noqa: E402

import testkit  # noqa: E402
from addons import Addons  # noqa: E402
from addons import cw as cwmod  # noqa: E402

fails = 0
TOKEN = "t0ken"


def check(name, got, want):
    global fails
    ok = got == want
    fails += not ok
    print(f"{'ok  ' if ok else 'FAIL'} {name}" + ("" if ok else f"\n     got:  {got!r}\n     want: {want!r}"))


class Radio:
    def __init__(self, web):
        self.id, self.name, self.web, self.present = "ic7300", "IC-7300", web, True


class Watch:
    rig = {"freq": 7_030_000, "mode": "CW", "tx": False, "connected": True}


class Host:
    def __init__(self, web):
        self.radios = [Radio(web)]
        self.watches = {"ic7300": Watch()}
        self.token, self.auth = TOKEN, None
        self.sent = []

    def notice(self, msg, *a):
        self.sent.append({"notice": msg})

    def _broadcast(self, payload):
        self.sent.append(json.loads(payload))

    async def _send(self, ws, payload):
        self.sent.append(json.loads(payload))


class FakeRadio:
    """/ws: a hello with a cw snapshot; cw_send -> sending, done after `secs`;
    text with REFUSE -> refused; cw_abort -> stopped. Keeps what it got."""

    def __init__(self, secs=0.4, old=False, silent=False):
        self.got, self.secs, self.port, self.ws = [], secs, testkit.free_port(), None
        self.old, self.silent = old, silent      # old: no cw in the hello; silent: never answers cw_send
        self._done = None

    async def start(self):
        app = web.Application()
        app.router.add_get("/ws", self.ctl)
        app.router.add_get("/audio", self.audio)
        self.runner = web.AppRunner(app)
        await self.runner.setup()
        await web.TCPSite(self.runner, "127.0.0.1", self.port).start()

    async def audio(self, request):
        ws = web.WebSocketResponse()
        await ws.prepare(request)
        async for _ in ws:
            pass
        return ws

    async def ctl(self, request):
        ws = self.ws = web.WebSocketResponse()
        await ws.prepare(request)
        hello = {"t": "hello", "state": {"power": 255, "bkin": 0, "freq": 7_030_000}}
        if not self.old:
            hello["cw"] = {"wired": True, "license_class": "general"}
        await ws.send_str(json.dumps(hello))
        async for msg in ws:
            if msg.type != WSMsgType.TEXT:
                continue
            m = json.loads(msg.data)
            self.got.append(m)
            if m["t"] == "cw_send" and self.silent:
                continue
            if m["t"] == "cw_send":
                if "REFUSE" in m["text"]:
                    await ws.send_str(json.dumps({"t": "cw", "state": "refused", "why": "Not sent: a test refusal."}))
                    continue
                await ws.send_str(json.dumps({"t": "cw", "state": "sending", "text": m["text"], "wpm": m["wpm"],
                                              "secs": self.secs}))
                self._done = asyncio.ensure_future(self._finish(ws, m["text"]))
            elif m["t"] == "set":
                await ws.send_str(json.dumps({"t": "state", "d": {m["k"]: m["v"]}}))
            elif m["t"] == "cw_abort":
                if self._done is None:          # cw_keyer.stop: says "stopped" only for a message it had
                    continue
                self._done.cancel()
                self._done = None
                await ws.send_str(json.dumps({"t": "cw", "state": "stopped", "why": "Stop pressed"}))
        return ws

    async def _finish(self, ws, text):
        await asyncio.sleep(self.secs)
        self._done = None
        if not ws.closed:
            await ws.send_str(json.dumps({"t": "cw", "state": "done", "text": text}))

    def sends(self):
        return [m["text"] for m in self.got if m["t"] == "cw_send"]

    async def stop(self):
        await self.runner.cleanup()


async def until(pred, timeout=10):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if pred():
            return True
        await asyncio.sleep(0.05)
    return bool(pred())


async def setup(secs=0.4, **kw):
    radio = FakeRadio(secs, **kw)
    await radio.start()
    host = Host(radio.port)
    reg = Addons(host, {"cw": {"enabled": True}}, state_path=None)
    await reg.start()
    a = reg.get("cw")
    await until(lambda: a._ctl is not None, 5)
    return radio, host, reg, a


async def say(reg, verb, **kw):
    await reg.command(None, {"t": "addon", "addon": "cw", "do": verb, **kw})


async def main():
    radio, host, reg, a = await setup()
    check("the radio's cw snapshot read from its hello", await until(lambda: a.radio_cw.get("wired") is True), True)
    await say(reg, "send", text="  CQ   TEST  ", wpm=24)
    check("Send: cw_send to the radio, words squeezed", await until(lambda: radio.sends() == ["CQ TEST"]), True)
    check("  with its speed", [m.get("wpm") for m in radio.got if m["t"] == "cw_send"], [24])
    check("  no power asked: none sent (the radio's own stands)", "watts" in radio.got[-1], False)
    check("the radio's power and break-in read from its hello", a.radio_set, {"power": 255, "bkin": 0})
    check("  and offered to the page", a.snapshot()["radio_set"], {"power": 255, "bkin": 0})
    await say(reg, "bkin", v=1)
    check("Set Semi: a set of bkin 1 to the radio",
          await until(lambda: any(m == {"t": "set", "k": "bkin", "v": 1} for m in radio.got)), True)
    check("  the radio's state change read back", await until(lambda: a.radio_set.get("bkin") == 1), True)
    n = len(radio.got)
    await say(reg, "bkin", v=5)
    await say(reg, "bkin", v=True)
    await asyncio.sleep(0.3)
    check("  a break-in value that isn't 0/1/2: nothing sent", len(radio.got), n)
    await until(lambda: a.tx and a.tx["state"] == "done")
    await say(reg, "send", text="ONE", wpm=24, watts=25)
    await until(lambda: a.tx and a.tx["state"] == "sending")
    await say(reg, "send", text="TWO", wpm=24, watts=25)
    await say(reg, "send", text="THREE", wpm=24, watts=25)
    check("typed ahead: waits while one goes out", list(t for t, _ in a.queue), ["TWO", "THREE"])
    check("  then goes after done, in order", await until(lambda: radio.sends()[-3:] == ["ONE", "TWO", "THREE"]), True)
    check("  each with the power the page asked for (queued ones too)",
          [m.get("watts") for m in radio.got if m["t"] == "cw_send"][-3:], [25, 25, 25])
    await until(lambda: a.tx and a.tx["state"] == "done" and not a.queue)
    await say(reg, "send", text="BUSY", wpm=24)
    await until(lambda: a.tx and a.tx["state"] == "sending")
    for i in range(cwmod.QUEUE_MAX + 2):
        await say(reg, "send", text=f"Q{i}", wpm=24)
    check(f"  at most {cwmod.QUEUE_MAX} wait", len(a.queue), cwmod.QUEUE_MAX)
    await say(reg, "abort")
    check("Stop: cw_abort to the radio, the queue cleared",
          (await until(lambda: any(m["t"] == "cw_abort" for m in radio.got)), list(a.queue)), (True, []))
    await asyncio.sleep(0.6)
    check("  nothing that was waiting goes out after", [t for t in radio.sends() if t.startswith("Q")], [])

    # --- a refusal clears what waits
    await say(reg, "send", text="FIRST", wpm=24)
    await until(lambda: a.tx and a.tx["state"] == "sending")
    await say(reg, "send", text="REFUSE ME", wpm=24)
    await say(reg, "send", text="AFTER", wpm=24)
    await until(lambda: a.tx and a.tx["state"] == "done")
    check("a refusal from the radio clears everything waiting",
          await until(lambda: a.tx and a.tx["state"] == "refused" and not a.queue), True)
    await asyncio.sleep(0.6)
    check("  nothing after it goes out", "AFTER" in radio.sends(), False)

    # --- repeat
    n0 = len(radio.sends())
    await say(reg, "send", text="CQ CQ DE N0CALL K", wpm=24, repeat=2, gap=3)
    check("repeat 2, 3 s apart: sent twice", await until(lambda: len(radio.sends()) - n0 == 2, 10), True)
    await asyncio.sleep(4)
    check("  and no more", len(radio.sends()) - n0, 2)
    for bad in ({"repeat": 0, "gap": 5}, {"repeat": 11, "gap": 5}, {"repeat": 3, "gap": 1}, {"repeat": 3, "gap": 61}):
        n = len(radio.sends())
        await say(reg, "send", text="CQ", wpm=24, **bad)
        await asyncio.sleep(0.2)
        check(f"  repeat out of bounds {bad}: nothing sent", len(radio.sends()), n)
    n0 = len(radio.sends())
    await say(reg, "send", text="CQ CQ DE N0CALL K", wpm=24, repeat=5, gap=3)
    await until(lambda: a.repeat and a.repeat["since"] is not None, 5)
    await say(reg, "abort")
    await asyncio.sleep(3.5)
    check("  Stop during the gap: no more repeats", (len(radio.sends()) - n0, a.repeat), (1, None))

    # --- answered: a station decoded near us while we listen
    n0 = len(radio.sends())
    await say(reg, "send", text="CQ CQ DE N0CALL K", wpm=24, repeat=5, gap=3)
    await until(lambda: a.repeat and a.repeat["since"] is not None, 5)
    since = a.repeat["since"]
    a._dial = (7_030_000, "CW")
    a.meta[99] = {"first": since + 0.5, "dial": a._dial}
    real = a._channels
    a._channels = lambda: [{"id": 99, "rf": 7_030_080, "text": "N0CALL DE N9ABC"}]
    a._check_answer()
    a._channels = real
    await asyncio.sleep(3.5)
    check("answered (a station decoded 80 Hz from us): the repeat stops", (len(radio.sends()) - n0, a.repeat), (1, None))
    check("  and says so", any("answered" in (m.get("notice") or "") for m in host.sent), True)
    a.meta.pop(99, None)

    # --- the control socket closes
    await say(reg, "send", text="ONE", wpm=24)
    await until(lambda: a.tx and a.tx["state"] == "sending")
    await say(reg, "send", text="TWO", wpm=24)
    await radio.ws.close()
    check("the control socket closes: the queue cleared", await until(lambda: not a.queue, 5), True)
    check("  and the radio's cw snapshot forgotten", await until(lambda: a.radio_cw == {}, 5), True)
    await reg.stop()
    await radio.stop()

    # --- a radio server older than CW sending
    radio, host, reg, a = await setup(old=True)
    await asyncio.sleep(0.3)
    await say(reg, "send", text="CQ TEST", wpm=24)
    await asyncio.sleep(0.3)
    check("an old radio server (no cw in its hello): nothing goes to it", radio.sends(), [])
    check("  and it says why", any("older than CW sending" in (m.get("notice") or "") for m in host.sent), True)
    check("  never left asking", a.tx, None)
    await reg.stop()
    await radio.stop()

    # --- no word back
    cwmod.ASK_S = 1.0
    radio, host, reg, a = await setup(silent=True)
    await until(lambda: a.radio_cw.get("wired") is True)
    await say(reg, "send", text="ONE", wpm=24)
    await say(reg, "send", text="TWO", wpm=24)
    check("no answer: asking at first, one waits", (a.tx["state"], list(t for t, _ in a.queue)), ("asked", ["TWO"]))
    check("  given up on after ASK_S", await until(lambda: a.tx and a.tx["state"] == "stopped", 5), True)
    check("  says why", "no answer" in (a.tx.get("why") or ""), True)
    check("  Stop sent to the radio, nothing waits",
          (await until(lambda: any(m["t"] == "cw_abort" for m in radio.got), 5), list(a.queue)), (True, []))
    check("  TWO never went out", radio.sends(), ["ONE"])
    await reg.stop()
    await radio.stop()


asyncio.run(main())
print(f"\n{'all passed' if not fails else f'{fails} FAILED'}")
sys.exit(1 if fails else 0)
