"""The CW add-on (addons/cw.py): end to end against a fake radio server whose
/audio streams keyed CW (tests/cw_synth.py) and whose control socket sends
scope lines (tests/cw_scope_synth.py); then fed directly, line by line.

  - loads, on, in the tools group; in the catalog and the manifest, whose
    need is numpy in the station's Python
  - listens to the radio's /audio and /ws with the station's token and sends
    neither anything (receive only: not one frame or message back)
  - a CQ off the air: a channel with the text, the caller (de), CQ, its
    callsigns; its radio frequency from the dial, the mode and the pitch
    (CW: dial + pitch - cw_pitch; USB: dial + pitch; LSB: dial - pitch)
  - CW keyed on the scope: an activity entry near where it is
  - while the radio transmits nothing is decoded (and the control: the same
    audio receiving is); what the channels held is logged first
  - voice (SSB phone) in the passband: nothing on the page, nothing logged
  - a retune starts the channels over, logging what they said ("retuned")
  - a signal that goes quiet is logged with its text ("went quiet")
  - clear and log_clear; text events are batched (at most 4 a second)
  - a radio that isn't up: degraded() says so, and nothing crashes
  - options are checked, each refusal naming its field
  - without numpy: "not loaded", naming numpy and doctor --fix

    python3 tests/cw_addon_test.py
"""
import asyncio
import json
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))
from aiohttp import WSMsgType, web  # noqa: E402

import cw_scope_synth as Z  # noqa: E402
import cw_synth as S  # noqa: E402
import numpy as np  # noqa: E402
import testkit  # noqa: E402
from addons import Addons  # noqa: E402
from ranch_radio import catalog, manifest  # noqa: E402

fails = 0
TOKEN = "t0ken"
CQ = "CQ CQ DE N9ABC N9ABC K"


def check(name, got, want):
    global fails
    ok = got == want
    fails += not ok
    print(f"{'ok  ' if ok else 'FAIL'} {name}" + ("" if ok else f"\n     got:  {got!r}\n     want: {want!r}"))


class Radio:
    def __init__(self, web, present=True):
        self.id, self.name, self.web, self.present = "ic7300", "IC-7300", web, present


class Watch:
    def __init__(self, tx=False, freq=14_030_000, mode="CW"):
        self.rig = {"freq": freq, "mode": mode, "tx": tx, "connected": True}


class Host:
    def __init__(self, web=1, tx=False, present=True, freq=14_030_000, mode="CW"):
        self.radios = [Radio(web, present)]
        self.watches = {"ic7300": Watch(tx, freq, mode)}
        self.token, self.auth = TOKEN, None
        self.sent = []

    def notice(self, *a):
        pass

    def _broadcast(self, payload):
        self.sent.append(json.loads(payload))

    async def _send(self, ws, payload):
        self.sent.append(json.loads(payload))


class FakeRadio:
    """A radio server: /audio streams `audio` in 20 ms frames; /ws sends a
    hello, then scope lines. Counts what the client sends back on each."""

    def __init__(self, audio, scope_lines):
        self.audio = audio.tobytes()
        self.scope = [struct.pack("<Bdd", 0x01, a, b) + v for a, b, v, _t in scope_lines]
        self.tokens = {"audio": [], "ws": []}
        self.back = {"audio": 0, "ws": 0}
        self.port = testkit.free_port()

    async def start(self):
        app = web.Application()
        app.router.add_get("/audio", self.ws_audio)
        app.router.add_get("/ws", self.ws_ctl)
        self.runner = web.AppRunner(app)
        await self.runner.setup()
        await web.TCPSite(self.runner, "127.0.0.1", self.port).start()

    async def _reader(self, ws, kind):
        async for msg in ws:
            if msg.type in (WSMsgType.BINARY, WSMsgType.TEXT):
                self.back[kind] += 1

    async def ws_audio(self, request):
        ws = web.WebSocketResponse()
        await ws.prepare(request)
        self.tokens["audio"].append(request.query.get("token"))
        rd = asyncio.ensure_future(self._reader(ws, "audio"))
        for i in range(0, len(self.audio), 640):
            await ws.send_bytes(self.audio[i:i + 640])
            if i % (640 * 50) == 0:
                await asyncio.sleep(0)
        await asyncio.sleep(1.0)
        rd.cancel()
        await ws.close()
        return ws

    async def ws_ctl(self, request):
        ws = web.WebSocketResponse()
        await ws.prepare(request)
        self.tokens["ws"].append(request.query.get("token"))
        rd = asyncio.ensure_future(self._reader(ws, "ws"))
        await ws.send_str(json.dumps({"t": "hello", "state": {"freq": 14_030_000, "mode": "CW"}}))
        try:
            for f in self.scope:             # in real time, 20 lines a second, as the radio sends them
                await ws.send_bytes(f)
                await asyncio.sleep(0.05)
        except ConnectionError:              # the add-on went away (switched off): fine
            pass
        await asyncio.sleep(1.0)
        rd.cancel()
        await ws.close()
        return ws

    async def stop(self):
        await self.runner.cleanup()


async def until(pred, timeout=30):
    end = asyncio.get_running_loop().time() + timeout
    while asyncio.get_running_loop().time() < end:
        if pred():
            return True
        await asyncio.sleep(0.05)
    return bool(pred())


def feed(a, audio, t0=1000.0):
    """Feed audio to the add-on directly in 20 ms frames, its clock running
    with the audio (no network, no waiting)."""
    r = a._radio()
    for i in range(0, len(audio), 320):
        a._audio(audio[i:i + 320].tobytes(), r, now=t0 + i / 16000)


async def main():
    tmp = Path(tempfile.mkdtemp())
    audio = S.pcm(S.audio(S.keying(CQ, 22), pitch=700, snr_db=12))
    lines = list(Z.lines(9, 14_035_000, signals=[{"kind": "cw", "key": Z.Key(CQ, 22, every=6.0),
                                                  "hz": 14_032_000, "level": 30}]))
    radio = FakeRadio(audio, lines)
    await radio.start()
    host = Host(radio.port)
    reg = Addons(host, {"cw": {"enabled": True}}, state_path=str(tmp / "addons.json"))
    d = {x["name"]: x for x in reg.describe()}["cw"]
    check("loads, on, in the tools group, no error", (d["group"], d["on"], d["error"]), ("tools", True, None))
    await reg.start()
    a = reg.get("cw")
    logged_or_live = lambda: a.log or any("N9ABC" in c["text"] for c in a._channels())   # noqa: E731
    check("a CQ off the air is decoded", await until(logged_or_live), True)
    check("CW on the scope is found", await until(lambda: any(e["keyed"] for e in a._activity()), timeout=15), True)
    act = [e for e in a._activity() if e["keyed"]]
    check("  near where it is (one scope point)", bool(act) and abs(act[0]["hz"] - 14_032_000) <= 110, True)
    check("listened with the station's token, to both", (radio.tokens["audio"][:1], radio.tokens["ws"][:1]),
          ([TOKEN], [TOKEN]))
    check("nothing sent to the radio unasked (no frame, no message)", radio.back, {"audio": 0, "ws": 0})
    await reg.stop()
    await radio.stop()

    # --- fed directly: what a channel says, and where it is
    clean = S.pcm(S.audio(S.keying(CQ, 22), pitch=700, tail_s=0.5))
    for mode, dial, want in (("CW", 14_030_000, 14_030_100), ("USB", 14_029_300, 14_030_000),
                             ("LSB", 7_031_000, 7_030_300)):
        host = Host(freq=dial, mode=mode)
        reg = Addons(host, {"cw": {}}, state_path=None)
        a = reg.get("cw")
        feed(a, clean)
        ch = a._channels()
        c = ch[0] if ch else {}
        if mode == "CW":
            check("the text, the caller, CQ, its calls",
                  (" ".join(c.get("text", "").split()), c.get("de"), c.get("cq"), c.get("calls")),
                  (CQ, "N9ABC", True, ["N9ABC"]))
        check(f"{mode} at {dial}: its radio frequency within 10 Hz of {want}",
              c.get("rf") is not None and abs(c["rf"] - want) <= 10, True)
        texts = [m for m in host.sent if m.get("event") == "text"]
        if mode == "CW":
            secs = len(clean) / 16000
            check(f"text events are batched (at most 4 a second: {len(texts)} in {secs:.0f} s)",
                  0 < len(texts) <= secs * 4 + 1, True)

    # --- phone in the passband (live, 40 m LSB, 2026-11-29: junk channels before the gate)
    host = Host(freq=7_162_000, mode="LSB")
    reg = Addons(host, {"cw": {}}, state_path=None)
    a = reg.get("cw")
    feed(a, S.pcm(S.voice(25, seed=2) + np.random.default_rng(2).standard_normal(16000 * 25) * 0.01))
    host.watches["ic7300"].rig["freq"] = 7_170_000
    feed(a, S.pcm(np.zeros(1600)), t0=2000)
    check("voice in the passband: no channel on the page, nothing logged, no text sent",
          (a._channels(), a.log, [m for m in host.sent if m.get("event") == "text"]), ([], [], []))

    # --- while the radio transmits, and the control
    for tx in (True, False):
        host = Host(tx=tx)
        reg = Addons(host, {"cw": {}}, state_path=None)
        a = reg.get("cw")
        feed(a, clean)
        got = [c["text"].strip() for c in a._channels()]
        if tx:
            check("while the radio transmits, nothing is decoded", got, [])
        else:
            check("  (control: the same audio, receiving, is)", bool(got and "N9ABC" in got[0]), True)
    host = Host()
    reg = Addons(host, {"cw": {}}, state_path=None)
    a = reg.get("cw")
    feed(a, clean)
    host.watches["ic7300"].rig["tx"] = True
    feed(a, S.pcm(np.zeros(1600)))
    check("our transmission: what the channel held is logged first",
          [(e["why"], "N9ABC" in e["text"]) for e in a.log], [("we transmitted", True)])

    # --- a retune
    host = Host()
    reg = Addons(host, {"cw": {}}, state_path=None)
    a = reg.get("cw")
    feed(a, clean)
    host.watches["ic7300"].rig["freq"] = 14_040_000
    feed(a, S.pcm(np.zeros(1600)), t0=2000)
    check("a retune: the channels start over, what they said logged",
          ([e["why"] for e in a.log], a._channels(), a.log[0]["rf"] if a.log else None),
          (["retuned"], [], a.log[0]["rf"] if a.log else None))
    check("  logged at the frequency it was heard on", bool(a.log) and abs(a.log[0]["rf"] - 14_030_100) <= 10, True)
    host.watches["ic7300"].rig["freq"] = 14_040_030
    feed(a, clean, t0=3000)
    check("  a move under 50 Hz is not a retune", [e["why"] for e in a.log], ["retuned"])
    rec = a.snapshot()["received"]
    check("  received text outlives the retune: still at the frequency it was heard on",
          any(CQ in " ".join(" ".join(o["text"] for o in t["overs"]).split()) and abs(t["rf"] - 14_030_100) <= 10
              for t in rec), True)

    # --- gone quiet
    host = Host()
    reg = Addons(host, {"cw": {}}, state_path=None)
    a = reg.get("cw")
    a.sk = a._skimmer_mod.Skimmer(idle_s=2)
    feed(a, np.concatenate([clean, S.pcm(np.zeros(16000 * 4))]))
    check("a signal that goes quiet is logged with its text",
          [(e["why"], " ".join(e["text"].split())) for e in a.log], [("went quiet", CQ)])
    check("  announced to the pages", any(m.get("event") == "logged" for m in host.sent), True)
    rec = a.snapshot()["received"]
    check("  and its received text stays, quiet (no live channel)",
          [(t["ch"], " ".join(t["overs"][0]["text"].split()), t["de"], t["cq"]) for t in rec], [(None, CQ, "N9ABC", True)])
    ups = [u for m in host.sent if m.get("event") == "text" for u in m.get("received", [])]
    check("  the pages were sent it as it came (the thread's updates add up to its text)",
          " ".join("".join(u["text"] for u in ups).split()), CQ)
    check("  the list says the thread is quiet", [m for m in host.sent if m.get("event") == "list"][-1]["received_live"][0]["ch"],
          None)
    feed(a, clean, t0=1100)
    rec = a.snapshot()["received"]
    check("the same station back: the same thread, a second over with its time",
          (len(rec), [" ".join(o["text"].split()) for o in rec[0]["overs"]], rec[0]["overs"][-1]["at"] >= 1100),
          (1, [CQ, CQ], True))

    # --- commands
    host = Host()
    reg = Addons(host, {"cw": {}}, state_path=None)
    a = reg.get("cw")
    feed(a, clean)
    await reg.command(None, {"t": "addon", "addon": "cw", "do": "clear"})
    check("clear: channels logged, decoders start over", ([e["why"] for e in a.log], a._channels()), (["cleared"], []))
    check("  and the received text emptied, on every page",
          (a.snapshot()["received"], [m.get("received") for m in host.sent if m.get("event") == "received"][-1:]),
          ([], [[]]))
    await reg.command(None, {"t": "addon", "addon": "cw", "do": "log_clear"})
    check("log_clear", a.log, [])

    # --- a radio that isn't up
    host = Host(1, present=False)
    reg = Addons(host, {"cw": {"enabled": True}}, state_path=str(tmp / "d" / "addons.json"))
    await reg.start()
    await until(lambda: len(reg.degraded()) == 2, timeout=3)
    check("a radio that isn't up: degraded() says so", reg.degraded(),
          ["cw: IC-7300 isn't up", "cw: no radio up to read the scope of (or send CW through)"])
    await reg.stop()

    # --- options
    for opts, word in (({"cw_pitch": 50}, "cw_pitch"), ({"radio": "g90"}, "radio"), ({"bogus": 1}, "bogus"),
                       ({"lo_hz": 2000, "hi_hz": 1000}, "lo_hz"), ({"scope": "yes"}, "scope"),
                       ({"max_channels": 0}, "max_channels"), ({"log_keep": True}, "log_keep")):
        reg = Addons(Host(1), {"cw": opts}, state_path=None)
        err = reg.items["cw"]["error"] or ""
        check(f"refuses {opts}, naming {word}", word in err and err.startswith("not loaded"), True)


asyncio.run(main())

# --- without numpy
code = ("import sys, json; sys.path.insert(0, %r); sys.modules['numpy'] = None\n"
        "from addons import Addons\n"
        "class H:\n"
        "    radios = []\n"
        "    def notice(self, *a): pass\n"
        "    def _broadcast(self, p): pass\n"
        "r = Addons(H(), {'cw': {}}, state_path=None)\n"
        "print(json.dumps(r.items['cw']['error']))") % str(ROOT)
out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=60)
err = json.loads(out.stdout.strip() or "null") or ""
check("without numpy: not loaded, naming numpy and doctor --fix", ("numpy" in err, "doctor --fix" in err), (True, True))

check("in the catalog", "cw" in catalog.by_name(), True)
m = manifest.MANIFESTS.get("cw") or {}
check("in the manifest, an add-on in the addons block", m.get("block"), ("addons", "cw"))
check("its need: numpy in the station's Python", [n.get("pymod") for n in m.get("needs", [])], ["numpy"])

print(f"\n{'all passed' if not fails else f'{fails} FAILED'}")
sys.exit(1 if fails else 0)
